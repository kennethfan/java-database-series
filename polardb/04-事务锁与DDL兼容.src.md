# PolarDB 源码深挖 ④/8 · 事务、锁与 DDL 兼容：共享存储下，InnoDB 的“老规矩”还成立吗？

**共享存储把数据文件与 Redo 放到远端，但没有把 InnoDB 的事务与锁换成另一套：事务仍然用 2PL + MVCC，读写冲突用锁、版本用 Undo/ReadView；提交仍然要 Redo 落盘（WAL），只是落盘位置从本地盘变成了共享存储；只读节点不跑提交，只回放 Redo 更新内存。真正变化的是“竞争点”：全局 lock_sys 在高并发写下的锁竞争、活跃事务列表在大量读事务下的拷贝锁竞争、热点行更新的串行排队、B+Tree SMO 的锁粒度，以及 DDL 的元数据锁与只读节点 schema 一致性。PolarDB 用 Partitioned Lock System、PolarTrans（CTS）、热点行优化、Blink Tree 等改造来拆这些瓶颈；DDL 仍遵循 MySQL 8.0 的 MDL/Online DDL 语义。本篇讲清楚哪些是 InnoDB 的“老规矩”，哪些是 PolarDB 在共享存储上的改造。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 PolarDB for MySQL 子系列第四篇（共 8 篇）。P1 架构/共享存储、P2 PolarFS/IO、P3 只读节点与一致性读；本篇讲 **事务、锁与 DDL 兼容**：commit/redo/binlog、2PL+MVCC、Partitioned Lock System、PolarTrans、热点行优化、Blink Tree、DDL/MDL 与只读节点 schema。下一篇 P5 讲高可用与备份恢复。
>
> **对象与源码口径**：对象为 **PolarDB for MySQL 企业版**；PolarDB MySQL 内核闭源。代码截图使用 **MySQL 8.0.40 公共基线**（mysql/mysql-server tag mysql-8.0.40）：trx_commit、lock_rec_lock_slow、lock_rec_other_has_conflicting、MDL_context::acquire_lock、ha_innobase::inplace_alter_table、MYSQL_BIN_LOG::write_transaction，用来说明 InnoDB/MySQL 的事务、锁、DDL、binlog 语义；PolarDB 的 Partitioned Lock System、PolarTrans、热点行优化、Blink Tree 等来自官方技术内幕（2026-12-28 读取），不把 MySQL 基线代码当作 PolarDB 实现。

---

## 一、先说人话：共享存储改变了“数据在哪”，没改变“事务怎么算”

在 MySQL/InnoDB 里：

- **读**：MVCC 快照/当前读；用 Undo 找历史版本、用 ReadView 判断可见性；
- **写**：2PL（表锁、记录锁、临键锁/谓词锁等）+ 行锁；提交时 Redo 落盘（WAL），Undo/事务状态更新；
- **复制**：binlog 给从库做逻辑复制；
- **DDL**：MDL（元数据锁）+ Online DDL（INSTANT/INPLACE/COPY）。

在 PolarDB 里：

- **数据文件与 Redo 在共享存储**；主节点提交仍要 Redo 落盘；只读节点不提交，只回放 Redo 更新 Buffer Pool/事务状态（P1/P3）；
- **只读节点的复制不再依赖 binlog**：物理复制（P3）；binlog 仍可用于下游逻辑订阅/备份等（按版本/配置）；
- **锁/事务系统的热点被改造**：Partitioned Lock System（锁分片）、PolarTrans（快照隔离 + 提交时间戳 CTS）、热点行优化、Blink Tree（并发 SMO）；
- **DDL 仍需 MDL/Online DDL 语义**：主节点执行，元数据/表结构变更需要让只读节点/共享存储协同；并发控制与 MySQL 8.0 兼容。

![事务提交与共享存储](04-事务锁与DDL兼容-figs/fig1-commit.png)

一句话：**InnoDB 的隔离/锁/提交/DDL 语义不能丢；PolarDB 做的是在高并发下把锁、事务状态、热点页、DDL 的竞争打散，并让只读节点通过物理复制跟随。**

---

## 二、背景与误区

### 2.1 为什么共享存储下事务系统要改造

数据共享后，多个计算节点/大量连接同时访问同一套表和索引，事务系统面对的是更集中的竞争：

- **写写冲突**：行锁/表锁/谓词锁都要经过 lock_sys；高并发写入时，全局锁/哈希表/互斥锁会成为瓶颈；
- **读事务快照**：每个读事务需要生成 ReadView；频繁拷贝活跃事务列表会阻塞写事务加入列表；
- **热点行**：秒杀/库存扣减对同一行更新，行锁把请求串行化；加机器/分库分表对单行热点帮助有限；
- **热点索引页**：B+Tree 的 SMO（分裂/合并）需要加锁；传统实现限制同一 B+Tree 同时只能有一个 SMO，且阻塞该分支读；
- **DDL**：元数据锁、表结构变更、只读节点 schema 同步；DDL 期间的并发 DML 不能乱。

### 2.2 六个常见误区

1. **“PolarDB 用了共享存储，就不需要事务锁了”**：不。共享存储只解决数据共享/复制，**写写冲突仍需 2PL**；MVCC 只避免读写冲突，不替代写写锁。
2. **“只读节点不写，所以没有事务/锁”**：只读节点不执行提交，但查询仍有事务快照/ReadView、Buffer Pool、元数据/锁相关状态；它通过回放 redo 维护事务可见性（P3）。
3. **“热点行优化能随便开/对任何 SQL 都生效”**：官方技术内幕描述它自动识别带 autocommit / commit_on_success 标记的更新，按主键/唯一键 Hash 分组、流水线处理；不是所有事务都能套用，且要理解语义/边界。
4. **“Blink Tree 就是换了个索引结构，和事务无关”**：它解决的是 B+Tree SMO 期间锁粒度/读阻塞的问题，影响并发写/读性能；索引访问仍在事务/锁协议下。
5. **“PolarTrans 用 CTS 就替代了 MVCC/2PL”**：不是。PolarTrans 仍在 MVCC/2PL 框架下，用最大提交时间戳/CTS 替代活跃事务列表拷贝、做无锁优化；底层还是事务系统。
6. **“DDL 在共享存储下可以完全不停写/随便做”**：不是。DDL 仍受 MDL/Online DDL 规则约束，某些操作会阻塞或重建；主节点执行后还要让只读节点看到一致的 schema。

### 2.3 源码口径

PolarDB 的锁系统分片、PolarTrans、热点行/Blink Tree 属于闭源内核改造；代码截图用 MySQL 8.0.40 公共基线展示 InnoDB 的事务提交、行锁冲突判断、MDL、inplace alter、binlog 写入等“基线语义”。PolarDB 官方文档/技术内幕给出其优化机制与效果（如“单热点行 8 核提升近 64 倍”“Blink Tree 交易场景提升 20%”均为官方口径，按场景/版本理解）。

---

## 三、核心结构

### 3.1 事务提交与 Redo/Binlog

- **Redo**：InnoDB 修改页时生成 Redo；事务提交前必须把 Redo 持久化（WAL）；PolarDB 中 Redo 落共享存储（P1/P2），只读节点从共享存储读取并回放（P3）；
- **Undo/MVCC**：事务回滚/历史版本；读事务通过 ReadView 判断版本可见性；
- **binlog**：MySQL 用于逻辑复制的日志；PolarDB 也保留 binlog 能力给下游/逻辑订阅/备份（按版本/配置），但**只读节点的数据同步不依赖 binlog**，而是物理复制；
- **提交顺序**：修改页/写 Undo → 生成 Redo → Redo 刷盘 → 提交（释放锁/更新事务状态）；binlog 写入/刷盘与提交的协调按 MySQL 兼容语义（group commit 等）。

```cpp
// storage/innobase/trx/trx0trx.cc（MySQL 8.0.40 公共基线；PolarDB MySQL 内核闭源）
void trx_commit(trx_t *trx) /*!< in/out: transaction */
{
  mtr_t *mtr;
  mtr_t local_mtr;

  if (trx_is_rseg_updated(trx)) {
    mtr = &local_mtr;
    mtr_start_sync(mtr);
  } else {
    mtr = nullptr;
  }
  trx_commit_low(trx, mtr);
}
```

```cpp
// sql/binlog.cc（MySQL 8.0.40 公共基线）
bool MYSQL_BIN_LOG::write_transaction(THD *thd, binlog_cache_data *cache_data,
                                      Binlog_event_writer *writer,
                                      bool parallelization_barrier) {
  ...
  int64 sequence_number, last_committed;
  m_dependency_tracker.get_dependency(thd, parallelization_barrier,
                                      sequence_number, last_committed);
  ...
  ulonglong immediate_commit_timestamp = my_micro_time();
  ...
  return true;
}
```

**PolarDB 差异**：Redo 写共享存储；只读节点回放 Redo，不需要再写一份 binlog；binlog 的开启/保留/下游消费按显式配置，不参与只读节点数据复制。

### 3.2 2PL + MVCC 与 Partitioned Lock System

官方技术内幕：PolarDB 采用 **2PL + MVCC**：

- 读：多版本 Snapshot，读写不互相阻塞；
- 写：两阶段锁保证冲突，包括表锁、记录锁、谓词锁等；
- 改造：把 lock_sys 拆成多个 **LockSysShard**，每个 Shard 有自己的局部 mutex，把全局锁/哈希表竞争打散到多个分片，提升高并发写入性能。

注意：分片是为了竞争扩展，不是改变锁语义；行锁冲突/死锁检测仍然按 InnoDB 语义处理，只是锁记录/等待队列按分片管理。

```cpp
// storage/innobase/lock/lock0lock.cc（MySQL 8.0.40 公共基线）
static dberr_t lock_rec_lock_slow(bool impl, select_mode sel_mode, ulint mode,
                                  const buf_block_t *block, ulint heap_no,
                                  dict_index_t *index, que_thr_t *thr) {
  ...
  const auto conflicting =
      lock_rec_other_has_conflicting(mode, block, heap_no, trx);
  if (conflicting.wait_for != nullptr) {
    switch (sel_mode) {
      case SELECT_SKIP_LOCKED:
        return (DB_SKIP_LOCKED);
      case SELECT_NOWAIT:
        return (DB_LOCK_NOWAIT);
      case SELECT_ORDINARY:
        ...
    }
  }
  ...
}
```

```cpp
// storage/innobase/lock/lock0lock.cc（MySQL 8.0.40 公共基线）
static locksys::Conflicting lock_rec_other_has_conflicting(
    ulint mode, const buf_block_t *block, ulint heap_no, const trx_t *trx) {
  ...
  RecID rec_id{block, heap_no};
  const bool is_supremum = rec_id.is_supremum();
  ...
  const lock_t *wait_for =
      lock_sys->rec_hash.find_on_record(rec_id, [&](const lock_t *lock) {
        const auto conflict = locksys::rec_lock_check_conflict(
            trx, mode, lock, is_supremum, trx_locks_cache);
        if (conflict == locksys::Conflict::CAN_BYPASS) {
          bypassed = true;
        }
        return conflict == locksys::Conflict::HAS_TO_WAIT;
      });
  return {wait_for, bypassed};
}
```

![2PL 与分片锁系统](04-事务锁与DDL兼容-figs/fig2-lock-system.png)

### 3.3 PolarTrans：用 CTS 替代活跃事务列表拷贝

官方技术内幕：

- 传统 MVCC 读事务开始要生成 ReadView：记录当前最大事务 ID + 活跃事务列表的备份；拷贝列表需要加锁，会阻塞新写事务把 ID 加入活跃列表；写写之间也有对该列表的访问冲突；
- **PolarTrans**：维护提交时间戳（CTS），用“当前集群的最大提交时间戳”替代活跃事务列表的拷贝；事务状态更新无需维护活跃事务列表；对大部分事务逻辑做无锁优化；
- 效果：读写混合/纯写场景的并发能力提升；配合 P3 的“全局一致性（高性能模式）”（CTS + RDMA）形成更强的读一致性能力。

### 3.4 热点行优化

官方技术内幕（秒杀/抢购场景）：

- 热点行更新会被行锁串行化；加机器/分库分表对“同一行”的争抢无效；
- PolarDB 内核自动识别带 autocommit 或 commit_on_success 标记的更新操作；
- 在一段时间间隔内，按主键/唯一键 Hash 到同一个桶，按到达顺序分组、批量处理/提交；
- **两个执行单元构成流水线**：第一组收集完准备提交时，第二组开始收集；第二组准备提交时，第一组已提交并开始下一批；两组交替，实现并行；
- **Leader/Follower**：同组内只有一个 Leader 去遍历索引/定位行；Leader 持有行锁（并可能提前提交/释放）；Follower 免去等待（Leader 已持有锁）并可直接从 **Row Cache** 读取更新后的行，无需重复遍历 B+Tree；
- 官方称：单个热点行、8 核 CPU 场景下，库存热点性能在高并发下提升近 **64 倍**（特定场景/测试口径）。

**边界**：这不是“万能加速”，它依赖 autocommit/commit_on_success 语义和同键分组；长事务、非热点、跨行事务不适用/收益有限；具体开关/版本限制以官方文档为准。
行锁冲突检查（基线）是热点行串行化的根源；PolarDB 的热点行优化在引擎层对同键更新分组/流水线处理（闭源，机制来自官方技术内幕）。


![热点行流水线](04-事务锁与DDL兼容-figs/fig3-hot-row.png)

### 3.5 Blink Tree：并发 SMO 与读不阻塞

官方技术内幕：

- 传统 B+Tree 的 SMO（Split Merge Operation）限制：同一时刻整个 B+Tree 只能有一个 SMO；执行 SMO 的分支读操作会被阻塞直到 SMO 完成；
- PolarDB 优化：
  1. 支持同一时刻多个 SMO 并发，减少其它分支插入等待；
  2. 用 **Blink Tree** 替代 B+Tree：节点增加后继链接，SMO 使用 **Ladder Latch** 逐层加锁/放锁（修改完一层可放锁再去上一层），不是一次性锁住所有相关页；
  3. Page Split 中间状态也能通过后继链接找到正确子节点，读操作不被 SMO 阻塞；
- 官方称：交易场景读写性能提升约 **20%**（官方口径）。

![Blink Tree 并发 SMO](04-事务锁与DDL兼容-figs/fig4-blink-tree.png)

### 3.6 DDL 与 MDL

- **DDL 仍在主节点执行**：DDL 修改数据字典/表结构，涉及元数据锁（MDL）、Online DDL（INSTANT/INPLACE/COPY）等 MySQL 兼容语义；
- **MDL**：DDL 与 DML 通过元数据锁协调；DDL 需等待/互斥相关元数据锁；MDL 是 MySQL 8.0 的既有机制（基线代码 MDL_context::acquire_lock）；
- **INPLACE alter**：ha_innobase::inplace_alter_table 是 InnoDB 在线 DDL 的执行入口；PolarDB 8.0 延续 MySQL 8.0 的 DDL 语义（具体版本支持范围以官方文档为准）；
- **只读节点 schema**：DDL 后，只读节点必须使用新 schema 读取新数据页，不能让旧 schema 读新页；这要求元数据/schema 在只读节点同步（PolarDB 内核实现，闭源）。代理还会把 DDL 路由到主节点（P3 的路由规则）。

```cpp
// sql/mdl.cc（MySQL 8.0.40 公共基线）
bool MDL_context::acquire_lock(MDL_request *mdl_request,
                               Timeout_type lock_wait_timeout) {
  ...
  if (try_acquire_lock_impl(mdl_request, &ticket)) return true;
  ...
  lock = ticket->m_lock;
  lock->m_waiting.add_ticket(ticket);
  ...
}
```

```cpp
// storage/innobase/handler/handler0alter.cc（MySQL 8.0.40 公共基线）
bool ha_innobase::inplace_alter_table(TABLE *altered_table,
                                      Alter_inplace_info *ha_alter_info,
                                      const dd::Table *old_dd_tab,
                                      dd::Table *new_dd_tab) {
  DBUG_TRACE;
  ut_ad(old_dd_tab != nullptr);
  ut_ad(new_dd_tab != nullptr);
  /* Notify clone during in place operations */
  Clone_notify notifier(Clone_notify::Type::SPACE_ALTER_INPLACE,
                        dict_sys_t::s_invalid_space_id, false);
  ...
  return inplace_alter_table_impl<dd::Table>(altered_table, ha_alter_info);
}
```

---

## 四、关键流程

### 4.1 一次事务提交

1. 执行 DML：加行锁/写 Undo/改 Buffer Pool 页/生成 Redo；
2. 提交：Redo 持久化（共享存储）；binlog（如开启）按 MySQL 兼容提交顺序写入/刷盘；
3. 更新事务状态（提交/清理 ReadView、释放锁）；Undo 留给 MVCC/回滚；
4. 主节点返回；只读节点通过共享 Redo 回放，更新自己的 Buffer Pool/事务信息（P3）；
5. 下游逻辑复制若需要，读 binlog；只读节点不走 binlog。

### 4.2 高并发写：锁分片 + 热点行流水线

- 普通写：不同行/不同记录哈希到不同 LockSysShard，减少全局互斥；
- 热点行：同键更新被 Hash 分组；Leader 遍历一次索引并持锁，Follower 用 Row Cache + 不再重复等锁/遍历；两组流水线并发；
- 结果：把“每行一个事务串行执行”改成“同键批量/流水线”，降低锁等待和索引遍历成本；但事务语义（autocommit/commit_on_success）要符合预设条件。

### 4.3 并发索引维护：Blink Tree

- 插入导致 Page Split：Blink Tree 逐层 Ladder Latch，节点后继链接保证中间状态可读；
- 多个 SMO 可在同一 B+Tree 并发（非冲突分支）；
- 读请求不需要等整个 SMO 完成；写插入等也减少等待；
- 效果：热点页/SMO 密集场景下读写延迟降低，官方 20% 提升口径。

### 4.4 DDL 流程与只读节点

- 代理/主节点：DDL 只能由主节点执行（代理路由规则，P3）；获取 MDL、更新数据字典/表定义；
- Online DDL：基于 MySQL 8.0 的 INSTANT/INPLACE/COPY 语义；INPLACE 需要重建/变更索引/表时由 inplace_alter_table 执行；
- 元数据/schema 同步：只读节点需在读取前看到一致 schema；DDL 之后的读/写路由与 schema 版本协调由内核完成；
- 备份/只读：共享存储快照备份（P5）与 DDL 的并发需要按官方流程/备份机制协调（备份本身无锁，但 schema/数据一致性由快照机制保证）。

![DDL/MDL 与只读 schema](04-事务锁与DDL兼容-figs/fig5-ddl-mdl.png)

### 4.5 binlog 与 redo 的分工

- **Redo**：InnoDB 崩溃恢复 + PolarDB 只读节点物理复制（P3）；只在共享存储写一份；
- **Binlog**：逻辑复制/下游订阅/审计/迁移（按需开启）；与只读节点数据同步无关；
- **注意**：PolarDB 的只读节点与主节点物理复制，不依赖 MySQL 主从 IO/SQL 线程；但 PolarDB 仍保留 MySQL binlog 兼容能力（下游工具/迁移）；具体开启/保留策略按官方文档。

---

## 五、设计取舍

**1. 兼容 MySQL 语义 vs 内核优化。** 保留 InnoDB 2PL+MVCC、MDL、Online DDL、binlog 兼容，应用/工具无需改；优化（锁分片、PolarTrans、热点行、Blink Tree）在内核层做，对 SQL 透明但行为/性能依赖版本与场景。代价是闭源内核难以逐行对照，学习要区分“基线语义”和“PolarDB 优化”。

**2. 锁分片 vs 全局锁一致性。** 分片降低争用，但锁记录/等待/死锁检测需跨分片协调；实现复杂度上升。对普通业务透明，但极端锁冲突/死锁场景的观测与调优更依赖 PolarDB 的监控/文档。

**3. PolarTrans CTS vs 活跃事务列表。** CTS 避免读事务拷贝活跃列表的锁竞争，适合高并发读写；但事务可见性/一致性需要 CTS 与事务系统严格配合（P3 高性能模式也依赖 CTS+RDMA）；实现复杂，版本能力差异（如 5.6 不支持高性能模式）需注意。

**4. 热点行优化 vs 事务语义。** 流水线/分组提高热点吞吐，但只适用于 autocommit/commit_on_success 等特定更新模式；长事务/跨行事务/复杂业务逻辑不适用。不能把它当作“消除所有锁竞争”的银弹；对秒杀/库存类场景收益最大。

**5. Blink Tree vs B+Tree。** Blink Tree 用后继链接/ladder latch 降低 SMO 对读的阻塞，提升并发插入/读；代价是索引结构/锁协议更复杂、需要更多正确性验证；对读多写少/非 SMO 热点业务收益有限。

**6. Online DDL vs 只读一致性。** DDL 必须让只读节点 schema 一致，期间可能影响读/写/代理路由；Online DDL 减少锁表，但不是零成本（重构/索引构建会消耗 IO/CPU）；大表 DDL 仍要评估窗口、备份、只读节点同步。


**7. 观测与假设验证。** PolarDB 的锁分片、PolarTrans、热点行优化、Blink Tree 都是内核内部的优化，SQL 层通常看不到“开了哪个优化”；排查时不能凭名称下结论，要以现象为准：锁等待/死锁计数、写延迟与吞吐、热点行的更新并发度、索引分裂/合并频率、只读节点 schema 同步状态、DDL 的 MDL 等待与执行阶段。对这些优化做容量规划时，应使用对应版本官方文档的条件/限制，并在测试环境按自己的热点模式验证收益；不要把官方基准数字（64 倍/20%）当成生产承诺。

---

## 六、生产视角

**热点/锁问题的排查**：

- 用 MySQL 兼容的 performance_schema/INFORMATION_SCHEMA/SHOW PROCESSLIST、PolarDB 的监控面板看锁等待、活跃事务、行锁冲突；PolarDB 特有热点行优化/Blink Tree 的收益体现在写吞吐/延迟，不是 SQL 变化；
- 秒杀/库存类：确认是否满足热点行优化条件（autocommit/commit_on_success、同键更新）；避免长事务/跨行事务破坏优化；
- 普通写冲突：看锁等待/死锁、事务大小、热点索引页；必要时拆事务、打散热点、优化索引；不要只加 CPU；
- 高并发读事务阻塞写：考虑是否受活跃事务列表/快照生成影响（PolarTrans 优化在引擎层，应用侧仍应避免长事务/大结果集占资源）。

**DDL 注意事项**：

- 大表 DDL 前评估：表大小、索引数量、Online DDL 算法（INSTANT/INPLACE/COPY）、只读节点是否受影响、是否与备份/CDC/高峰冲突；
- MDL 等待：DDL 需要 MDL，长事务/慢查询可能让 MDL 等待；先处理长事务/慢 SQL；
- DDL 期间监控：锁等待、复制/只读节点、IO/CPU；DDL 后确认只读节点 schema 与数据一致；
- 只读节点与代理：DDL 由代理路由到主节点；只读节点 schema 同步失败/延迟会影响读，需要看只读节点状态与错误；
- 备份/克隆/只读节点扩容与 DDL 不要挤在同一窗口。

**binlog/复制**：

- 只读节点不依赖 binlog；排查只读节点数据是否最新看 redo LSN（P3），不是看 binlog 位点；
- 下游订阅/迁移用 binlog 时，确认开启/保留/格式，避免与事务/DDL 窗口冲突；binlog 不等于 PolarDB 内部物理复制。

![事务/锁/DDL 排障](04-事务锁与DDL兼容-figs/fig6-ops.png)

**关键事实（官方口径）**：

| 项 | 事实 | 说明 |
|---|---|---|
| 并发控制 | 2PL + MVCC | 读用快照，写用锁 |
| 锁系统 | Partitioned Lock System | lock_sys 拆多个 LockSysShard，各有局部 mutex |
| 事务系统 | PolarTrans | 支持 Snapshot Isolation；用最大提交时间戳/CTS 替代活跃事务列表拷贝；无锁优化 |
| 热点行优化 | 分组 + 流水线 | 自动识别 autocommit/commit_on_success；主键/唯一键 Hash；Leader/Follower、Row Cache；官方称 64 倍 |
| Blink Tree | 并发 SMO + Ladder Latch | 后继链接；读不被 SMO 阻塞；官方称 20% 提升 |
| DDL | MySQL 8.0 兼容 | MDL、INSTANT/INPLACE/COPY、inplace alter；只读节点需 schema 同步 |
| Redo vs binlog | 物理复制 vs 逻辑用途 | 只读节点走 redo；binlog 面向下游/订阅/迁移 |

---

## 七、横向对比与面试映射

### 7.1 PolarDB vs MySQL vs TiDB（事务/锁/DDL）

| 维度 | MySQL 8.0 | PolarDB for MySQL | TiDB |
|---|---|---|---|
| 事务模型 | InnoDB 2PL + MVCC | 同 MySQL，额外锁分片/PolarTrans/热点优化 | Percolator 2PC + MVCC；TSO |
| 隔离级别 | RR/RC 等 | 兼容 MySQL；技术内幕称支持 Snapshot Isolation | RR 语义为 SI（无 gap lock）；RC 悲观模式 |
| 锁 | 行锁/表锁/MDL | 分片 lock_sys + 热点行优化 + Blink Tree | 行锁/悲观锁；无 gap lock |
| 热点行 | 行锁串行 | 分组流水线/Leader-Follower/Row Cache | 打散热点（AUTO_RANDOM/分区） |
| DDL | Online DDL + MDL | MySQL 8.0 DDL/MDL 兼容；只读 schema 同步 | 异步 DDL 状态机 + schema lease（T7） |
| 复制 | binlog 主从 | redo 物理复制（RO）+ binlog 下游 | Raft 多副本 |

### 7.2 面试题

**问：PolarDB 的事务和 MySQL 一样吗？**
答：核心语义兼容：2PL+MVCC、ReadView/Undo、WAL、binlog 等；差异在共享存储下 Redo 写共享存储、RO 物理复制；内核有 Partitioned Lock System、PolarTrans、热点行优化、Blink Tree 等改造，具体版本行为以官方文档为准。

**问：PolarDB 的只读节点为什么不需要 binlog？**
答：只读节点共享数据文件，通过回放共享存储上的 Redo 更新 Buffer Pool/事务状态（物理复制）；binlog 是给下游逻辑订阅/迁移等用的，不参与 RO 的数据复制。

**问：Partitioned Lock System 解决什么问题？**
答：InnoDB 的 lock_sys 在高并发写时成为全局锁/哈希表争用点；PolarDB 把 lock_sys 拆成多个 LockSysShard，各有局部 mutex，把争用打散，提高写入吞吐；锁语义不变。

**问：PolarTrans 是什么？**
答：官方技术内幕：传统 MVCC 读事务要拷贝活跃事务列表生成 ReadView，拷贝锁阻塞写事务；PolarTrans 用集群最大提交时间戳（CTS）替代活跃事务列表拷贝，事务状态维护/可见性判断更轻量，并对大部分事务逻辑做无锁优化；配合 CTS+RDMA 提供 P3 的全局一致性（高性能模式）。

**问：热点行优化怎么工作？**
答：识别 autocommit/commit_on_success 的更新，按主键/唯一键 Hash 分组；两个执行单元流水线处理；组内 Leader 遍历索引并持锁，Follower 不用等锁、用 Row Cache 取更新后的行；官方单热点行 8 核场景称提升近 64 倍（场景相关）。

**问：Blink Tree 为什么能提升并发？**
答：B+Tree SMO 传统限制同一 B+Tree 只能一个 SMO 且阻塞分支读；Blink Tree 给节点加后继链接，加锁改 Ladder Latch 逐层进行，SMO 中间状态也能安全读；支持多个 SMO 并发，官方称交易场景提升 20%。

**问：DDL 在共享存储下要注意什么？**
答：DDL 仍在主节点执行，遵循 MySQL 8.0 的 MDL/Online DDL 语义（INSTANT/INPLACE/COPY）；只读节点必须同步 schema 才能正确读；代理把 DDL 路由到主节点；大表 DDL 要评估 MDL/重构成本/只读节点同步/备份窗口。

### 7.3 容易答错的点

- 以为共享存储不需要 2PL/锁；MVCC 不解决写写冲突。
- 以为只读节点完全无状态/无锁/无需事务可见性。
- 把 PolarTrans 说成“不用 MVCC/2PL”；它是在 MVCC 框架下用 CTS 优化活跃事务列表/无锁。
- 把热点行优化当成所有更新都受益；它限定 autocommit/commit_on_success 的同键更新。
- 把 Blink Tree 当普通 B+Tree 换皮；关键是后继链接 + Ladder Latch + 并发 SMO。
- 把 binlog 当 PolarDB 只读节点复制链路；只读节点走 redo 物理复制。

---

## 八、写在最后

P4 的核心：

1. **InnoDB 老规矩还在**：2PL+MVCC、Undo/ReadView、WAL/Redo、MDL/Online DDL、binlog（用于下游）；
2. **共享存储改变的是位置**：Redo 在共享存储，只读节点回放 redo，不靠 binlog；
3. **高并发热点被专门优化**：Partitioned Lock System 打散锁争用；PolarTrans 用 CTS 降活跃事务列表开销；热点行分组流水线（官方 64 倍口径）；Blink Tree 并发 SMO/Ladder Latch（官方 20% 口径）；
4. **DDL 仍要 MDL/在线算法**：主节点执行、只读节点 schema 同步、代理路由 DDL 到主节点。

关键数字速查：

| 数字/名称 | 含义 |
|---|---|
| 2PL + MVCC | 并发控制基础 |
| LockSysShard | 锁系统分片，局部 mutex |
| PolarTrans / CTS | 提交时间戳替代活跃事务列表拷贝；无锁优化 |
| 64× | 热点行优化官方测试口径（单热点行 8 核） |
| 20% | Blink Tree 交易场景提升官方口径 |
| MDL / INSTANT / INPLACE / COPY | DDL 兼容语义（MySQL 8.0） |
| Redo vs binlog | 物理复制 vs 逻辑订阅/迁移 |

下一篇：**P5 · 高可用与备份恢复**——多可用区部署、故障检测与切换（RTO<10s/RPO=0）、共享存储快照备份、PITR 与克隆，以及只读节点/主节点故障时的行为。

---

*来源与核验：PolarDB for MySQL 官方文档（2026-12-28 读取）：PolarDB技术内幕（2PL+MVCC、Partitioned Lock System、PolarTrans CTS、热点行优化、Blink Tree、物理复制）、什么是PolarDB MySQL企业版、一致性级别（全局一致性高性能模式 CTS+RDMA）、什么是读写分离/连接地址（DDL 路由主节点）；代码引用自 MySQL 8.0.40 公共基线（mysql/mysql-server tag mysql-8.0.40）：storage/innobase/trx/trx0trx.cc、storage/innobase/lock/lock0lock.cc、sql/mdl.cc、storage/innobase/handler/handler0alter.cc、sql/binlog.cc。PolarDB for MySQL 内核闭源，代码仅为 InnoDB/MySQL 基线语义参考；PolarDB 的锁分片、PolarTrans、热点行、Blink Tree、DDL 具体实现以官方文档为准。*
