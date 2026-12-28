# TiDB 源码深挖 ③/10 · Percolator 2PC 与 TSO：为什么一条事务要先提交 primary？

**在 TiDB 里，一条跨两个 Region 的 UPDATE 什么时候算“提交成功”？答案不是“所有 key 都写完”，而是“primary 这个 key 的提交记录写进去了”。只要 primary 上出现 commit_ts 对应的 write 记录，哪怕 secondary 还停在锁上、协调者随后崩溃，这个事务也已经成功了——后来读到锁的事务会去查 primary，发现它已提交，然后顺带把 secondary 补完。整个机制靠三样东西：Percolator 的两阶段提交、MVCC 的三个 CF，以及 PD 发放的全局单调时间戳 TSO。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 TiDB 子系列第三篇（核心篇）。第 1 篇讲整体架构，第 2 篇讲 TiKV 的 Multi-Raft、RocksDB 与 MVCC 读路径；这一篇讲**事务**：一条事务从 begin 到 commit 经历了什么、锁与恢复怎么收场、时间戳从哪里来。
>
> **源码版本**：TiDB v8.5.8（commit 8b857ef）、client-go（commit c3b5079）、TiKV v8.5.8（commit a1fdd6a）、PD v8.5.8（commit 4ecadf2）。关键文件：client-go 的 txnkv/transaction/2pc.go、txnkv/transaction/commit.go、txnkv/txnlock/lock_resolver.go、oracle/oracles/pd.go；TiKV 的 src/storage/txn/actions/{prewrite.rs,commit.rs,check_txn_status.rs,cleanup.rs}；TiDB 的 pkg/session/session.go、pkg/sessionctx/variable/tidb_vars.go、pkg/sessiontxn/isolation/{optimistic.go,repeatable_read.go,readcommitted.go}。

---

## 一、先说人话：一条事务的三个关键词

把 TiDB 的事务想象成一次“多份快递的签收”：

- **PREWRITE（准备）**：给每个要改的 key 挂一把锁（在 lock CF 里写一条锁记录），同时把值放到 default CF（值短的话直接塞在锁里）。挂锁代表“这个 key 我改到一半了，别人先别动”。
- **COMMIT（提交）**：再写一条提交记录（write CF），表示“这个版本正式生效”。提交记录里带着 commit_ts，读的时候靠它判断“这个版本算不算数”。
- **PRIMARY（锚点）**：事务开始时就会从所有要改的 key 里挑一个当作 primary。**整个事务的状态只看 primary**：primary 上有锁 = 还在进行；primary 的锁没了且 write 记录在 = 已提交；primary 的锁过期且没有 write 记录 = 已回滚。其他 key（secondary）的状态只是“执行进度”。

再配上时间戳：

- **TSO（Time Stamp Oracle）**：PD 提供的 64 位单调递增时间戳。
- **start_ts**：事务开始时拿到的“读快照时间”。事务里的读，只看 commit_ts ≤ start_ts 的版本。也就是开始之后别人改的数据，本事务看不见。
- **commit_ts**：提交时拿到的时间戳，也就是“正式生效时间”。所有 prewrite 都成功之后才去申请，它一定比 start_ts 大。

图 1 是全景：TiDB 是协调者，PD 发时间戳，TiKV 执行两步。中间那个“primary”是整个 2PC 的锚点。

![Percolator 2PC 全景](03-分布式事务Percolator与TSO-figs/fig1-2pc-overview.png)

这 4 段话基本概括了全篇：**先锁后提交、以 primary 为准、用两个时间戳定义可见性**。

---

## 二、背景与常见误区

### 2.1 为什么不能照抄 MySQL 的 redo / undo + binlog 2PC

MySQL 单机事务的保证主要来自 redo log（崩溃恢复）与 undo log（回滚与 MVCC），跨实例复制靠 binlog，主从之间靠 binlog 协议和半同步保证“不丢、不裂”。这套机制天然以“一个实例”为边界：一个事务最终在某个实例上原子完成。TiDB 的数据被切在多个 TiKV 节点、多个 Region 里，事务需要跨 Region 原子生效，而各个 Region 的 Raft 组互相独立，没法用一个 redo log 统一提交。就算把 MySQL 的 binlog 2PC 搬过来，协调者也必须处理“提交到一半协调者挂了”这类问题——这正是分布式事务要面对的核心难题。

所以 TiDB 把事务保证放到了存储层之上的**协议**里：Percolator 用 MVCC 的锁 + 提交记录，把“事务状态”存进数据本身，而不是存在协调者的内存里。协调者挂了不要紧，状态还在 primary 的锁里；谁碰巧读到了 secondary 的锁，就去问 primary 的状态。

### 2.2 为什么要一个全局时钟

快照隔离的“快照”需要一个判断标准：**这个版本对我的事务可见吗？** 单机数据库可以用事务 ID 或 LSN 做这件事；分布式环境里各个 Region 独立运行，需要一个跨节点有序的编号。

如果每个节点自己用本地时钟，就会出现 A 的 commit_ts 比 B 的 start_ts 小，但 A 的提交实际上发生在 B 开始之后——快照读就会看到不该看到的版本。TiDB 的做法是让所有时间戳来自同一个单调递增的分配器（TSO），并且 commit_ts 一定在 start_ts 之后申请。代价是每次要时间戳都要访问 PD；所以有了批量分配与异步预取等优化（4.8 节）。

### 2.3 为什么用 Lock CF，而不是集中式锁表

“锁”可以有两种放法：集中式锁管理器（内存里一张锁表），或者跟着数据一起存。TiDB 选了后者：把锁写在要改的那个 key 的 lock CF 里。

- **跟着数据走**：锁的 key 就是数据的 key，天然分片、天然高可用（随 Region 复制），不需要单独一套全局服务；挂了重启，锁还在。
- **和读写路径自然衔接**：读某个 key 时顺手查它的锁；写某个 key 时自然也看到它的锁。
- **状态自描述**：锁里存了 primary 的 key、start_ts、ttl、lock_type 等信息，遇到锁的任何人都有足够信息去问 primary。

代价是锁是“带 TTL 的租约”，需要一套过期判定与清理（CheckTxnStatus / ResolveLock）；而且锁的清理本身也要走 2PC 提交，逻辑复杂（4.6 节）。

### 2.4 乐观事务与悲观事务

- **乐观事务**：读的时候不加锁，修改只在 TiDB 的 mem buffer 里攒着；直到 commit 才真正去 TiKV 做 prewrite。如果这期间有别人改过同一个 key，prewrite 会检查到冲突并报 write conflict。
- **悲观事务**：写语句执行时就直接在 lock CF 里放一把“悲观锁”（acquire_pessimistic_lock），别人写同一个 key 会等锁，而不是等到提交才发现冲突。提交时把悲观锁转成正式提交。

TiDB 8.5 的默认值是 **悲观事务**（DefTiDBTxnMode = PessimisticTxnMode），且在多数场景下推荐使用——冲突在语句执行时暴露，重试代价比“到 commit 才冲突”小。

### 2.5 五个常见误区

1. **“commit 成功 = 所有 key 都写完了”**：不是。primary 提交成功，事务就算成功；secondary 的提交可以异步进行，也可以由后来者补。图 2 里“primary 提交后，secondary 可能仍是 lock”就是这意思。
2. **“看到锁就要等”**：不一定。读完该 key 会遇到锁，需要先判断锁属于哪种事务、是否已经过期、primary 的状态是什么。可能是等待、可能是读取已提交的版本、也可能是直接回滚锁。
3. **“TTL 到了就回滚”**：TTL 是判断依据之一，还要结合 primary 上有没有提交记录、是否过了 min_commit_ts 等。
4. **“乐观事务更容易死锁”**：死锁更多出现在悲观事务（持锁等待、环形依赖）；乐观事务的问题是冲突重试（写冲突、提交时才发现被改过）。
5. **“TiDB 的 RR 和 MySQL 的 RR 一模一样”**：TiDB 的 REPEATABLE-READ 是快照隔离（SI），没有间隙锁；它阻止的是不可重复读与脏读，但经典的“写偏斜”问题在 SI 下仍可能发生。这一点和 MySQL RR 的语义细节不同，T10 讲 MySQL 兼容时再展开。

---

## 三、核心数据结构

### 3.1 一条事务在 MVCC 里长什么样

第 2 篇已经给出 TiKV 的三种 CF，这里只强调事务视角的用法。以 UPDATE users SET name='Bob' WHERE id=1（把 Alice 改成 Bob）为例，涉及两条 key：行 t100_r1 与二级索引 t100_i1_Alice_1（旧索引项要删除、新索引 t100_i1_Bob_1 要插入，为简化先看行）。

**default CF**：key 是 z + 用户 key + start_ts，值是长 value。值 ≤255 字节时不写这里，而是内联在锁 / 提交记录的 short_value 字段里（SHORT_VALUE_MAX_LEN = 255，components/txn_types/src/types.rs）。

**lock CF**：key 是 z + 用户 key，value 是锁记录，包含：lock_type（Put / Delete / Lock / PessimisticLock）、primary（primary 的 key，所有 key 的锁里都指向同一个 primary）、start_ts、ttl、for_update_ts、min_commit_ts、txn_size、short_value 等。**锁的 key 本身没有时间戳后缀**——同一个 key 同一时刻最多一把锁，这也是“锁冲突”能被快速发现的原因。

**write CF**：key 是 z + 用户 key + commit_ts，value 是提交记录，包含：write_type（Put / Delete / Rollback / Lock）、start_ts、short_value（如有）。**读的时候按 commit_ts 定位版本**：给定 read_ts，找 commit_ts ≤ read_ts 的最新一条。

把 prewrite、commit 两个瞬间三个 CF 的状态画出来就是图 2：prewrite 之后，两条 key 的 lock CF 都有记录（带 primary 指向），值长的在 default CF 里；commit primary 之后，t100_r1@120 的 write 记录出现、它的锁被删掉；secondary 的锁可能还在；全部完成后，两条 key 的 write CF 都有 @120 的记录，lock CF 清空。

### 3.2 事务在 TiDB 侧的状态

TiDB 的会话在事务期间维护：

- **startTS**：事务开始时的快照时间戳（由 pkg/sessiontxn 的生命周期管理）。
- **forUpdateTS**：悲观事务里“写语句看到的时间戳”，会随每次锁冲突重试前进。
- **mem buffer**：事务的所有写入先缓存在内存里有序结构里（键值 + flags），提交时才会拆成 mutations。
- **snapshot**：读某个时间戳的视图；快照读（RR）用 startTS，RC 每句用新的读时间。

TiDB 的 tikvTxn 包装了 client-go 的 KVTxn，LazyTxn 则是会话层的懒事务：BEGIN 不立刻拿 start_ts，真正访问数据时才从 oracle 异步取号，然后激活事务（pkg/sessiontxn/isolation/base.go 的 ActivateTxn 与 getTxnStartTS）。

### 3.3 client-go 的 KVTxn 与 twoPhaseCommitter

具体做 2PC 的是 client-go。KVTxn 持有 mem buffer、快照、startTS 等；提交时由 twoPhaseCommitter 负责：

- initKeysAndMutations：把 mem buffer 里的修改转换成一串 mutation（Put / Delete / Lock / Insert 等），按序排列，**第一个可提交的 key 被选为 primary**（2pc.go 的 initKeysAndMutations 里 if len(c.primaryKey) == 0 && op != Op_CheckNotExists && op != Op_SharedLock { c.primaryKey = key }）。
- prewriteMutations：按 Region 分组发出 prewrite 请求。
- commitMutations：提交 primary 与 secondary。
- execute：串起两阶段的主流程。

primary 的选择不是随意的：在 TiDB 里，如果业务把主键写得好（比如写入顺序随机），primary 落在不同的 key 上有利于分散；但**正确性不依赖选谁**，只依赖“选出来之后大家都认它”。

![乐观事务两条 key 的 2PC 时间线](03-分布式事务Percolator与TSO-figs/fig2-optimistic-timeline.png)

### 3.4 TSO：一个 64 位单调时钟

TSO 的位宽在 PD 源码里定义（pkg/tso/tso.go 附近）：**高 46 位是物理毫秒（毫秒精度），低 18 位是逻辑计数**（TSO_PHYSICAL_SHIFT_BITS = 18，逻辑空间 maxLogical = 1 << 18）。同一毫秒内逻辑位递增；逻辑位用完之后，物理位进位到下毫秒。

TSO 的结构与取号流程见图 5（4.8 节）。TiDB 在事务开始与提交时各取一次号：begin 拿 start_ts，commit 阶段所有 prewrite 成功后拿 commit_ts。TSO 单调保证：**commit_ts 大于任何此前分配过的 start_ts**，所以“A 的 commit_ts ≤ B 的 start_ts 意味着 A 在 B 开始前已分配……”这类快照推理成立。

### 3.5 事务的状态：只看 primary

这是一个必须刻在脑子里的规则：**事务的三种状态由 primary 决定**。

| primary 上看到什么 | 事务状态 | 含义 |
|---|---|---|
| lock 存在，TTL 未过期 | pending（进行中） | 协调者可能还在跑；或还活着 |
| lock 存在，TTL 已过期，且没有 write 记录 | 判定回滚 | 由 CheckTxnStatus 写 rollback 记录并删锁 |
| 有 write 记录（commit_ts） | committed | 已提交：用 commit_ts 补齐 secondary |
| 既无 lock 也无 write 记录 | —— | 尚未 prewrite，或已回滚且记录被 GC（边界情况） |

---

## 四、关键流程

### 4.1 乐观事务：从 begin 到提交

用前面两条 key 的例子，start_ts=100、commit_ts=120 走一遍（图 2）：

1. **begin**：TiDB 从 oracle（PD）取 start_ts=100（可异步预取）。BEGIN 本身不一定马上取号；“懒事务”在第一次真正访问数据时才激活。
2. **执行**：事务里的读按快照 100 读；修改（UPDATE 的行、索引项）先写进 TiDB 的 mem buffer，**没有网络往返到 TiKV**。
3. **commit 开始**：KVTxn.Commit → newTwoPhaseCommitter → initKeysAndMutations 选出 primary → execute。
4. **prewrite**：prewriteMutations 把 mutations 按 Region 分组，每个 key 在 lock CF 写锁、长值写 default CF。如果遇到冲突（别人的锁、已提交的更新记录），prewrite 失败。
5. **取 commit_ts**：所有 prewrite 成功后才向 PD 申请 commit_ts=120（2pc.go 的 execute：commitTS, err = c.txn.GetTimestampForCommit(...)）。
6. **commit primary**：commitMutations 先提交 primary（doActionOnGroupMutations 里“primary should be committed ... first”）：写 write CF、删 lock。
7. **commit secondary**：primary 成功后，secondary 的提交放到后台 goroutine 里做（execute 之后 doActionOnGroupMutations 里 spawnWithStorePool 那段）；提交成功与否不影响事务结论。
8. **失败**：prewrite 失败就回滚已写的锁（cleanup / rollback），不取 commit_ts。已经提交了 primary 之后，即便 secondary 失败，事务也是“已提交”。

```go
// txnkv/transaction/2pc.go（client-go，v8.5.8，节选）
if c.isOnePC() {
    ...
    c.commitTS = c.onePCCommitTS
    return nil
}
...
var commitTS uint64
if c.isAsyncCommit() {
    commitTS = c.minCommitTSMgr.get()
} else {
    commitTS, err = c.txn.GetTimestampForCommit(
        retry.NewBackofferWithVars(ctx, TsoMaxBackoff, c.txn.vars), c.txn.GetScope())
    if err != nil {
        ...
        return err
    }
}
...
if c.isAsyncCommit() {
    ...
    c.txn.spawn(func() {
        ...
        err := c.commitMutations(commitBo, c.mutations)
        ...
    })
    return nil
}
return c.commitTxn(ctx, commitDetail)
```

> 8.5 里 tidb_enable_async_commit 与 tidb_enable_1pc 默认都是 **false**（pkg/sessionctx/variable/tidb_vars.go）。本篇正文按标准 2PC 讲，async commit 与 1PC 的差异在第 5 章简述。

有一个经典的不确定状态值得强调：**commit primary 的 RPC 发出后，连接断了 / 超时了，结果未知**。client-go 在 txnkv/transaction/commit.go 里对 primary 的提交请求专门记录 undeterminedErr；注释的意思是：此时既不能断言事务失败（可能已经提交，重试会丢数据语义），也不能向应用报一个普通的失败（可能导致重复执行），只能交给上层按“结果不确定”处理（例如断开连接、让应用做幂等检查）。这也是“commit_ts 已拿到、primary 可能已提交”的边界：查 primary 的 write 记录是唯一可靠的裁决方式。

### 4.2 commit 时每个 key 做了什么

以 primary 的 commit 为例，TiKV 侧 src/storage/txn/actions/commit.rs 做的核心动作：读该 key 的 lock；检查 lock 的 start_ts 与请求一致（否则报 TxnLockNotFound）；检查 commit_ts 合法性（min_commit_ts 等约束）；构造一条 Write::new(write_type, start_ts, lock.short_value) 记录，写到 write CF 的 key + commit_ts；最后删掉 lock。**“删锁 + 写 write 记录”是一次 RocksDB WriteBatch，原子生效**——所以不会出现“锁没了但 write 没写上”的中间态。

```rust
// src/storage/txn/actions/commit.rs（TiKV v8.5.8，节选）
let mut write = Write::new(
    WriteType::from_lock_type(lock.lock_type).unwrap(),
    reader.start_ts,
    lock.short_value.take(),
)
.set_last_change(lock.last_change.clone())
.set_txn_source(lock.txn_source);
...
txn.put_write(key.clone(), commit_ts, write.as_ref().to_bytes());
match shared_locks {
    Some(shared_locks) => {
        ...
    }
    None => Ok(txn.unlock_key(key, lock.is_pessimistic_txn(), commit_ts)),
}
```

这段同时解释了 short value 的去向：prewrite 时内联在锁里的 short_value，commit 时被搬进 write 记录。读的时候，write 记录带 short_value 就能直接返回，不必访问 default CF（第 2 篇 4.2 节）。

### 4.3 悲观事务：提前抢锁，提交时转正

悲观事务与乐观事务的差别集中在“什么时候锁 key”：

1. **begin**：拿 start_ts；悲观事务可能还拿到一个 for_update_ts（写语句的时间戳）。
2. **写语句执行时**：TiDB 在写之前发 acquire_pessimistic_lock，在 lock CF 里写入一条 lock_type = PessimisticLock 的锁。别的写事务碰到它会**等锁**（默认 50 秒，innodb_lock_wait_timeout；8.5 的 DefInnodbLockWaitTimeout = 50），而不是到提交才报冲突。
3. **提交**：仍然要走标准 2PC。prewrite 把这些锁转成 prewrite 锁（写入 for_update_ts、min_commit_ts 等），之后 commit primary、commit secondary。
4. **失败**：死锁检测会回滚其中一个事务（报 Deadlock）；锁等待超时回滚当前语句或事务。提交阶段的自动重试不会覆盖悲观事务（doCommitWithRetry 里 !isPessimistic 才走自动重试），应用要自己捕获并决定是否重试。

```rust
// src/storage/txn/actions/acquire_pessimistic_lock.rs（TiKV v8.5.8，节选）
pub fn acquire_pessimistic_lock<S: Snapshot>(
    txn: &mut MvccTxn,
    reader: &mut SnapshotReader<S>,
    key: Key,
    ...
    mut for_update_ts: TimeStamp,
    ...
) -> MvccResult<(PessimisticLockKeyResult, OldValue)> {
    ...
    txn.concurrency_manager.update_max_ts(for_update_ts, || {
        format!("pessimistic_lock-{}-{}", reader.start_ts, for_update_ts)
    });
```

其中 concurrency_manager.update_max_ts 把当前最大的时间戳抬到 for_update_ts——这是“悲观事务读 / 写看到的时间必须比当前所有事务新”的关键一环。

### 4.4 隔离级别：RR 与 RC

- **REPEATABLE-READ（默认）**：整个事务用同一个 start_ts 读。repeatable_read.go 的 PessimisticRRTxnContextProvider 在 OnStmtStart 时重置 for_update_ts，但读快照固定在 start_ts。
- **READ-COMMITTED**：每条语句开始时取新的读时间戳（readcommitted.go 里 getStmtTS() → newOracleFuture → 拿新 TSO，然后用它替换读时间戳）。所以在 RC 下，同一事务里两条相同的 SELECT 可能看到不同结果（在别人提交的情况下）。
- **低精度 TSO**：RC 场景的读优化。TSO 按 2 秒一个粒度刷新（tidb_low_resolution_tso 默认 **OFF**，tidb_low_resolution_tso_update_interval 默认 2000ms），读拿到的时间戳是“缓存里最新的一批”，省掉一次 TSO 往返。

还有一点容易被忽略：**普通读走快照 start_ts，写语句（UPDATE / DELETE / SELECT ... FOR UPDATE）读“待更新的行”时用的是 for_update_ts（当前读）**。base.go 的 GetStmtForUpdateTS 就是给这类语句用的；它要看到最新已提交版本（否则 UPDATE 会把别人刚提交的值覆盖掉），遇到锁冲突时再推进 for_update_ts 重试。所以 RR 下“普通 SELECT 看到固定快照，UPDATE 却可能被最新提交的行挡住”，不是矛盾，而是快照读与当前读的分工。

![悲观事务时间线与 RC / RR 的快照](03-分布式事务Percolator与TSO-figs/fig3-pessimistic-isolation.png)

### 4.5 冲突：write conflict 与锁冲突

**写冲突（write conflict）** 的典型场景：事务 A 的 start_ts=100，读到 name=Alice@80；事务 B 从 110 开始，把 name=Bob@120 提交；A 在 prewrite 时发现 write CF 里这条 key 有 commit_ts=120 > 100 的记录。这就是“先读后写”冲突：A 的修改基于已经过时的认知。TiDB 的处理：给 A 一个 write conflict 错误，A 重试（乐观事务默认自动重试，tidb_retry_limit=10）。**事务 A 不能直接把 120 改为不可见**——因为快照隔离要求他能读到开始时的版本，但他要写就必须基于最新值。

**锁冲突（key is locked）**：prewrite 时这个 key 的 lock CF 里有别人的锁。这时 TiKV 返回锁信息（LockInfo：primary、start_ts、ttl、lock_type 等），client-go 的 LockResolver 决定怎么做（4.6）。

**为什么乐观事务更容易出现写冲突**：因为它的“读”不加锁，写的时候才统一检查；两个事务可能读同一版本、都以为自己能写，到了 prewrite 只有一个先落地，另一个冲突。悲观事务在写之前就锁了，第二个只能等，拿到锁后重新读最新值，冲突在等待里解决。

### 4.6 冲突与崩溃恢复：primary 是锚点

这是 Percolator 最精妙的部分，图 4 给出了流程。

![冲突与崩溃恢复：primary 是锚点](03-分布式事务Percolator与TSO-figs/fig4-recovery.png)

**场景**：事务 T 在 key A（primary）和 key B（secondary）上都写了锁，然后协调者 TiDB 崩了（或者在 commit secondary 之前断了）。此时别人读 B，会看到 B 的锁。怎么判断 T 是死是活？

1. **读 B 遇到锁**：锁记录里有 primary，指向 A。读事务（或 client-go 的 LockResolver）不能直接等，也不能直接回滚 B 的锁。
2. **查 primary**：调用 CheckTxnStatus（TiKV 的 check_txn_status.rs），**只看 A 的状态**。
3. **根据 A 的状态决定**（源码 check_txn_status.rs 的逻辑）：
   - **A 的锁还在、TTL 未过期** → T 还在跑：读可以先读已提交的版本，或者推进 min_commit_ts（if !lock.min_commit_ts.is_zero() && caller_start_ts >= lock.min_commit_ts { lock.min_commit_ts = caller_start_ts.next(); }），让读不被长事务挡住。
   - **A 的锁过期，且没有提交记录** → T 已死：**回滚 A**（rollback_lock：写一条 rollback 记录、删锁，返回 TtlExpire）。
   - **A 已有 write 记录** → T 已提交：读/写方拿到 commit_ts，然后 **ResolveLock** 把 B 的锁也补提交（写 write@commit_ts、删锁）。
4. **清理 secondary**：ResolveLock 命令在 TiKV 侧按 txn_status 批量处理这个事务的所有锁（src/storage/txn/commands/resolve_lock.rs，按 256 个一批）。

```rust
// src/storage/txn/actions/check_txn_status.rs（TiKV v8.5.8，节选）
let is_pessimistic_txn = !lock.for_update_ts.is_zero();
if lock.is_pessimistic_lock() {
    let check_result = check_txn_status_from_pessimistic_primary_lock(
        txn,
        reader,
        primary_key.clone(),
        &lock,
        current_ts,
        resolving_pessimistic_lock,
    )?;
    if let (Some(txn_status), Some(released_lock)) = check_result {
        return Ok((txn_status, Some(released_lock)));
    }
} else if lock.ts.physical() + lock.ttl < current_ts.physical() {
    let released = rollback_lock(txn, reader, primary_key, &lock, is_pessimistic_txn, true)?;
    MVCC_CHECK_TXN_STATUS_COUNTER_VEC.rollback.inc();
    return Ok((TxnStatus::TtlExpire, released));
}
...
```

TTL 是这套机制的关键：txnLockTTL（client-go 2pc.go）默认 3 秒起，随事务大小放大（ttl = ttlFactor * sqrt(sizeMiB)，ttlFactor=6000，上限 ManagedLockTTL=20000，并加上事务已读时长）。**TTL 过期不等于事务一定死了**——但如果 primary 的锁过 TTL 且没有任何提交/回滚记录，就认为它死了，这是 Percolator 的活性与安全性之间的折中：允许误杀（长事务在太长时间没心跳时可能被打断），但不允许“看到一半提交”。

### 4.7 GC、safe point 与 resolved_ts

MVCC 的多版本不会永远保留。TiDB 有一个 **GC safe point**：所有“当前还在跑的事务的 start_ts 与所有 txn 读取需求”的最小值之前，GC 不能删旧版本。默认 tikv_gc_life_time 是 10 分钟（gcDefaultLifeTime），gcDefaultRunInterval 也是 10 分钟（pkg/store/gcworker/gc_worker.go）。

- **GC**：safe point 之前的版本，除“最新一条可见版本”外都可以删；删除在 TiKV 上走 GC 相关接口。删的只是“旧版本”，不影响任何以 read_ts ≥ safe point 的读。
- **resolved_ts（解析时间戳）**：TiKV 维护的一个时间线，表示这之前没有未解决的事务锁。它用于 CDC / 备份等下游的进度推进，也帮助确认锁清理的进展。第 8 篇讲 CDC 时会再用到。
- **长事务的坑**：事务太长时间不提交，会阻塞 GC 推进（safe point 推不动），也会成片阻塞别的读（因为它的锁一直在）。所以生产上要控制事务时长。

### 4.8 TSO 请求：一次拿一批

TiDB 的 oracle（client-go oracle/oracles/pd.go）拿到的是 PD client 的 TSO 服务。getTimestamp 走 GetTS，异步版 GetTimestampAsync 则立即把请求交给 PD client 并返回 Future，实际用到时再 Wait()；PD client 的 TSO dispatcher 会把并发到达的多个取号请求合并成一个批次（defaultMaxTSOBatchSize = 10000）发给 PD。PD 侧的 TSO 流式接口支持一个 Count 字段（PD client/clients/tso/stream.go 的 TsoRequest{Count: uint32(count)}；服务端 pkg/mcs/tso/server/grpc_service.go 的 count := request.GetCount()），一次分配一串连续 TSO（GenerateTSO(ctx, count)）。

```go
// pkg/sessiontxn/isolation/base.go（TiDB v8.5.8，节选）
func newOracleFuture(ctx context.Context, sctx sessionctx.Context, scope string) oracle.Future {
    ...
    oracleStore := sctx.GetStore().GetOracle()
    option := &oracle.Option{TxnScope: scope}

    if sctx.GetSessionVars().UseLowResolutionTSO() {
        return oracleStore.GetLowResolutionTimestampAsync(ctx, option)
    }
    return oracleStore.GetTimestampAsync(ctx, option)
}
```

所以“TSO 每次都要访问 PD”是一个粗略说法：**按需取号，但并发请求会在 PD client 侧合并**，高并发时一条 RPC 分摊给多个事务；低并发时一个取号仍是一次请求。合并批越大，单次取号摊薄越多。单 TiDB 场景下 TSO 批取通常不是瓶颈；TSO 延迟高时，重点看 PD 是否跨机房、网络 RTT、PD leader 是否抖动。

![PD 的 TSO：64 位结构与两次取号](03-分布式事务Percolator与TSO-figs/fig5-tso.png)

### 4.9 事务重试：提交阶段哪些能自动重试

pkg/session/session.go 的 doCommitWithRetry（代码 6）说明了 TiDB 自动重试的边界：

- 提交阶段的自动重试只针对**乐观事务**（!isPessimistic）且错误被标记为“可重试”时才发生，最多 tidb_retry_limit 次（默认 10；并且事务越大重试次数越少：maxRetryCount = commitRetryLimit - (commitRetryLimit-1) * txnSizeRate）。
- **悲观事务**在提交阶段不自动重试：报错返回给应用，由应用决定。
- BatchInsert 模式、tidb_disable_txn_auto_retry 等情况禁用重试。
- 重试的前提是“事务没有产生副作用、可重做”——所以涉及外部副作用（写入外部系统）时，绝不能依赖自动重试。

```go
// pkg/session/session.go（TiDB v8.5.8，节选）
err = s.doCommit(ctx)
if err != nil {
    ...
    commitRetryLimit := s.sessionVars.RetryLimit
    if !s.sessionVars.TxnCtx.CouldRetry {
        commitRetryLimit = 0
    }
    if s.isTxnRetryableError(err) && !s.sessionVars.BatchInsert &&
    commitRetryLimit > 0 && !isPessimistic && !isPipelined {
        ...
        txnSizeRate := float64(txnSize) / float64(kv.TxnTotalSizeLimit.Load())
        maxRetryCount := commitRetryLimit - int64(float64(commitRetryLimit-1)*txnSizeRate)
        err = s.retry(ctx, uint(maxRetryCount))
    }
}
```

---

## 五、设计取舍

**1. primary 锚点换来的“无中心事务管理器”。** Percolator 把事务状态存进数据本身：状态在 primary 的锁 / write 里，任何读到锁的人都能自己裁决。代价是每一次“遇到锁”都要多一次查 primary 的 RPC，而且这套裁决逻辑（CheckTxnStatus / ResolveLock / Cleanup）必须严谨到能处理各种并发与边界。换来的好处是：协调者不持久化状态、不参与故障恢复，TiDB 节点可以随意重启。

**2. 乐观 vs 悲观。** 乐观事务在无冲突时延迟低（提交前零写），但冲突要在 commit 时才发现，重试成本高（整个事务重做）；悲观事务提前锁、冲突早暴露、延迟更可预期，但热点行上锁等待会拖慢吞吐。默认悲观是 TiDB 对 OLTP 热点写入场景的取舍。选型看冲突率：读多写少、冲突少的分析型负载可考虑乐观；热点更新（库存、计数）适合悲观或直接把热点打散。

**3. TSO 集中分配 vs 去中心时钟。** TSO 方案简单、单调、不依赖时钟同步精度，代价是 PD 成为每次取号的依赖（不过有批取与异步预取）。Spanner 用 TrueTime + 等不确定性区间来绕开集中授时，但需要原子钟 / GPS 级别的时钟硬件与信任假设。TiDB 选择“软件可实现的 TSO”，让部署门槛低很多。代价是跨机房时 TSO 延迟 = 到 PD 的网络 RTT，这也是为什么 TSO 要跟 PD leader 在同一个区域。

**4. 两阶段 vs 一阶段（1PC）。** 单 Region 单 key 或极简事务可以用 1PC：把 commit_ts 随 prewrite 请求一起带上，一次 RPC 完成；async commit 把 commit_ts 的确定提前到 prewrite 阶段（execute 里直接取 c.minCommitTSMgr.get()，不再向 PD 取 commit_ts），提交时不必再请求 PD，事务提交的延迟更低。代价是协议复杂度与恢复路径的爆炸（min_commit_ts、max_commit_ts、async commit 的锁解析与 max_ts 约束）；任何“事务的时间戳需要保证线性一致”的需求，都要额外取一次 TSO 作为 min_commit_ts 的边界。8.5 默认关闭，只在特定优化场景开启。

**5. 批量 TSO 换延迟。** 一次 RPC 拿一批时间戳，把 TSO 往返摊薄到几乎为零；代价是时间戳“提前领走”带来的微小安全边界（需要用 max_ts 等机制保证读不到未来时间戳的值）与实现复杂度。

**6. short value 阈值 255。** 小值内联让“读一条短行”只需要一次 write CF 访问（外加锁检查），减少了 default CF 的随机读；代价是 write 记录与锁记录变大，超过阈值就要多一跳。255 是权衡，不是理论最优（第 2 篇已述）。

---

## 六、生产视角

**看什么指标**（TiDB / TiKV Grafana 面板，名称以实际版本为准）：

- **事务**：事务总数与耗时（Transaction 面板）、commit 延迟、rollback 数、write conflict 次数、lock wait 次数、重试次数（tidb_txn_retry 一类）；乐观事务冲突率。
- **TSO**：TSO 请求延迟、超时数、PD leader 状态、跨机房间 RTT。
- **锁**：lock resolve 次数、lock wait 时长、CheckTxnStatus 数。
- **GC**：safe point 是否在推进、GC 耗时、GC 失败。
- **日志**：[kv] txnLatches、慢提交日志、Write conflict 报错、deadlock 报错。

**排查表**（TiDB 提供，8.5 有）：INFORMATION_SCHEMA.TIDB_TRX（当前事务状态与 SQL）、INFORMATION_SCHEMA.DATA_LOCK_WAITS（当前锁等待）、INFORMATION_SCHEMA.DEADLOCKS（最近死锁记录）、CLUSTER_* 前缀的集群视图（pkg/infoschema/tables.go 与 cluster.go 已核验这些表名存在）。

**参数方向**（默认值来自 v8.5.8 源码，生产需压测）：

- tidb_txn_mode = "pessimistic"（默认悲观）；transaction_isolation = "REPEATABLE-READ"（默认 RR）。
- tidb_retry_limit = 10（提交阶段乐观事务自动重试上限）；悲观事务不自动重试。
- innodb_lock_wait_timeout = 50（秒，锁等待）。
- tikv_gc_life_time = 10m、tikv_gc_run_interval = 10m（pkg/store/gcworker）。
- tidb_enable_async_commit / tidb_enable_1pc 默认 false。
- tidb_low_resolution_tso 默认 OFF，更新间隔 2000ms。

**常见故障与直觉**：

- **大面积 write conflict**：热点 key 被并发更新，或事务太长带着旧快照写。先查 TIDB_TRX 看长事务，再定位热点 key（PD 的 hot region 面板）。
- **锁等待 / 死锁**：DATA_LOCK_WAITS 找等待者与持有者，DEADLOCKS 看等待环。处理：kill 长事务、拆 SQL、优化索引避免大量行锁、把热点行打散。
- **TSO 延迟上升**：PD 跨机房或 leader 抖动；看 PD 是否跟 TiDB 部署在同一机房，TSO 是否走本地代理（TSO proxy）。
- **长事务卡住 GC**：safe point 不推进，GC 老版本堆积；监控 GC safe point 与长事务是否一直存在。
- **大量重试**：乐观事务冲突率高时需要重试风暴，tidb_retry_limit 高只是掩盖问题；要么改用悲观，要么减少事务长度与冲突。
- **application 重试的坑**：外部副作用不能重放；TiDB 自动重试只保证库内事务重做，不会替应用保证幂等。

![事务排障路径](03-分布式事务Percolator与TSO-figs/fig6-troubleshoot.png)

---

## 七、横向对比与面试映射

### 7.1 Percolator vs MySQL 2PC vs Spanner vs PolarDB

| 维度 | TiDB / Percolator | MySQL 单机 + binlog 2PC | Spanner | PolarDB-X（典型） |
|---|---|---|---|---|
| 事务状态存放 | 数据本身（primary 锁 / write） | binlog 与存储引擎状态 | 数据 + 事务协调（Paxos 组） | 集中式元数据 + 存储节点 |
| 时钟 | TSO（PD 集中分配，软件） | 单机 | TrueTime（GPS/原子钟 + 等待区间） | 通常 TSO 或 HLC |
| 复制 | 每个 Region Raft | 主从 | Paxos 组 | 存储层多副本 |
| 协调者 | 每个 TiDB 节点（无状态） | 实例本身 | 事务协调者（无状态） | 通常有 GMS / 计算节点 |
| 隔离级别 | SI（RR 语义）/ RC | RR / RC | 外部一致性快照 | SI / RC |

一句话对比：**Percolator 的核心创新是“把事务状态放在 primary 上，不依赖一个必须幸存的协调者”**；Spanner 的核心创新是“用不确定时间区间 + TrueTime 获得外部一致性”；MySQL 单机靠 redo/undo 与 binlog 保证原子性，复制靠外部机制。

### 7.2 常见面试题

**问：TiDB 事务的提交流程？**
答：begin 取 start_ts → 读按 start_ts 快照 → 修改进 mem buffer → commit 时 prewrite 写 lock CF（长值写 default CF）→ 全部成功后取 commit_ts → commit primary（write CF 写记录 + 删锁）→ secondary 可异步提交 → 失败则回滚锁 / 清理。悲观事务提前 acquire_pessimistic_lock。

**问：primary 的作用是什么？**
答：事务状态的唯一锚点。锁里记录 primary 的 key；遇到锁时先查 primary 的状态（CheckTxnStatus）来决定提交还是回滚，其他 key 只是执行结果；因此不需要一个持久化的事务协调者。

**问：RC 和 RR 的区别？**
答：RR 用事务开始时的 start_ts 读整个事务的快照；RC 每条语句开始取新的读时间戳。TiDB 的 RR 是快照隔离，没有间隙锁。低精度 TSO 是 RC 的读优化（默认关闭）。

**问：TSO 如何保证单调？**
答：PD 的 TSO 由“物理毫秒 + 逻辑计数”组成，集中分配并持久化，保证严格递增；事务 commit_ts 必须在 start_ts 之后申请，于是快照读可以按 commit_ts 比较。

**问：乐观与悲观怎么选？**
答：冲突少、延迟敏感的分析/批处理可乐观；热点更新、强一致 OLTP 用悲观（默认）。悲观事务的提交不自动重试，需要应用处理锁超时与死锁。

**问：为什么需要 TTL？**
答：锁必有过期，否则崩溃的事务会永久挡住 key。TTL 过期 + primary 无提交记录 → 回滚；TTL 未过期 → 视为活着（可推进 min_commit_ts 让读绕开）。

### 7.3 容易答错的点

- 说“commit 成功必须所有 key 都写完”——错，primary 成功即成功。
- 说“看到锁就等”——错，要先 CheckTxnStatus。
- 说“TiDB 默认乐观事务”——错，8.5 默认 tidb_txn_mode=pessimistic。
- 说“TSO 每次请求都打 PD”——对 but 有批量；更准确是“按需获取，批取摊薄”。
- 说“TTL 到了就回滚”——不完整，要结合 primary 的提交记录与 min_commit_ts。

---

## 八、写在最后

把这一篇压成三条规则：

1. **事务状态只看 primary**：锁、提交记录都写在数据里；primary 是状态锚点，其他 key 是进度。
2. **两个时间戳定义可见性**：start_ts 定读快照，commit_ts 定生效时间；commit_ts 在 prewrite 全部成功后申请，保证单调与快照隔离。
3. **冲突分两类**：写冲突（提交时发现旧快照被改）走重试；锁冲突走 CheckTxnStatus → 回滚 / 等待 / 推进 / 补齐。

关键数字速查：

| 数字 / 名称 | 含义 |
|---|---|
| 18 / 46 | TSO 低 18 位逻辑计数，高 46 位物理毫秒（TSO_PHYSICAL_SHIFT_BITS=18） |
| 255 | SHORT_VALUE_MAX_LEN，短值内联在 lock / write 记录 |
| 3 秒 / 20 秒 | client-go 锁 TTL 默认基数 3s，上限 20s（大事务按 sqrt 放大） |
| 2 / 3 | 3 副本多数派：Leader + 1 Follower |
| 10 | tidb_retry_limit 默认 10（乐观事务自动重试） |
| 50 秒 | innodb_lock_wait_timeout 默认 50s（锁等待） |
| 10 分钟 | tikv_gc_life_time / GC 运行间隔默认 10m |
| pessimistic / RR | 默认 tidb_txn_mode 与 transaction_isolation |
| false / false | tidb_enable_async_commit / tidb_enable_1pc 默认值 |

下一篇：**T4 · 优化器与执行引擎**——一条 SQL 从语法树到物理计划：统计信息、代价模型、索引选择与下推，以及 Chunk 执行引擎，为什么同一条 SQL 快慢差百倍。

---

*来源与核验：源码引用自 TiDB v8.5.8（commit 8b857ef）、client-go（commit c3b5079）、TiKV v8.5.8（commit a1fdd6a）、PD v8.5.8（commit 4ecadf2）。关键文件：client-go 的 txnkv/transaction/{txn.go,2pc.go,prewrite.go,commit.go,pessimistic.go,cleanup.go}、txnkv/txnlock/lock_resolver.go、oracle/{oracle.go,oracles/pd.go}；TiKV 的 src/storage/txn/actions/{prewrite.rs,commit.rs,check_txn_status.rs,acquire_pessimistic_lock.rs,cleanup.rs}、src/storage/txn/commands/resolve_lock.rs；TiDB 的 pkg/session/{session.go,txn.go}、pkg/sessiontxn/isolation/{base.go,optimistic.go,repeatable_read.go,readcommitted.go}、pkg/sessionctx/variable/{tidb_vars.go,sysvar.go}、pkg/store/gcworker/gc_worker.go、pkg/infoschema/{tables.go,cluster.go}；PD 的 pkg/tso/*、pkg/mcs/tso/server/grpc_service.go、client/clients/tso/stream.go。默认值取自源码的常量与系统变量定义；时间戳位宽来自 PD 的 TSO 实现（TSO_PHYSICAL_SHIFT_BITS=18）。*
