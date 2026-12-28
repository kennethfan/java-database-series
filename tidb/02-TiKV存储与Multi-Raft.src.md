# TiDB 源码深挖 ②/10 · Multi-Raft、RocksDB 与 MVCC：一个 Region 的写入何时算成功？

**在 TiDB 里执行一条 INSERT，收到“成功”的那一刻，数据一定在三台 TiKV 的磁盘上吗？不一定。它先在 Region Leader 上变成一条 Raft 日志，复制到多数派（3 副本里 2 份落盘），再由 Leader 把日志 apply 进 RocksDB，才能返回成功；两个 Follower 此时可能还没 apply。同样是“写进去了”，committed 与 applied 在 TiKV 里是两个不同阶段；而读一条数据，又要先过 Leader 读一致性，再在 MVCC 的三个列族里找出 commit_ts 小于等于 read_ts 的那个版本。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 TiDB 子系列第二篇（核心篇）。第 1 篇讲了一张表如何变成有序 KV、表 / 行 / 索引怎么映射、Region 是什么；这一篇往下钻一层，讲 **TiKV 内部的存储引擎、Multi-Raft 与写读路径**。
>
> **源码版本**：TiKV v8.5.8（tag v8.5.8，commit a1fdd6a）、TiDB v8.5.8、PD v8.5.8；涉及 components/raftstore/src/store/peer.rs、components/raftstore/src/store/fsm/peer.rs、components/raftstore/src/store/fsm/apply.rs、src/storage/txn/scheduler.rs、src/storage/txn/actions/prewrite.rs、src/storage/mvcc/reader/point_getter.rs、src/server/raftkv/mod.rs、components/txn_types/src/types.rs、components/raftstore/src/store/snap.rs 等。

---

## 一、先说人话：TiKV 里的五个角色

第 1 篇已经建立了三个坐标：TiDB 管算、TiKV 管存、PD 管路由与时钟；表、行、索引被 tablecodec 编码成有序 KV，每段连续 key 组成一个 Region，每个 Region 默认 3 副本。这一篇要回答的是：**一条 KV 读写命令进入 TiKV 之后，内部经过了哪些层，什么时候才算成功。**

先看一张节点内部的剖面图（图 1）：

- **gRPC 服务层**：src/server/service/kv.rs 暴露 kv_get、kv_prewrite、kv_commit、kv_scan、coprocessor 等 RPC，是 TiDB 与 TiKV 之间的协议边界。
- **事务调度层**：src/storage/txn/scheduler.rs 的 Scheduler 接收读写命令，做流控、资源控制、按 key 申请 latch（同 key 并发互斥），再送给执行线程。
- **MVCC 层**：src/storage/mvcc 把一次事务命令翻译成对 default / lock / write 三个 CF 的修改或读取。
- **Raftstore**：components/raftstore 维护每个 Region 的 Raft 状态机。每个节点上有 store FSM、peer FSM、apply FSM 三类状态机；写命令先被 Leader 提议成 Raft 日志，复制到多数派并提交后，才由 apply FSM apply 到引擎；读命令走 lease read 或 ReadIndex 保证读到已 apply 的最新数据。
- **存储引擎**：RocksDB。数据在 default / lock / write 等列族里，Raft 日志走 raft CF 或独立的 Raft Engine。
- **PD（不在这条数据路径上）**：它给客户端提供 Region 路由、给 TiKV 提供调度指令；TiKV 通过心跳向它汇报 Region 与 Store 状态。

![TiKV 节点内部分层](02-TiKV存储与Multi-Raft-figs/fig1-tikv-layers.png)

把这条链路浓缩成两句话：

- **写 = 提议日志 → 多数派落盘 → 提交 → Leader apply → 返回**。返回成功时，Leader 已经 apply；Follower 只保证日志复制到了多数派，apply 可以稍后完成。
- **读 = 确认自己是够新的 Leader（lease / ReadIndex）→ 等本地 applied 追上 → 在 MVCC 快照里按时间戳找版本**。读不会修改数据，但如果遇到未提交的锁，就可能要等或报冲突（留给第 3 篇）。

这两个“确认”加上 MVCC 的版本规则，基本解释了 TiKV 大多数看起来“反直觉”的行为。

---

## 二、背景与常见误区

### 2.1 为什么不是一个 Raft 组管整个集群

单 Raft 组只有 Leader 一个入口，所有写入都要过它；组内日志按顺序提交，吞吐有上限。TiKV 的做法是**把数据切成很多 Region，每个 Region 一个独立的 Raft 组**，也就是 Multi-Raft：

- 不同的 Region 可以在不同的节点上各自选 Leader，写入并行；
- 一个 Region 的 Leader 挂了，只影响这个 Region 的一小段时间；
- 扩缩容、搬迁副本以 Region 为单位，粒度足够小。

代价是元数据与调度变复杂：Region 的数量、Leader 分布、副本位置、心跳与分裂合并，都要一套调度者（PD）来管——这正是第 5 篇的主题。

### 2.2 为什么 Raft 日志不和数据混在同一个地方

Raft 日志是**追加写**、生命周期短（提交并 apply 之后可以 GC）；业务数据要支持**随机点查、范围扫描、多版本**。把两类负载塞进同一个引擎，日志回收和 compaction 会互相影响，也会让存储引擎的 LSM 层次更难调。所以 TiKV 把 Raft 日志放在独立位置：raft CF 或独立的 Raft Engine（默认 raft_base_tick_interval 等参数决定心跳与选举节拍，日志引擎则按部署配置选择）。数据只留在数据 CF 里，日志可以按 applied / committed 进度安全回收。

### 2.3 为什么用 LSM，而不是 B+ 树

InnoDB 用 B+ 树页：随机写要改页，靠 buffer pool 与 redo 缓解；TiKV 选择 RocksDB（LSM 树）：写入先写 WAL 与内存 memtable，顺序写盘；查询则要先查 memtable，再按层查 SST，靠 block cache 与 bloom filter 减少读放大。LSM 换来的是更高的写吞吐和更好的顺序写特性，代价是写放大（compaction 会重写数据）、读放大与空间放大。第 1 篇提到 TiKV 的 Region 默认按 256MB 分裂，也是 LSM 风格“大块顺序数据”与调度粒度折中的结果。

### 2.4 五个常见误区

1. **“写成功就说明三台 TiKV 磁盘上都有这份数据”**：错。3 副本只需要多数派（2 份）确认日志即可提交；Leader 在提交后 apply 并把结果返回，Follower 可能还没 apply。
2. **“日志提交了（committed），读就一定能读到”**：不一定。读取要求先确认 Leader 身份并等待本地 applied 追到对应的 read index；刚提交但还没 apply 的日志，在本地状态机里还看不到。
3. **“3 个 TiKV 节点就是 3 份全量数据”**：错。数据按 Region 切片，每个 Region 才有 3 个副本；每个 TiKV 节点只承载一部分 Region 的 Peer。
4. **“Region 越小越好”**：不是。Region 太小会让心跳、调度与元数据膨胀；太大会让热点更难打散、快照与迁移更慢。TiKV 8.5 默认的 region-split-size 是 256MB，默认 region-split-keys 按每 MB 10000 个 key 推算（256 万）。这是新区间内负载、迁移与元数据之间的折中。
5. **“删除了数据，磁盘空间马上释放”**：MVCC 里删除是写一条删除记录 / 打删除标记，旧版本要等 GC，LSM 的空间要等 compaction 回收。

---

## 三、核心数据结构：从 Region 到 RocksDB

### 3.1 节点内部四层与一次请求的落点

再看图 1 的分层，每一层都有明确的源码边界：

- **RPC 入口**：src/server/service/kv.rs。真正把 KV 请求转成存储调用的，是 src/server/raftkv/mod.rs 里的 RaftKv：它实现 KvEngine 的 async_write / async_snapshot，把事务层的写与快照翻译成 Raft 命令发给 raftstore。
- **调度器**：src/storage/txn/scheduler.rs。Scheduler::run_cmd 是写命令入口（读命令也有对应的读池路径）：先做流控与准入控制，再为命令分配 Task，通过 latch 机制按 key 加锁（同一 store 内同一 key 的写命令互斥），拿到 latch 后才真正执行。latch 是内存层面的并发控制，不是事务锁；事务锁在 MVCC 的 lock CF 里，第 3 篇展开。
- **MVCC 与命令**：src/storage/mvcc/txn.rs 的 MvccTxn 把写入收集成 modify 列表（对某个 CF 的 Put / Delete），由命令层（src/storage/txn/commands）决定读还是写；src/storage/mvcc/reader 负责从 CF 里读版本。
- **Raftstore**：components/raftstore/src/store。每个节点有一个 store FSM，管所有 Region 的定时 tick、PD 心跳、Raft 消息分发；每个 Region 对应一个 peer FSM 和一个 apply FSM；store FSM 通过 router 把消息分给具体的 peer，peer FSM 处理 propose / ready / read index；apply FSM 批量把 committed 条目写入引擎。
- **引擎**：src/storage 和 components/engine_rocks 等。数据与 Raft 日志的物理落盘都在引擎层完成。

### 3.2 Region、Peer 与 Multi-Raft

**Region 是一段 key 区间加上元数据**：它记录 [start_key, end_key)、Region ID、region_epoch（version 与 conf_ver，用来拒绝过期的路由请求）、所属的 Region 路由树。**Peer 是某个 Region 在某个 Store 上的副本**，有 peer_id、store_id 和角色（Leader / Follower），多个 Peer 组成一个 Raft 组。3 副本就是 3 个 Peer；其中一个是 Leader，其余是 Follower。

一个 TiKV 节点上会同时有大量 Peer（不同 Region 的副本）。每个 Peer 有自己的 Raft 状态机（RawNode）、自己的日志与进度；有写入时每个 Region 独立地复制、独立地选举、独立地 apply。图 2 用第 1 篇的 users 表那 3 个 Region 举例：Region 1 的 Leader 在 TiKV-A，Region 2 的在 TiKV-B，Region 3 的在 TiKV-C，三个 Region 互相独立，不会因为一个 Region 卡住就拖住另外两个。

![Multi-Raft：3 节点 × 3 Region × 3 副本](02-TiKV存储与Multi-Raft-figs/fig2-multraft.png)

> **示意**：图里的 Leader 分布是为了说明“每个 Region 各自选举、Leader 可打散”，不是固定规则。实际 Leader 位置由 Raft 选举与 PD 调度决定；PD 会尽量把 Leader 均衡到不同节点。

每个 Region 在节点上还有本地元数据（region state、raft state 等），重启时要靠这些本地状态恢复出 Peer，再与其余副本重新建立联系；若本地没有某个 Region 的元数据或日志落后太多，就要通过快照获取状态（4.4 节）。

请求里带着 region_id 与 region_epoch。Region 分裂、合并或成员变更会推高 epoch；TiKV 校验不通过时返回 EpochNotMatch（响应里带上最新 Region 列表），客户端据此刷新路由再重试；不是 Leader 则返回 NotLeader。这两类错误是扩容、分裂、Leader 迁移过程中“读不丢、写不错”的路由保护。

### 3.3 三类状态机：propose 与 apply 各做什么

Raftstore 内部按状态机分工，是为了把不同性质的工作隔离开来：

- **Store FSM**：处理与整个 Store 相关的消息——定时器 tick（推进 Raft 时钟）、PD 心跳、split check 结果、配置变更等。它像一个调度中心，把消息分发给具体的 peer FSM 或 apply FSM。
- **Peer FSM**：每个 Region 一个。处理 Raft 消息（AppendEntries、Vote 等）、处理来自客户端的 propose（先用 Peer::propose 判断请求类型：本地读、ReadIndex、普通提议、conf change 等），驱动 raft-rs 的 RawNode 产出 Ready：要持久化的日志、要发给其他副本的消息、可提交的条目、要应用的快照等。
- **Apply FSM**：把已提交的条目按序 apply 到 RocksDB，并回写 apply 进度（applied_index）、回调客户端。apply 完成后，KV 状态才对读可见。

两个词必须分清：

- **committed**：Raft 日志达到多数派并被 Leader 确认提交（commit index 推进），条目状态“已定”。此时数据还可能在 Raft 日志里，尚未写进 KV 引擎。
- **applied**：条目被状态机执行（写 RocksDB / 执行 admin 命令），本地 KV 才能读到。只有 applied index 追上 read index，读才能看到对应写入。

FSM 模型让同一 Region 的所有事件按顺序逐个处理，避免线程间争用；batch system 再把大量 Ready、消息、apply 请求合并处理，减少线程切换与锁开销。这也是 T2 里“读为什么有时要等”的根源之一：写入 committed 了，但本地 apply 还没追上。

### 3.4 MVCC 落盘：三种 CF 与 short value

第 1 篇已经给出了 TiKV 的物理 key 形态：数据前缀 z + 编码后的用户 key（外加 8 字节时间戳），并放在不同 CF。这里把三种 CF 讲得更具体一点：

- **lock CF**：key = z + key，value 是事务锁信息（锁类型、primary、start_ts、ttl、for_update_ts 等）。它代表“有一个未提交的事务正在改这个 key”。
- **write CF**：key = z + key + commit_ts，value 是一条 write 记录（写类型 Put / Delete / Rollback / Lock，start_ts 等）。commit_ts 就在 key 的尾部，所以“找某个时间点之前的最近一次提交”就是在 write CF 里做前缀 seek。
- **default CF**：key = z + key + start_ts，value 是写入的值（当值较长时）。

这里有个容易被忽略的优化：**短值内联（short value）**。components/txn_types/src/types.rs 定义 SHORT_VALUE_MAX_LEN = 255。prewrite 阶段（src/storage/txn/actions/prewrite.rs）如果值不超过 255 字节，**不写 default CF**，而是把值放进 lock 记录的 short_value 字段；commit 时再把 short_value 搬进 write 记录。于是读短值时，只要在 write CF 找到提交记录就能直接拿到值，不必再去 default CF。只有值超过 255 字节，才写入 default CF，commit_ts 对应的 write 记录里不带值，读时按 start_ts 去 default CF 取。

这也修正了一个容易想当然的说法：“读一行就是查 default CF”。准确说是：**先查 lock CF 确认没有冲突，再查 write CF 找到可见的提交；write 记录带 short_value 就直接返回，否则再按 start_ts 查 default CF**。

### 3.5 RocksDB：把一次 apply 写成 LSM 树

apply FSM 把多个条目的修改累积成一个 WriteBatch，然后交给 RocksDB。LSM 的写入路径（图 3）：

1. WriteBatch 写入 WAL（预写日志，按配置决定是否 sync）；即使进程崩溃，重启后也能从 WAL 恢复内存里还没刷盘的数据。
2. 写入可写 memtable（内存里按 key 有序）；写满后变成不可变 memtable，同时开新的可写 memtable。
3. Flush 把不可变 memtable 写成 SST 文件，放到 L0 层。
4. 后台 compaction 把 L0 / L1 / ... 各层的 SST 合并、去重、删除旧版本；空间回收与写放大主要发生在这一步。
5. 读的时候按 memtable → 不可变 memtable → 各层 SST（借助 bloom filter 与 block cache）查找。

![RocksDB 的 LSM：写 WAL → memtable → SST → compaction](02-TiKV存储与Multi-Raft-figs/fig3-lsm.png)

RocksDB 的列族（CF）共享一个数据库实例，但各自有独立的 memtable 与 SST 集合；TiKV 用不同 CF 分开不同类型的数据（default / lock / write / raft，见 components/engine_traits/src/cf_defs.rs）。apply 的 WriteBatch 可以同时改多个 CF，RocksDB 通过一次原子写入保证这批修改一起生效。

---

## 四、关键流程

### 4.1 写路径：从 kv_prewrite 到“返回成功”

以一条事务写命令（比如 prewrite 或 commit）为例，完整路径如图 4：

![一次写入：从 gRPC 到返回成功](02-TiKV存储与Multi-Raft-figs/fig4-write-path.png)

**第一步：进入调度器。** gRPC 把请求转给 Storage，再交给事务调度器。Scheduler::run_cmd 先做流控与准入控制（资源组、内存配额等），然后用 Task 封装命令，进入 schedule_command：

```rust
// src/storage/txn/scheduler.rs（TiKV v8.5.8，节选）
pub(in crate::storage) fn run_cmd(&self, cmd: Command, callback: StorageCallback) {
    ...
    match self.apply_admission_control(&cmd) {
        Some(resource_control::AdmissionDecision::Reject) => {
            Self::fail_with_busy(tag, callback.into());
            return;
        }
        Some(resource_control::AdmissionDecision::Delay(delay)) => {
            self.schedule_after_admission_delay(cmd, callback, delay);
            return;
        }
        _ => {}
    }
    let cid = self.inner.gen_id();
    if let Ok(task) = Task::allocate(cid, cmd, self.inner.memory_quota.clone()) {
        self.schedule_command(
            task,
            SchedulerTaskCallback::NormalRequestCallback(callback),
            None,
        );
    } else {
        Self::fail_with_busy(tag, callback.into());
    }
}
```

调度器按命令涉及的所有 key 去申请 latch：同一个 store 上，两个修改同一 key 的命令不能并行执行（这也是为什么 TiKV 在单 key 上能保证顺序）。拿到 latch 后进入执行阶段：命令层调用 MvccTxn 生成 modify 列表——prewrite 写 lock CF，值 >255B 时同时写 default CF；commit 写 write CF 并删除 lock 等。具体的事务规则与冲突判断在第 3 篇展开。

**第二步：交给 Raftstore。** 事务层把“要写到哪个 CF 的哪些 key”封成 WriteData，调用 RaftKv 的 async_write。写请求实际上被包装成一个 RaftCmdRequest（携带命令 header、flags 等），通过 router 发给本节点的 Region peer。如果本节点不是这个 Region 的 Leader，会返回 not leader 错误，由客户端带新路由重试（TiDB 侧的 client-go 负责）。

**第三步：Leader 提议并复制。** peer FSM 把请求交给 Peer::propose。它先检查 Region epoch 是否匹配、请求类型是什么（读？写？管理命令？），再决定策略：

```rust
// components/raftstore/src/store/peer.rs（TiKV v8.5.8，节选）
pub fn propose<T: Transport>(
    &mut self,
    ctx: &mut PollContext<EK, ER, T>,
    mut cb: Callback<EK::Snapshot>,
    req: RaftCmdRequest,
    mut err_resp: RaftCmdResponse,
    mut disk_full_opt: DiskFullOpt,
) -> bool {
    ...
    let policy = self.inspect(&req);
    let res = match policy {
        Ok(RequestPolicy::ReadLocal) | Ok(RequestPolicy::StaleRead) => {
            self.read_local(ctx, req, cb);
            return false;
        }
        Ok(RequestPolicy::ReadIndex) => return self.read_index(ctx, req, err_resp, cb),
        Ok(RequestPolicy::ProposeNormal) => {
            self.check_normal_proposal_with_disk_full_opt(ctx, disk_full_opt)
                .and_then(|_| self.propose_normal(ctx, req))
        }
        Ok(RequestPolicy::ProposeConfChange) => self.propose_conf_change(ctx, req),
        Err(e) => Err(e),
    };
    ...
}
```

普通写走 ProposeNormal：Leader 把命令追加到自己的 Raft 日志并持久化，再向所有 Follower 发送 AppendEntries。Follower 收到后把日志追加并持久化，返回成功。3 副本时，Leader 自己算一份，再加上任意一个 Follower 成功，就达到多数派（2/3）。

**第四步：提交与 apply。** 多数派确认后，Leader 的 commit index 前进到该日志位置，把“已提交的条目”交给 apply FSM。apply FSM 执行命令（写 RocksDB 的 WriteBatch），完成后调用回调，客户端才收到成功响应。apply 的落盘就是前面说的 LSM 流程：apply 侧的 write_to_db：

```rust
// components/raftstore/src/store/fsm/apply.rs（TiKV v8.5.8，节选）
pub fn write_to_db(&mut self) -> (bool, Option<SequenceNumber>) {
    let need_sync = self.sync_log_hint && !self.disable_wal;
    ...
    if !self.kv_wb_mut().is_empty() {
        let mut write_opts = engine_traits::WriteOptions::new();
        write_opts.set_sync(need_sync);
        write_opts.set_disable_wal(self.disable_wal);
        ...
        let seq = self.kv_wb_mut().write_opt(&write_opts).unwrap_or_else(|e| {
            panic!("failed to write to engine: {:?}", e);
        });
        ...
        self.kv_wb_mut().clear();
    }
    ...
    (need_sync, seqno)
}
```

**Follower 呢？** Follower 只负责把日志复制到本地，等 Leader 通过心跳或后续日志告知 commit index 后再 apply。所以“Leader 返回成功”不等于“所有 Follower 都已 apply”；如果某个 Follower 落后太多，日志被 GC 掉了，它就需要快照（4.4 节）。

如果 Leader 在多数派确认前崩溃，这条日志可能只存在于少数派，新 Leader 选举出来后会被截断——客户端会收到失败或超时，由上层重试；如果已经提交但响应在路上丢了，客户端重试同样的事务时，就要靠事务状态检查与幂等规则判断（留给 T3 的 Percolator 恢复展开）。所以“写了但报错”不等于“一定没写进去”，生产上要配合事务重试与状态检查。另外，Leader 写成功也不是“写进了某个固定磁盘页”——apply 写入的是 RocksDB 的 WAL / memtable（取决于配置是否 sync），最终由 flush 与 compaction 落成 SST。

**写命令的“成功”边界**：请求成功返回时，该条目的日志已在多数派持久化（committed），并且 Leader 已 apply 进本地 RocksDB；但单个 Follower 可能尚未 apply，整组最最终的持久状态取决于后续 apply 与 flush。换成面试里的说法：写成功的最小条件是**多数派日志持久化 + Leader apply 完成**，而不是“全部副本都写完”。

### 4.2 读路径：ReadIndex / lease read + MVCC 快照

读路径比写短，但多了两个保证：**Leader 是否还是真 Leader**、**本地的数据是否已经 apply 到 read index**。这两个保证靠读一致性机制解决，然后再进 MVCC。

![一次读取：读一致性与 MVCC 三 CF](02-TiKV存储与Multi-Raft-figs/fig5-read-path.png)

**读一致性：lease read 与 ReadIndex。** TiKV 的 Peer::read_index 里能看出两条路径：

- 如果本节点是 Leader 且当前 leader lease 仍然有效（在 raft_store_max_leader_lease 之内），读请求可以在本地直接处理——这就是 lease read：省去一次与多数派的通信，依赖“Leader 在租约期内不会出现新 Leader”这一前提（依赖时钟假设，配置与时序要谨慎）。
- 如果 lease 无效、或请求来自 Follower（replica read / follower read），就要走 ReadIndex：Leader 向多数派确认当前的 commit index（一次多数派心跳式确认），然后把 commit index 作为 read index 返回；发起读的节点等待本地 applied index 追到这个 read index 后，才能从本地快照里读。

```rust
// components/raftstore/src/store/peer.rs（TiKV v8.5.8，节选）
fn read_index<T: Transport>(
    &mut self,
    poll_ctx: &mut PollContext<EK, ER, T>,
    mut req: RaftCmdRequest,
    mut err_resp: RaftCmdResponse,
    cb: Callback<EK::Snapshot>,
) -> bool {
    if let Err(e) = self.pre_read_index() {
        ...
        return false;
    }
    let now = monotonic_raw_now();
    if self.is_leader() {
        let lease_state = self.inspect_lease();
        if can_amend_read::<Callback<EK::Snapshot>>(
            self.pending_reads.back(),
            &req,
            lease_state,
            poll_ctx.cfg.raft_store_max_leader_lease(),
            now,
        ) {
            let commit_index = self.get_store().commit_index();
            if let Some(read) = self.pending_reads.back_mut() {
                read.push_command(req, cb, commit_index);
                return false;
            }
        }
    }
    ...
}
```

注意这里的 pending_reads 合并：同一个租约内多个读请求可以合并等待一次 ReadIndex，是常见的减少多数派通信的手段。

**进入 MVCC。** 读请求拿到 start_ts（TiDB 事务的时间戳，或者 TiDB 低精度 TSO 优化下的读时间戳）后，TiKV 在本地构造快照，再执行点查或范围扫描。点查的核心是 PointGetter::get_entry：

```rust
// src/storage/mvcc/reader/point_getter.rs（TiKV v8.5.8，节选）
pub fn get_entry(
    &mut self,
    user_key: &Key,
    load_commit_ts: bool,
) -> Result<Option<ValueEntry>> {
    fail_point!("point_getter_get");
    if need_check_locks(self.isolation_level) {
        // Check locks that signal concurrent writes for `Si` or more recent writes for `RcCheckTs`.
        if let Some(lock) = self.load_and_check_lock(user_key, !load_commit_ts)? {
            debug_assert!(!load_commit_ts);
            return self
                .load_data_from_lock(user_key, lock)
                .map(|o| o.map(ValueEntry::from_value));
        }
    }

    self.load_data(user_key, load_commit_ts)
}
```

顺序是：

1. **lock CF**：如果开启锁检查（不同隔离级别策略不同），先查这个 key 有没有未提交的锁；如果有，按锁的类型与当前事务状态判断是等待、读取已提交值还是报冲突（第 3 篇展开）。
2. **write CF**：在这个 key 的提交记录里，找 commit_ts ≤ read_ts 的最新一条；找到后按写类型（Put / Delete / Rollback 等）决定是否有值。
3. **取 value**：若 write 记录带 short_value（≤255B），直接返回；否则用它的 start_ts 去 default CF 取对应版本的值。
4. 返回结果；如果读到更新的未提交版本或遇到异常版本，还会做相应检查（load_data 内部的 newer-ts 检查）。

读请求本身不经过写调度器的 latch 队列，而是在读池中执行，底层取一个 RocksDB snapshot（同一时刻的文件视图）并限制在目标 Region 的 key 范围内；TiDB 传来的 start_ts 决定 MVCC 可见性，RocksDB snapshot 提供物理一致性。两者是不同层次的“快照”，不要混为一谈。

范围扫描走 Scanner：按 key 顺序在 write CF 上迭代，对每条记录做同样的可见性判断；边界与锁检查由 storage 的锁管理/冲突处理配合完成。读路径里的多少次“等待”，基本都能对应到上面前三步：等待 ReadIndex、等待锁、等待默认值块的磁盘或 block cache。

### 4.3 Region 分裂：大 Region 怎么变成两个小 Region

Region 不能无限增长，否则单 Region 的热点、快照、迁移都会更难。分裂的触发与执行大致是（图 6 上半）：

- TiKV 侧有 split check（定期检查 Region 的大小与 key 数，也支持近似统计）；当超过阈值（8.5 默认 256MB，默认 key 阈值 256 万）时，计算一个合适的 split key。
- split check 结果通过调度任务向上请求；PD 侧为新的 Region / Peer 分配 ID（AskSplit / AskBatchSplit 流程），再由 TiKV 在对应 Region 的 Raft 组里提交 AdminCmd（Split / BatchSplit）。
- apply 这个 admin 命令时，TiKV 不是把数据“搬”到新机器：**分裂只是把原来一个 Region 的 key 区间拆成两段（或多段）并生成新的 Region 元数据与 Peer**；RocksDB 里的数据本来就按 key 存着，各自落在新区间里，不需要重写。新生成 Peer 的路由信息通过心跳上报给 PD，PD 再更新全局路由。
- 分裂后，新 Region 各自选 Leader、各自复制；PD 可以把新 Region 的副本调度到其他节点来均衡负载。

![Region 的生命周期：分裂与快照](02-TiKV存储与Multi-Raft-figs/fig6-region-lifecycle.png)

### 4.4 Snapshot：新副本与落后副本怎么追

当一个 Region 增加副本，或某个 Follower 落后太多、日志已经被回收时，Leader 只能发快照：

- **生成**：Leader 对目标 Region 的 key 区间，在引擎快照上生成各 CF 的 SST 文件（Snap::build），随元数据一起打包；按是否允许拆分成多个文件、是否用于 balance 等参数决定细节。
- **传输**：通过 gRPC 把快照文件流式发给目标节点；目标节点写到磁盘并校验（SST 文件 + 校验和）。
- **应用**：目标节点 apply 快照（Snap::apply），优先走 SST ingest 路径（直接把 SST 文件 ingest 进 RocksDB，少一次重写）；不满足 ingest 条件或允许 plain apply 时，逐条写入。快照带有 Region 元数据与 applied index，完成后该 Peer 才参与后续 Raft 日志复制。

```rust
// components/raftstore/src/store/snap.rs（TiKV v8.5.8，节选）
pub fn apply<EK: KvEngine>(&mut self, options: ApplyOptions<EK>) -> Result<()> {
    let apply_without_ingest = self
        .mgr
        .can_apply_cf_without_ingest(self.total_size(), self.total_count());
    ...
    for cf_file in &mut self.cf_files {
        if cf_file.size.is_empty() {
            continue;
        }
        let cf = cf_file.cf;
        if plain_file_used(cf_file.cf) {
            ...
        } else if apply_without_ingest {
            // Apply the snapshot without ingest, to accelerate the applying process.
            snap_io::apply_sst_cf_files_without_ingest(...)?;
        } else {
            // Apply the snapshot by ingest.
            snap_io::apply_sst_cf_files_by_ingest(
                clone_files.as_slice(),
                &options.db,
                cf,
                enc_start_key(&region),
                enc_end_key(&region),
            )?;
        }
    }
    Ok(())
}
```

快照是重操作：读全量 Region 数据、网络传输、写盘、ingest，都会占 IO 与带宽。生产上看到 snapshot 大量堆积、apply 慢，往往意味着节点磁盘或网络成了瓶颈，或者有节点频繁上下线。进程重启时则是另一条恢复路径：从本地持久化的 Region 状态与 Raft 状态恢复 Peer，重放已提交但未 apply 的日志；apply 进度也会持久化，避免重复 apply。

---

## 五、设计取舍

**1. Multi-Raft：并行度 vs 元数据与调度。** 每个 Region 一个 Raft 组，换来写入的并行度与故障隔离，代价是海量的独立状态机、心跳、选主和调度。TiKV 用 store / peer / apply 三类 FSM + batch system 把线程开销压下来，用 PD 统一做副本与 Leader 的均衡。代价在规模特别大时依然存在（数十万 Region），所以 Region 大小阈值不能太小。

**2. FSM 单线程 + 批处理。** 同一个 Region 的 Raft 消息、propose、apply 都按顺序处理，逻辑更简单，也不需要在热路径上到处加锁；批处理减少上下文切换与系统调用。代价是单 Region 的吞吐被单线程处理能力限制（靠 Region 数量横向扩展），且大量小 Region 时调度成本上升。

**3. 为什么用 LSM。** 顺序写、写吞吐高、压缩节省空间；代价是读放大（memtable + 多层 SST）、写放大（compaction）与空间放大（旧版本与 tombstone）。TiKV 用 block cache、bloom filter、分区压缩与 compaction 策略来缓解读放大；监控里的 compaction pending、write stall、磁盘写带宽是 LSM 健康度的关键指标。

**4. Raft 日志与数据分离。** 日志是短生命周期、顺序写；数据是长生命周期、随机读。放一起会让 compaction 与日志回收相互影响。独立 raft CF / Raft Engine 让日志可以按条目批量回收，也让数据引擎的 LSM 布局更稳定。

**5. short value 的 255 字节阈值。** 值小就内联进 lock / write 记录，省掉一次 default CF 写与读；值大就放 default CF，避免 write 记录膨胀拖慢扫描。255 是一个工程折中，不是理论最优；读路径因此要“先 write 后 default”，也增加了分支与实现复杂度。

**6. ReadIndex / lease read 的取舍。** lease read 省去多数派往返，延迟更低，但依赖时钟与租约假设，租约过期或时间异常时要退化为 ReadIndex；ReadIndex 多一次通信但更稳妥，也支持 follower read。追求强一致的默认读写会偏向安全路径；读多写少、延迟敏感的场景才更关注 lease read 带来的收益与边界。

**7. 快照 vs 日志追赶。** 日志还在就继续追加复制（便宜）；日志被 GC 了只能发快照（贵）。因此 Raft log GC 与 snapshot 策略要平衡：GC 太激进会导致频繁快照，太保守则占磁盘。

---

## 六、生产视角

**看什么指标**（TiKV / PD 的 Grafana 面板是起点，不同版本的面板名以实际部署为准）：

- **Region 与副本**：Region 数、pending peers、Region leader 分布是否均匀、Store 之间的 Region 迁移与调度速度。
- **Raftstore**：raftstore CPU、propose 成功率、append / commit 延迟、apply wait 与 apply 耗时、read index 相关指标（lease 是否失效、ReadIndex 请求耗时/次数）；日志 GC 与快照的生成/发送/应用速率与积压。
- **RocksDB**：compaction pending bytes、write stall、write amplification、block cache 命中率、WAL 同步延迟、SST 文件数与每层大小。
- **请求与调度**：scheduler latch wait / busy、grpc 延迟、事务冲突与锁等待（第 3 篇）、读写超时与重试。

**关键参数方向**（默认值来自 v8.5.8 源码，生产必须结合压测）：

- Region 大小：region-split-size 默认 256MB；region-split-keys 默认按 256MB × 10000 = 256 万估算；region-split-check-diff 控制检查差异阈值。
- Raft 时序：raft-base-tick-interval 默认 1s，raft-heartbeat-ticks 默认 2，raft-election-timeout-ticks 默认 10（另派生出最小/最大选举超时范围）。
- 省略默认值的 hibernate-regions 默认开启（components/raftstore/src/store/config.rs 的 hibernate_regions: true）；对空闲 Region 休眠减少心跳。
- RocksDB 的 write buffer、block cache、compaction 线程、sync 配置属于引擎层调优，和机型、盘型强相关，不建议直接抄网上的数值。

**常见故障与直觉**：

- **单个 Region 热点**：大量请求打到一个 Region 的一个 Leader，CPU/IO 上不去别的节点。先看 hot region 图与业务 key 分布（自增主键写尾部、单调递增的时间键），再考虑打散主键、分表或让 PD 做热点调度（T5/T9）。
- **apply 慢 / apply wait 上升**：apply FSM 是单 Region 串行，磁盘慢或 compaction 抢占会导致 apply 积压；committed 了但读不到、写响应慢，都可能是这里。
- **Region 太多**：心跳压力、PD 调度与内存占用上升；检查是否有大量小 Region（频繁分裂、空 Region 合并策略）。
- **快照风暴**：节点频繁上线或日志 GC 激进，导致 snapshot 大量生成；控制节点上下线节奏、排查慢节点与日志 GC 参数。
- **容量与回收**：删除数据不等于立刻释放磁盘；MVCC 版本要等 GC，LSM tombstone 要等 compaction；写放大高的业务要提前规划盘与 compaction 带宽。

**扩缩容时的行为**：加 TiKV 节点后，PD 会把某些 Region 的副本迁过去，目标节点按 4.4 的流程收快照并追日志；下线 Store 时 PD 先迁 Leader 再逐个移除 Peer。节点频繁上下线是 snapshot 与网络流量飙升的常见原因，也是“扩完容为什么集群变慢了”的第一个排查点。

---

## 七、横向对比与面试映射

### 7.1 TiKV 与 InnoDB 放在一起看

| 维度 | InnoDB（MySQL） | TiKV（TiDB） |
|---|---|---|
| 存储结构 | B+ 树页（16KB） | LSM 树（RocksDB），SST 分层 |
| 持久化保证 | redo log（WAL）+ 页刷盘 | Raft 日志（多数派）+ RocksDB WAL / flush |
| 复制模型 | 单机为主；复制靠 binlog 等外部层 | 每个 Region 一组 Raft，3 副本 |
| 锁与并发 | 行锁 / 元数据锁 / MVCC | 内存 latch（同 key 并存控制）+ MVCC lock CF（分布式事务锁） |
| 版本可见性 | undo 版本链 + ReadView | write/default CF 的多版本 + start_ts / commit_ts |
| 空间回收 | purge + 页复用 | MVCC GC + RocksDB compaction |
| 扩展方式 | 分库分表 / 共享存储 | 加节点，Region 自动调度 |

一句话：**InnoDB 的“一页”对应 TiKV 的“一个 Region 的一段 key”，InnoDB 的 redo 对应 Raft 日志，InnoDB 的 undo 版本链对应 TiKV 的 MVCC 多版本；但 TiKV 把“复制”内建到了存储层。**

### 7.2 TiKV 与 etcd

etcd 全部数据走一个大 Raft 组（虽然有 learner / witness 等扩展），写入串行提交，适合元数据这种小数据量强一致场景；TiKV 把 key 空间切成很多 Region，每个 Region 独立 Raft，适合海量数据与高写入吞吐。代价是 TiKV 必须自己解决 Region 分裂、合并、路由与调度，而 etcd 不需要。也正因如此，PD 的元数据选择基于 etcd，而不是“用 TiKV 自己存自己”。

### 7.3 面试怎么答：“TiKV 的写入路径 / 什么时候算成功”

**及格**：写请求发给 Region Leader，Leader 写 Raft 日志并复制到多数派，然后 apply 到 RocksDB，返回成功。

**良好**：补上分层与关键对象：gRPC → storage scheduler（latch）→ MVCC 生成 modify（写哪些 CF）→ RaftKv 包装 RaftCmdRequest → peer FSM / Peer::propose → Raft 复制 → committed → apply FSM 写 WriteBatch 到 RocksDB → 回调。读要先做 ReadIndex/lease read 并等 applied；MVCC 读先 lock CF 再 write CF，short value 直接返回，否则 default CF。

**优秀**：再点出 committed 与 applied 的区别、3 副本多数派是 2、Follower 可能尚未 apply、Leader 挂了由 Raft 选主、日志不足要发 snapshot、Region 分裂只是元数据拆分不是搬数据、short value 的 255 字节阈值与它对读写路径的影响；遇到读请求会区分 lease read 与 ReadIndex。

### 7.4 面试追问：“为什么不用一个 Raft 组”

因为单组 Leader 是吞吐瓶颈，且所有 Region 的故障与日志耦合在一起；Multi-Raft 把 Leader 分散到不同节点、不同 Region 独立复制与选举，用 PD 做全局均衡。代价是元数据与调度复杂。

### 7.5 面试追问：“committed 了为什么还读不到”

读请求要能服务，必须确认读的节点是合法 Leader（或走 ReadIndex）并等本地 applied index 追上 read index；committed 只表示日志已经定序、达到多数派，状态机还没执行之前，本地 KV 里看不到这个写入。如果读的是 Follower，还要先向 Leader 取 ReadIndex，再等自己的 apply 进度。

---

## 八、写在最后

这一篇的核心是两条线：**写是“Raft 复制 + apply”两段式，读是“读一致性 + MVCC 版本查找”两段式**。Multi-Raft 负责并行与可用性，FSM 负责把每个 Region 的事件顺序化，RocksDB 的 LSM 负责把 apply 落成持久的 SST，MVCC 的三种 CF（加 short value）负责让不同时间戳的读看到一致的版本。

关键数字速查：

| 数字 / 名称 | 含义 |
|---|---|
| 3 | PD 默认 Region 副本数（DefaultMaxReplicas） |
| 256MB / 2,560,000 | TiKV 8.5 默认 Region 分裂阈值（大小 / 键数，键数由 256MB×10000 推算） |
| 255 | SHORT_VALUE_MAX_LEN：≤255B 的值内联进 lock / write CF |
| default / lock / write / raft | TiKV 引擎里的四类 CF（Raft 日志也可走独立 Raft Engine） |
| z | TiKV 数据 key 的数据前缀（与 0x01 开头的 local key 区分） |
| 2/3 | 3 副本的多数派（Leader + 至少 1 个 Follower 落盘） |
| 1s / 2 / 10 ticks | raft-base-tick-interval / heartbeat / election timeouts 默认值 |
| committed / applied | 日志已达多数派 / 状态机已执行；读要等 applied ≥ read index |

下一篇：**T3 · 分布式事务 Percolator 与 TSO**——把本系列的“写路径”接到事务的两阶段提交上：prewrite 的锁放在哪、primary 为什么是锚点、TSO 怎么给每个事务发 start_ts 与 commit_ts、冲突与崩溃恢复怎么收场。

---

*来源与核验：源码引用自 TiKV v8.5.8（commit a1fdd6a）、TiDB v8.5.8（commit 8b857ef）、PD v8.5.8（commit 4ecadf2）。关键文件：components/raftstore/src/store/{peer.rs,config.rs}、components/raftstore/src/store/fsm/{apply.rs,peer.rs}、components/raftstore/src/store/worker/split_check.rs、components/raftstore/src/store/snap.rs、src/storage/txn/scheduler.rs、src/storage/txn/actions/{prewrite.rs,commit.rs}、src/storage/mvcc/reader/point_getter.rs、src/server/raftkv/mod.rs、src/server/service/kv.rs、components/txn_types/src/{types.rs,lock.rs,write.rs}、components/engine_traits/src/cf_defs.rs、components/keys/src/lib.rs。默认值取自源码的 Config::default 与相关常量；分布式事务的细节见 T3/T5。*
