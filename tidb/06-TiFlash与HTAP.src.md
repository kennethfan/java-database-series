# TiDB 源码深挖 ⑥/10 · TiFlash 与 MPP：列存副本如何做到不锁写、还能一致读？

**在 TiDB 里加一个列存副本，写入路径几乎不用改：写还是先写 TiKV 的行存与 Raft 多数派，TiFlash 只是一个 Raft Learner，收日志、追快照、把数据写进自己的列存，不投票、不参与提交。但分析查询又要读 TiFlash：副本是异步复制的，怎么保证不读到滞后或半套数据？答案分两半——读之前向 TiKV 侧确认 ReadIndex，等在本地 apply 追上，再按 MVCC 的 read_ts 过滤；执行时用 MPP 把扫描、聚合、Join 拆成碎片，分散到 TiFlash 节点上，用 Exchange 重分布数据，最后把根任务的结果汇总回 TiDB。这一篇讲 TiFlash 副本、DeltaMerge、MPP 与一致性读。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 TiDB 子系列第六篇（扩展篇开始）。前五篇分别讲了整体架构、TiKV 存储与 Multi-Raft、事务、优化器、PD；这一篇讲 **TiFlash 与 HTAP**：列存副本如何复制、DeltaMerge 如何组织数据、MPP 如何执行、读一致性如何保证。
>
> **源码版本**：TiDB v8.5.8（commit 8b857ef）、TiFlash v8.5.8（commit 3abdec8）、TiKV v8.5.8（commit a1fdd6a）、PD v8.5.8（commit 4ecadf2）。关键文件：TiDB 的 pkg/executor/mpp_gather.go、pkg/store/copr/mpp.go、pkg/executor/internal/mpp/、pkg/domain/infosync/tiflash_manager.go、pkg/ddl/ddl_tiflash_api.go、pkg/util/tiflash/tiflash_replica_read.go、pkg/config/config.go；TiFlash 的 dbms/src/Storages/DeltaMerge/、dbms/src/Storages/KVStore/Read/LearnerReadWorker.cpp、dbms/src/Flash/Mpp/MPPTask.cpp、dbms/src/Core/TiFlashDisaggregatedMode.h。

---

## 一、先说人话：TiFlash 是什么、不是什么

 TiFlash 是 TiKV 数据的**列存副本**，副本角色是 Raft **Learner**：

- **不是普通投票副本**。一个 Region 的 Raft 组里，TiKV 的 3 个副本投票、选主、推进 commit；TiFlash 的 Learner 只接收日志/快照，不投票，不参与 commit_index 的计算。
- **不阻塞写**。写事务的成功标准仍是 TiKV 的多数派日志落盘；TiFlash 收没收到、apply 到哪，不影响提交。
- **数据一样，只是组织方式不同**。TiFlash 保存同一份事务数据的列存版本，按主键（handle）切成 Segment，Segment 内用 DeltaMerge（Delta + Stable）存列式数据。

![TiFlash 与行列副本架构](06-TiFlash与HTAP-figs/fig1-tiflash-arch.png)

TiDB 里加副本的动作是 DDL：

命令：ALTER TABLE users SET TIFLASH REPLICA 1;

这条 DDL 更新表元数据里的 TiFlashReplica，并通过 Placement Rules 让 PD 在 engine=tiflash 的 TiFlash Store 上调度 Learner 副本。副本是否可用、进度如何，看 INFORMATION_SCHEMA.TIFLASH_REPLICA 的 REPLICA_COUNT、LOCATION_LABELS、AVAILABLE、PROGRESS。

**一句话**：TiFlash 不是“另一个 TiKV”，它是“TiKV 数据的列存学习者 + 自己的计算/存储引擎”；分析读走它，写永远以 TiKV 为准。

---

## 二、背景与误区

### 2.1 HTAP：为什么要一份数据两种形态

传统架构里，OLTP 库（MySQL）负责事务，OLAP 查询要经过 ETL 同步到数仓（ClickHouse / Doris 等）。问题：

- **数据延迟**：ETL 有时间差，分析看到的是“昨天的数据”；
- **链路复杂**：同步工具、调度、故障恢复、口径一致性都要维护；
- **资源打架**：分析大查询会拖慢业务库。

TiDB 的做法是行存 + 列存在同一套事务体系内：TiKV 保证事务和行存读写，TiFlash 通过 Raft Learner 复制，保证与 TiKV 相同的事务语义与数据版本（MVCC），查询由优化器决定走 TiKV 还是 TiFlash。TiDB 不要求“列存副本同步成功才提交事务”，所以它不会因为分析副本而拖慢 OLTP。

### 2.2 为什么用 Learner，而不是普通副本

普通 Raft 副本是投票成员：

- 3 副本变 4 副本，多数派要从 2 变 3（甚至更复杂的 quorum 计算），每次写要更多节点确认；
- TiFlash 的定位是分析副本，若它成为投票成员，节点资源慢/故障会直接拖慢事务提交；
- TiFlash 的存储格式与 apply 逻辑与 TiKV 不同（列存），让它参与投票会引入“不同实现必须严格一致”的复杂性。

Learner 的好处：

- 不投票，不影响 commit 与选举；
- 照样接收日志/快照，数据完整；
- 可以随时加、随时去掉（只要 PD 调度规则改），对写路径透明。

代价：TiFlash 天生可能落后于 TiKV；读 TiFlash 需要处理“读到多少才算一致”的问题——这就是 4.5 节的一致性读机制。

### 2.3 异步复制的读一致性挑战

考虑一个常见场景：事务 T 在 TiKV 以 commit_ts=120 提交；分析查询随后以 read_ts=125 读同一张表，但 TiFlash 还没 apply 到 120，它本地最新只有 commit_ts=100 的版本。若直接读 TiFlash，查询会得到旧数据。

TiFlash 的解法不是“读的时候等一个固定时间”，而是**先确定读一致性的位置**：

1. 向 TiKV 侧拿到该 Region 的 read_index（ReadIndex 协议的读位置）；
2. 等 TiFlash 本地该 Region 的 appliedIndex 追到 read_index；
3. 再按 read_ts 做 MVCC 过滤。

这样既能读新鲜的已提交数据，又不会读到未 apply 的日志。若等待超时/副本落后，读会报错或重试，而不是悄悄返回脏数据。

### 2.4 MPP：为什么还要数据交换

单机执行一条聚合/Join 会受单节点 CPU、内存、IO 限制。TiFlash 的 MPP（Massively Parallel Processing）把计划拆成多个 **MPP task / fragment**：

- 每个 TiFlash 节点处理一部分 Region 的扫描与局部计算；
- 遇到 Join / 聚合需要按 key 汇聚时，通过 **Exchange** 在节点间重分布数据：broadcast（小表广播）、hash partition（按 join key 哈希分区）；
- 最后的 root task 把结果汇总回 TiDB。

所以 MPP 的代价从“单机算力”变成“并行算力 + 网络交换成本”。TiDB 的优化器会根据代价决定走 TiKV 还是 TiFlash、走 MPP 还是 root；不是“装了 TiFlash 就所有查询都走它”。

### 2.5 五个常见误区

1. **“TiFlash 是多了第 4 个投票副本”**：不是。TiFlash 是 Learner，不投票；Region 多数派仍由 TiKV 副本构成。
2. **“写事务要等 TiFlash 同步完”**：不用。写成功与否看 TiKV 多数派；TiFlash 慢只会让它自己读得慢或读不到新数据。
3. **“读 TiFlash 会读到脏数据/半套数据”**：默认不会。读前等 read_index 与本地 apply 对齐，再按 read_ts 做 MVCC 过滤；遇到锁会走 LockException 让 TiDB 解决。只有显式的 stale read 才会主动放宽。
4. **“有 TiFlash 副本，优化器就一定选 TiFlash”**：不一定。要看副本是否可用、表达式/算子是否支持、TiDB 的代价估算（TiFlash 扫描启动惩罚/网络交换成本），以及 tidb_isolation_read_engines、tidb_allow_mpp 等开关。
5. **“MPP 就是把数据拉到 TiDB 上算”**：不是。MPP 的扫描、过滤、聚合、Join 在 TiFlash 节点上执行，TiDB 做计划与调度、合并根任务结果；只有最终结果（或无法下推的部分）回到 TiDB。

---

## 三、核心数据结构

### 3.1 TiFlash 副本的元数据与 Placement

- **TableInfo.TiFlashReplica**：记录副本数 Count、LocationLabels、Available 等；DDL 设置副本数时更新它，TiFlash 副本管理器负责把规则下发到 PD。
- **Placement Rules**：TiDB 用 Placement Rules 表达“这张表在 engine=tiflash 的 Store 上要 Learner 副本”；PD 的调度器在满足 label 约束的 TiFlash Store 上加 Learner、移除 Learner。
- **TiFlash Store 的 label**：TiFlash 节点需要带 engine=tiflash 的 label（由部署配置写入 PD）；PD 调度器靠它区分“行存节点”与“列存节点”。
- **进度**：calculateTiFlashProgress（pkg/domain/infosync/tiflash_manager.go）用 PD 的 Region 数与 TiFlash 上“没有落后”的 peer 数计算进度，达到 1 说明该表在该副本数下已同步完成；DDL 侧轮询并更新 AVAILABLE 与 PROGRESS。

### 3.2 Proxy 与 DBMS

TiFlash 节点由两部分组成（标准部署形态）：

- **Proxy**：Rust 实现的 TiKV raftstore 扩展（contrib/tiflash-proxy / tidb-engine-ext），以 FFI 形式嵌入 TiFlash 进程（ProxyStateMachine.h 的 run_raftstore_proxy_ffi）。它扮演 Region 的 Learner，接收日志/快照，向 TiKV 发 ReadIndex，管理 Region 元数据。
- **DBMS**：C++ 计算/存储引擎（ClickHouse 系），负责 KVStore/RegionTable 的应用层数据、DeltaMerge 存储、MPP 执行；StorageDeltaMerge、StorageDisaggregated 是表的存储抽象。

两者合在一起，才是一个“能复制 Raft 日志、又能列存计算”的 TiFlash 节点。

### 3.3 DeltaMerge：列存里的 LSM

TiFlash 把表按主键（handle）范围切成 **Segment**，每个 Segment 由两部分组成：

- **Delta（可变）**：写入缓冲区。包含内存中的 ColumnFileInMemory（MemTableSet），以及落盘的 ColumnFileTiny / ColumnFileBig（少量/大量写入的列文件），加上 ColumnFileDeleteRange 等删除区间标记。
- **Stable（不可变）**：DTFile，按列式块/页组织的不可变大文件，带索引与过滤信息、统计信息。

Delta 像 LSM 的 memtable/小 SST，Stable 像列存的大文件；区别是 TiFlash 的读需要**合并 Delta 与 Stable**，还要按 read_ts 做 MVCC 过滤（del mark、版本可见性）。后台任务做：

- Delta 内部小文件合并（minor compaction）；
- Delta → Stable 的 merge（把增量合并进 Stable 并重建索引）；
- GC（清理旧版本/过期数据）。


### 3.4 MPP 的计划与任务结构

TiDB 的物理计划里，MPP 用 ExchangeSender / ExchangeReceiver 表示“数据在哪里汇总/分发”，TiFlash 侧对应 MPPTask、MPPTunnel、ExchangeReceiver、HashPartitionWriter、BroadcastOrPassThroughWriter、FineGrainedShuffleWriter 等。

- **MPP query**：QueryID + GatherID 标识；一个 query 拆成多个 task，每个 task 对应一个 fragment。
- **TaskMeta**：task ID、address、coordinator address、version、start_ts、resource group 等；TiDB 用 DispatchTaskRequest 发给 TiFlash 节点。
- **Tunnel**：ExchangeSender 与下游 ExchangeReceiver 之间的 gRPC 数据通道；MPPTask::registerTunnels 在任务初始化时为每个下游分配 tunnel。
- **Root task**：把最终结果通过 MPPGather 返回 TiDB；TiDB 侧的 MPPGather 负责调度、重试、收集 Chunk。

### 3.5 读一致性用的几个时间点

TiFlash 读涉及三个坐标：

- **read_ts**（TiDB 事务的 start_ts / 语句的读时间戳）：MVCC 可见性边界。
- **read_index**：ReadIndex 协议给出的“这个 Region 至少已经提交到哪个 Raft index”；TiFlash 要从 TiKV 侧（proxy）批量获取。
- **appliedIndex**：TiFlash 本地这个 Region 已经 apply 到哪个 index；必须 ≥ read_index 才能保证数据够新。

此外，Region 的 version/conf_ver（epoch）用于在读取过程中发现 Region 分裂/合并/迁移导致的元数据变化，触发重试。

---

## 四、关键流程

### 4.1 建副本：DDL、Placement 与进度

流程：

1. 用户执行 ALTER TABLE users SET TIFLASH REPLICA 1;（可以带 LOCATION LABELS）；TiDB DDL 修改表元数据的 TiFlashReplica。
2. TiDB 的 TiFlash 副本管理器创建/更新 Placement Rule，让 PD 在带 engine=tiflash label 的 Store 上放置 1 个 Learner。PD 的调度器为每个 Region 生成 AddLearner/AddPeer 类 Operator。
3. 每个 Region 的 TiKV Leader 把 Learner 加入复制组，发日志或快照；TiFlash proxy 接收并交给 DBMS apply。
4. DDL 侧轮询每个副本的同步进度并更新表元数据：calculateTiFlashProgress：

```go
// pkg/domain/infosync/tiflash_manager.go（TiDB v8.5.8，节选）
func calculateTiFlashProgress(keyspaceID tikv.KeyspaceID, tableID int64,
    replicaCount uint64, tiFlashStores map[int64]pd.StoreInfo) (float64, error) {
    var regionCount int
    if err := GetTiFlashRegionCountFromPD(context.Background(), tableID, &regionCount); err != nil {
        return 0, errors.Trace(err)
    }
    if regionCount == 0 {
        return 0, fmt.Errorf("region count getting from PD is 0")
    }
    tiflashPeerCount, err := getTiFlashPeerWithoutLagCount(tiFlashStores, keyspaceID, tableID)
    if err != nil {
        return 0, errors.Trace(err)
    }
    progress := float64(tiflashPeerCount) / float64(regionCount*int(replicaCount))
    if progress > 1 {
        progress = 1
    }
    return progress, nil
}
```

TIFLASH_REPLICA 表（pkg/infoschema/tables.go）：TABLE_SCHEMA、TABLE_NAME、TABLE_ID、REPLICA_COUNT、LOCATION_LABELS、AVAILABLE、PROGRESS。副本在后台异步建，业务上常先 SET TIFLASH REPLICA，等到 AVAILABLE=1（PROGRESS=1）再让分析查询走 TiFlash；也可以先等待/观察进度。

副本管理由 TiDB 的 TiFlashReplicaManager 负责：它把表级规则写进 PD 的 placement rule group（SetTiFlashGroupConfig 保证 group 存在），再轮询每个 TiFlash Store 的同步状态。DDL 只把目标状态写进元数据，真正把 Learner 放上去的是 PD 的调度器，真正把数据追平的是 TiKV/TiFlash 的复制与 apply——TiDB 不搬运数据，只观察进度。

### 4.2 Learner 复制：日志、快照与 apply

- TiKV Leader 提交一条日志后，把 AppendEntries 发给所有副本，包括 TiFlash Learner；
- TiFlash 的 Learner 由 proxy 里的 raftstore 逻辑处理：收到日志后落盘、回复 ack；如果 Learner 落后到日志被 GC，就发送 Snapshot；
- Proxy 把已经 commit/apply 的数据通过 FFI/RPC 交给 DBMS 的 KVStore，按 Region 写入数据库；
- DBMS 从 Raft 日志（行存的 KV 写）里解码出 TiDB 的行数据，写入 DeltaMerge 的 Delta（后续合并到 Stable）。

**关键点**：Learner 的 ack 不参与 commit 计算，所以 TiFlash 的延迟/故障不会阻塞 TiKV 写；但它会占用 TiKV 的网络/CPU/磁盘（Leader 要发日志/快照、维护 Learner 进度），所以不是“零成本副本”。

![Learner 复制到 DeltaMerge](06-TiFlash与HTAP-figs/fig2-learner-sync.png)

### 4.3 DeltaMerge 的写入、合并与读取

DeltaMergeStore 对外的核心接口（dbms/src/Storages/DeltaMerge/DeltaMergeStore.h）就是“write 进 Delta、merge 到 Stable、read 合并”：

```cpp
// dbms/src/Storages/DeltaMerge/DeltaMergeStore.h（TiFlash v8.5.8，节选）
// 每个 Segment 的写入进入 Delta
DM::WriteResult write(
    const Context & db_context,
    const DB::Settings & db_settings,
    Block & block,
    const RegionAppliedStatus & applied_status = {});

// 读取：is_fast_scan=false 时做 MVCC 过滤与有序归并
BlockInputStreams read(
    const Context & db_context,
    const DB::Settings & db_settings,
    const ColumnDefines & columns_to_read,
    const RowKeyRanges & sorted_ranges,
    size_t num_streams,
    UInt64 start_ts,
    ...);
```

写入路径：

1. apply 的行数据走 DeltaMergeStore::write，进入对应 Segment 的 Delta（MemTableSet 或落盘 ColumnFile）；
2. Delta 的小文件在后台做 minor compaction，减少文件数；
3. Delta 达到一定规模后触发 merge：排序合并进 Stable 的 DTFile，重建索引/统计；
4. 读时合并 Delta 与 Stable（按主键有序），再按 start_ts/read_ts 做 MVCC 过滤（删除标记、旧版本过滤），最后把需要的列交给计算算子。

DeltaMerge 的 LSM 式思想：用后台 merge 把频繁的小写入摊平成大文件，保证列存顺序读的性能；代价是合并会消耗 CPU/磁盘 IO，Delta 累积过多也会影响读放大与查询延迟。

从读的角度看，Delta 文件越多，需要合并的有序流就越多；DTFile 的包级统计/过滤（DMFilePackFilter、ColumnStat）可以先淘汰无关数据块，减少真正读的列与行。TiFlash 的读是列式批处理，谓词/聚合/Join 在列存块上向量化执行，只把需要的列交给上层算子。

![DeltaMerge：Delta + Stable](06-TiFlash与HTAP-figs/fig3-deltamerge.png)

DeltaMerge 的结构如图 3 所示。

### 4.4 MPP：TiDB 调度、TiFlash 执行

MPP 执行分两侧。

**TiDB 侧（协调者）**：优化器在 T4 的代价模型里选择 mpp[tiflash]（对 TiFlash 扫描还有 TiFlashStartupRowPenalty，避免小表查询选 TiFlash）；执行时 MPPGather.Open 生成 root MPP tasks 并创建重试执行器：

```go
// pkg/executor/mpp_gather.go（TiDB v8.5.8，节选）
func (e *MPPGather) Open(ctx context.Context) (err error) {
    if e.dummy {
        sender, ok := e.originalPlan.(*plannercore.PhysicalExchangeSender)
        if !ok {
            return errors.Errorf(
                "unexpected plan type, expect: PhysicalExchangeSender, got: %s",
                e.originalPlan.TP())
        }
        _, e.kvRanges, _, err = plannercore.GenerateRootMPPTasks(
            e.Ctx(), e.startTS, 0, e.mppQueryID, sender, e.is)
        return err
    }
    planIDs := collectPlanIDs(e.originalPlan, nil)
    if e.mppExec, err = mpp.NewExecutorWithRetry(
        ctx, e.Ctx(), e.memTracker, planIDs, e.originalPlan,
        e.startTS, e.mppQueryID, e.is); err != nil {
        return err
    }
    e.kvRanges = e.mppExec.KVRanges
    e.respIter = distsql.GenSelectResultFromMPPResponse(
        e.Ctx().GetDistSQLCtx(), e.RetFieldTypes(), planIDs, e.ID(), e.mppExec)
    return nil
}
```

**TiDB → TiFlash 的任务派发**：DispatchMPPTask 把编码后的计划片段、Region 信息、TaskMeta（query id、task id、start_ts、地址）封装成 DispatchTaskRequest，按目标地址发送：

```go
// pkg/store/copr/mpp.go（TiDB v8.5.8，节选）
func (c *MPPClient) DispatchMPPTask(
    param kv.DispatchMPPTaskParam,
) (resp *mpp.DispatchTaskResponse, retry bool, err error) {
    req := param.Req
    ...
    taskMeta := &mpp.TaskMeta{StartTs: req.StartTs, QueryTs: req.MppQueryID.QueryTs, ...,
        TaskId: req.ID, ServerId: req.MppQueryID.ServerID, GatherId: req.GatherID, ...}

    mppReq := &mpp.DispatchTaskRequest{
        Meta:        taskMeta,
        EncodedPlan: req.Data,
        Timeout:     60,
        SchemaVer:   req.SchemaVar,
        Regions:     regionInfos,
    }
    ...
    wrappedReq := tikvrpc.NewRequest(tikvrpc.CmdMPPTask, mppReq, kvrpcpb.Context{})
    wrappedReq.StoreTp = getEndPointType(kv.TiFlash)
    ...
}
```

**TiFlash 侧（执行者）**：MPPTask 收到任务后注册 tunnel（Exchange 的下游通道）、初始化 ExchangeReceiver、执行计划片段。MPPTask::registerTunnels 是其中的关键：

```cpp
// dbms/src/Flash/Mpp/MPPTask.cpp（TiFlash v8.5.8，节选）
void MPPTask::registerTunnels(const mpp::DispatchTaskRequest & task_request)
{
    auto tunnel_set_local = std::make_shared<MPPTunnelSet>(log->identifier());
    std::chrono::seconds timeout(task_request.timeout());
    const auto & exchange_sender = dag_context->dag_request.rootExecutor().exchange_sender();
    ...
    for (int i = 0; i < exchange_sender.encoded_task_meta_size(); ++i)
    {
        mpp::TaskMeta task_meta;
        task_meta.ParseFromString(exchange_sender.encoded_task_meta(i));
        bool is_local = ...;
        bool is_async = ...;
        MPPTunnelPtr tunnel = std::make_shared<MPPTunnel>(task_meta, task_request.meta(),
            timeout, queue_limit, is_local, is_async, log->identifier());
        ...
        MPPTaskId task_id(task_meta);
        tunnel_set_local->registerTunnel(task_id, tunnel);
        ...
    }
    ...
    dag_context->tunnel_set = tunnel_set;
}
```

**数据交换**：TiFlash 的 exchange sender 有三种典型方式：HashPartitionWriter（按 join/agg key 哈希分区）、BroadcastOrPassThroughWriter（Broadcast 小表 / PassThrough 单分片）、FineGrainedShuffleWriter（细粒度 shuffle）；通过 tunnel（gRPC）把数据送到下游 ExchangeReceiver。**TiDB 只做协调与最终收集，扫描、过滤、哈希连接、局部聚合都在 TiFlash 上执行。**

MPP 的并行度与数据分布有关：交换 key 选择不当（数据倾斜）会让某个 TiFlash 节点成为热点；Exchange 的队列/内存也有上限（注册 tunnel 时按配置约束队列内存），大 Join / 大聚合可能落盘或失败。因此 MPP 调优不只是“加节点”，还要看分区键、数据倾斜与内存。

![MPP 执行与 Exchange](06-TiFlash与HTAP-figs/fig4-mpp.png)

### 4.5 一致性读：ReadIndex + wait index + MVCC

这是 TiFlash“异步复制但不脏读”的核心。TiDB 的读请求带 start_ts；TiFlash 的 LearnerReadWorker 做以下步骤（dbms/src/Storages/KVStore/Read/LearnerReadWorker.cpp）：

1. **准备 Region 快照**：从 RegionTable 取每个待读 Region 的信息，记录 version/conf_ver。
2. **批量 ReadIndex**：对每个 Region 构造 ReadIndexRequest（带 start_ts），通过 proxy 的 batchReadIndex 向 TiKV 侧的 Leader 确认 read_index；这一步与 T2 中 TiKV 的 ReadIndex 一致，保证读到的是 Leader 确认过的位置，而不是 Learner 本地猜测。
3. **等 apply**：对每个 Region 调用 region->waitIndex(index_to_wait, timeout_ms, ...)，等待本地 appliedIndex ≥ read_index；如果等待超时，把 Region 放入 unavailable_regions，由上层重试/报错。
4. **读数据**：resolveLocksAndReadRegionData 创建 committed scanner，检查 Region 状态与 epoch，检查锁（未提交事务的锁会抛 LockException 交给 TiDB 解决），然后读 Delta + Stable 的 KV 数据并做 MVCC 过滤。
5. **读后校验**：validateQueryInfo 检查 Region 版本/epoch 在读取期间是否变化；若变化则重试。

```cpp
// dbms/src/Storages/KVStore/Read/LearnerReadWorker.cpp（TiFlash v8.5.8，节选）
const auto index_to_wait = batch_read_index_result.find(region_to_query.region_id)->second.read_index();
...
const auto [wait_res, time_cost] = region->waitIndex(
    index_to_wait,
    timeout_ms,
    [this]() { return tmt.checkRunning(); },
    log);
if (wait_res != WaitIndexStatus::Finished)
{
    auto current = region->appliedIndex();
    unavailable_regions.addRegionWaitIndexTimeout(region_to_query.region_id, index_to_wait, current);
    continue;
}
```

这样保证了：**TiFlash 读到的版本不会超过 TiKV 已经确认提交的 read_index；同时 MVCC 的 read_ts 保证看到的是事务快照一致的版本**。如果副本落后，读会等待甚至超时/报错（可以看 wait index 指标），而不是返回旧结果。显式的 stale read 可以放宽为不等待（read_index=0），但那是用户主动选择。

等待的成本在副本落后时最明显：一次查询可能要等所有相关 Region 的 apply 追上；实现中会把多个 Region 的 ReadIndex 批量发出、批量等待，并用超时与 unavailable_regions 控制。如果 TiFlash 长时间落后，读延迟会显著增加——这是业务上要给 TiFlash 留足资源、并把大事务/大导入与高峰分析错开的原因。

![读一致性：ReadIndex + wait + MVCC](06-TiFlash与HTAP-figs/fig5-read-consistency.png)

### 4.6 什么时候会选 TiFlash、什么时候不会

TiDB 选择 TiFlash 的决策链路：

1. **读写引擎开关**：tidb_isolation_read_engines 默认 tikv,tiflash,tidb（pkg/config/config.go 的 IsolationRead 默认值）；如果把它改成只含 tikv，优化器就不会选 TiFlash。
2. **MPP 开关**：tidb_allow_mpp=true（默认）；tidb_enforce_mpp=false（默认，强制走 MPP 是可选行为）。
3. **副本可用性**：表要有 TiFlash 副本，且副本 AVAILABLE（否则计划不会选 TiFlash，或查询报错/等待）。
4. **算子/函数支持**：TiFlash 支持 TableScan、Selection、Projection、Aggregate、Join、TopN、Limit 等及一批函数；不支持的表达式/算子不会被推下去，优化器可能不走 TiFlash 或回退 TiKV。具体支持清单随版本变化，以 EXPLAIN 与报错为准。
5. **代价**：TiFlash 的代价包含扫描、网络交换（MPP Exchange）、内存/落盘等，T4 的代价模型会对 TiFlash 扫描加启动惩罚（小表不划算），也会比较 TiKV 执行。
6. **副本读取策略**：tiflash_replica_read 默认 all_replicas；可设为 closest_adaptive（优先同 zone，不够时借其他 zone）、closest_replicas（只读同 zone，超过阈值报错；源码里 MaxRemoteReadCountPerNodeForClosestReplicas=3，每节点允许少量跨 zone 读）。

**注意**：如果计划已经选了 TiFlash，运行时副本落后/不可用/任务失败通常表现为等待、重试或报错，不要假设会自动“降级成 TiKV 结果”；需要切换引擎时，可以调整 SQL/引擎开关/副本状态，并重新看 EXPLAIN。

### 4.7 资源与存算分离

TiFlash 节点独立部署，拥有自己的 CPU、内存、磁盘。8.5 的 TiFlash 代码还包含**存算分离**形态：

- dbms/src/Core/TiFlashDisaggregatedMode.h 定义 DisaggregatedMode：None / Compute / Storage，配置角色形如 tiflash_write（写/存储节点）与 tiflash_compute（读/计算节点）；
- StorageDisaggregated.cpp 通过 S3 读数据（readThroughS3），写节点写 S3；
- TiDB 侧有 disaggregated-tiflash / is-tiflashcompute-fixed-pool 等配置（pkg/config/config.go，默认关闭的标准形态仍是存算一体节点）。

这部分是 TiFlash 的架构演进方向；常规集群里，TiFlash 仍是“一个节点 = proxy + DBMS + 本地存储”的形态。

---

## 五、设计取舍

**1. Learner 异步复制：写性能 vs 读新鲜度。** Learner 不参与多数派，写路径几乎不受 TiFlash 影响；代价是 TiFlash 天生可能落后，读必须用 ReadIndex + wait index 承担等待与重试成本。如果业务要求“分析读绝不能等”，可以接受 stale read，或把分析读引到 TiKV/其他链路。

**2. 列存 + DeltaMerge vs 纯列存。** 纯列存适合批量导入后只读，不适合 TiDB 这种持续 OLTP 写入；DeltaMerge 用 Delta 吸收写入、后台 merge 到 Stable，像 LSM 一样把随机写摊平。代价是 merge 消耗资源、Delta 未合并时读放大（要合并多份 Delta 文件），合并策略（merge 触发阈值、GC 间隔）需要调优。

**3. MPP 并行 vs 单机执行。** MPP 把计算放到数据旁，避免把大量原始数据拉到 TiDB；代价是节点间 Exchange（网络 + 重分区/广播）与任务协调开销。小查询/小表可能单机或 TiKV 更快，所以优化器会用代价模型判断，而不是“有 TiFlash 就用”。

**4. 资源隔离 vs 共享集群。** TiFlash 节点独立，能隔离分析负载与 OLTP，但增加了节点数、运维成本与副本磁盘占用（每张表多一份列存）。共享资源则省成本但分析查询会影响事务（TiDB 通常不这么做）。

**5. 副本数 vs 空间/性能。** 每个 TiFlash 副本是一份完整列存；副本越多，读可并行/容灾更强，但磁盘和同步成本线性增加。tiflash_replica_read 的 all/closest 策略又在“跨 zone 读延迟”和“数据本地性”之间取舍。

**6. 存算一体 vs 存算分离。** 存算分离把存储放 S3、计算节点无状态可弹性扩展，适合云上与弹性分析；代价是 S3 访问延迟/流量、数据缓存命中、部署复杂度；8.5 代码已支持该形态，但标准部署仍以存算一体为主。

**7. 一致性读的等待成本。** 对每个 Region 等 apply 会增加尾延迟；TiFlash 用批量 ReadIndex、read_index 缓存、超时批量检查等优化。若副本同步持续落后，根因是 TiFlash 节点慢/磁盘满/merge 压力，而不是一致性协议本身。


**8. TiFlash 与 TiKV 的能力边界。** TiFlash 的表达式/函数/算子支持集小于 TiKV，不能假设所有 SQL 在 TiFlash 上都能跑；TiKV 擅长点查/短事务，TiFlash 擅长大范围扫描、聚合、Join。优化器会在两者之间分流，业务上给分析 SQL 明确隔离引擎、给事务 SQL 保持 TiKV，往往比“全部交给优化器”更稳定。

---

## 六、生产视角

**部署与检查**：

- TiFlash 节点需带 engine=tiflash label；副本数由 ALTER TABLE ... SET TIFLASH REPLICA n 设置；用 INFORMATION_SCHEMA.TIFLASH_REPLICA 查 AVAILABLE / PROGRESS。
- 进度慢/不可用：看 TiFlash 节点是否在线、PD 是否把 Learner 调度过去、快照是否太大、TiFlash 磁盘/网络是否打满、DDL 进度是否在推进（PollAvailableTableProgress 轮询计算）。
- 确认查询是否走 TiFlash：EXPLAIN 看 task 列是否为 mpp[tiflash]；必要时看 EXPLAIN ANALYZE 的执行时间是否落在 TiFlash 节点（tiflash 的 exec_time）。

**监控与常见问题**：

1. **TiFlash 副本不可用 / 进度长时间不到 1**：检查 TiFlash Store 在线、label 匹配、节点磁盘/S3、PD 调度；看 TiFlash 日志与快照/apply 指标。
2. **查询没用 TiFlash**：查副本是否 AVAILABLE、tidb_isolation_read_engines 是否包含 tiflash、tidb_allow_mpp 是否为 1、表达式/函数是否支持；EXPLAIN 看是否因代价选了 TiKV。
3. **读变慢 / wait index**：TiFlash 落后（apply 慢）或 merge/GC 压力大；看 tiflash_raft_wait_index_duration_seconds、Apply 延迟、磁盘 IO；必要时加 TiFlash 节点或降级副本读取。
4. **MPP OOM / spill**：TiFlash 有自己内存限制与算子落盘；看 TiFlash 内存、Exchange 数据量、join build 侧大小；拆 SQL、增大节点内存或降低并发。
5. **不支持的函数/报错**：TiFlash 能力边界随版本变化；在 TiDB 侧 EXPLAIN 会对不可下推给出提示；避免用 hint 强制不支持的算子。
6. **DDL / schema 同步**：TiFlash 需要同步表结构；DDL 变更期间副本可能短暂不可用/进度变化；强依赖 TiFlash 的分析任务要避开大 DDL 窗口。
7. **副本读取策略**：跨 zone 读会加延迟；tiflash_replica_read=all_replicas 默认允许任意 zone，生产可用 closest_adaptive/closest_replicas 按容灾与延迟需求调整。

**两个典型病例（示意）**：一是刚执行完 SET TIFLASH REPLICA 1 就跑了报表，EXPLAIN 没选 TiFlash——TIFLASH_REPLICA 里 PROGRESS 只有 0.4、AVAILABLE=0，等副本追平后才出现 mpp[tiflash]；二是已走 TiFlash 的查询变慢，TiFlash apply 延迟与 wait index 指标同时上升，根因是导入高峰把 TiFlash 磁盘打满，错开高峰/扩容后恢复。

**排查顺序建议**：先确认副本（AVAILABLE / PROGRESS）→ 再看计划（EXPLAIN 的 task 列是否 mpp[tiflash]）→ 再看执行（wait index / MPP 任务 / 内存与落盘）→ 最后看 TiFlash 节点资源（CPU / IO / 磁盘 / S3）。大多数“TiFlash 没生效”不是 SQL 写错，而是副本还没追上、label 没打对、引擎集合/开关不包含 TiFlash，或计划因代价选了 TiKV。

**关键默认值**（TiDB v8.5.8 已核验）：

| 项 | 默认 | 说明 |
|---|---|---|
| tidb_allow_mpp | true | 允许 MPP 执行 |
| tidb_enforce_mpp | false | 不强制 MPP |
| tidb_isolation_read_engines | tikv,tiflash,tidb | 可读引擎集合 |
| tiflash_replica_read | all_replicas | 可选 closest_adaptive / closest_replicas |
| TiFlash 副本数 | 0（未设置） | 需 DDL 显式 SET TIFLASH REPLICA n |
| TIFLASH_REPLICA 列 | 7 列 | TABLE_SCHEMA / TABLE_NAME / TABLE_ID / REPLICA_COUNT / LOCATION_LABELS / AVAILABLE / PROGRESS |
| MaxRemoteReadCountPerNodeForClosestReplicas | 3 | closest_replicas 下每节点允许的跨 zone 读 Region 数 |
| disaggregated-tiflash | false（标准形态） | 存算分离配置项，非默认 |

![TiFlash 排障](06-TiFlash与HTAP-figs/fig6-troubleshoot.png)

---

## 七、横向对比与面试映射

### 7.1 TiFlash vs ClickHouse / Doris / StarRocks

| 维度 | TiFlash（TiDB HTAP） | ClickHouse / Doris / StarRocks |
|---|---|---|
| 事务一致性 | 共享 TiDB 事务与 MVCC，读与 TiKV 同快照 | 各有自己的事务/导入模型；与 OLTP 库需 ETL/同步 |
| 复制 | Raft Learner，自动同步 TiKV 日志 | 导入/副本机制（MergeTree / 物化视图 / 多副本） |
| 存储 | DeltaMerge（Delta+Stable，LSM 式列存） | 列式文件 + 后台 compaction/merge |
| 计算 | MPP + Exchange，TiDB 优化器统一选路 | MPP 向量化；有独立优化器/执行层 |
| 接入 | SQL 直接查 TiDB 表，无需迁移数据 | 需要建表/导入/同步 |

一句话：**TiFlash 的优势是“和分析共享同一份事务数据”，不是“单看列存性能一定超过专用数仓”**；它把 HTAP 的一致性、部署、SQL 统一放在 TiDB 体系内。


与 MySQL + 数仓的对比：MySQL + ETL + 数仓的架构把事务与分析割裂，分析延迟取决于同步周期，且需要维护两套存储；TiDB + TiFlash 把分析副本纳入同一个事务与 Raft 复制体系，读一致性由 MVCC + ReadIndex 保证，代价是 TiFlash 节点与列存副本的资源开销。

### 7.2 面试题

**问：TiFlash 是怎么同步数据的？**
答：TiFlash 副本是 Raft Learner；TiKV Leader 把日志/快照发给它，TiFlash proxy（Rust raftstore 扩展）接收并 apply，写入 DeltaMerge 的 Delta，后台 merge 到 Stable DTFile。Learner 不投票，所以不影响写提交。

**问：TiFlash 读为什么不会读到旧数据？**
答：读前 LearnerReadWorker 批量拿每个 Region 的 read_index（通过 proxy 向 TiKV 取），等本地 appliedIndex ≥ read_index；再按 read_ts 做 MVCC 过滤；遇到 epoch 不匹配/锁冲突重试或解决。

**问：Learner 是什么？为什么用 Learner 不用普通副本？**
答：Learner 只复制不投票；普通副本会进多数派，增加写延迟并让 TiFlash 故障影响事务可用性。Learner 可以随时加/删，写路径无感。

**问：MPP 怎么执行？**
答：TiDB 生成 MPP 计划（ExchangeSender/Receiver），用 DispatchMPPTask 把 fragment 发给 TiFlash 节点；TiFlash 的 MPPTask 注册 tunnel、执行扫描/Join/Agg 等，通过 Exchange（hash/broadcast/passthrough）交换数据；根任务结果由 MPPGather 收回到 TiDB。

**问：什么时候不选 TiFlash？**
答：没有 engine=tiflash 的副本或副本不可用、引擎集合不含 tiflash、表达式/算子不支持、代价不划算（小表/TiFlash 启动惩罚/Exchange 网络成本）、MPP 被禁用等。

**问：DeltaMerge 是什么？**
答：Delta（内存/落盘的小列文件，吸收写入）+ Stable（不可变列式 DTFile），后台 merge/GC；读时合并 Delta 与 Stable 并按 MVCC 过滤，类似 LSM 在列存里的变体。

**问：副本进度怎么算？**
答：calculateTiFlashProgress 用“无落后的 TiFlash peer 数 / (Region 数 × 副本数)”；0~1，1 表示完成。TIFLASH_REPLICA 表展示 AVAILABLE 与 PROGRESS。

### 7.3 容易答错的点

- 说“TiFlash 是第 4 个副本/要参与多数派”——错。
- 说“写要等 TiFlash 同步”——错。
- 说“读 TiFlash 可以不管副本进度，反正 TiDB 会补”——错，会等待/超时/报错。
- 说“MPP 把所有数据拉回 TiDB 算”——错，计算在 TiFlash，TiDB 协调与收结果。
- 说“副本数越多越好”——磁盘、同步、调度成本都会增加。
- 说“DeltaMerge 是纯列存”——它是 Delta（写缓冲）+ Stable（列式）的混合结构。

---

## 八、写在最后

把这篇压缩成四句话：

1. **TiFlash 是 Learner 列存副本**：复制但不投票，写入只等 TiKV 多数派，不锁写。
2. **DeltaMerge** 用 Delta（写缓冲）+ Stable（DTFile）摊平写入；后台 merge 与 GC；读时合并 + MVCC 过滤。
3. **MPP** 把扫描、聚合、Join 分片到 TiFlash 节点，Exchange 重分布数据，TiDB 负责计划、派发与收集。
4. **读一致性** = ReadIndex + wait appliedIndex + MVCC；异步复制不等于脏读，副本落后会等待或报错。

关键数字速查：

| 数字 / 名称 | 含义 |
|---|---|
| Learner | TiFlash 副本角色：复制、不投票 |
| 0 | TiFlash 副本默认数量（需 DDL 设置） |
| engine=tiflash | PD 中 TiFlash Store 的 label |
| tikv,tiflash,tidb | tidb_isolation_read_engines 默认 |
| all_replicas | tiflash_replica_read 默认；另有 closest_adaptive / closest_replicas |
| true / false | tidb_allow_mpp 默认 / tidb_enforce_mpp 默认 |
| 3 | closest_replicas 下每节点允许的跨 zone 读 Region 数 |
| Delta + Stable | DeltaMerge 的两部分：写缓冲 + 不可变列存 DTFile |
| ReadIndex / waitIndex | 读一致性：向 TiKV 确认 read_index，等本地 appliedIndex 追上 |
| TIFLASH_REPLICA | 副本状态表：REPLICA_COUNT / LOCATION_LABELS / AVAILABLE / PROGRESS |

下一篇：**T7 · DDL 与 Online Schema Change**——TiDB 的 DDL 不靠外部工具：job 状态机、DDL owner 与 lease、schema 版本如何在多 TiDB 节点间对齐，以及“加索引为什么不锁表”。

---

*来源与核验：源码引用自 TiDB v8.5.8（commit 8b857ef）、TiFlash v8.5.8（commit 3abdec8）、TiKV v8.5.8（commit a1fdd6a）、PD v8.5.8（commit 4ecadf2）。关键文件：TiDB 的 pkg/executor/mpp_gather.go、pkg/store/copr/mpp.go、pkg/domain/infosync/tiflash_manager.go、pkg/ddl/ddl_tiflash_api.go、pkg/infoschema/tables.go、pkg/util/tiflash/tiflash_replica_read.go、pkg/config/config.go；TiFlash 的 dbms/src/Storages/DeltaMerge/{DeltaMergeStore.h,DeltaMergeDefines.h}、dbms/src/Storages/KVStore/Read/{LearnerReadWorker.cpp,LearnerRead.h}、dbms/src/Storages/KVStore/Decode/PartitionStreams.cpp、dbms/src/Flash/Mpp/{MPPTask.cpp,MPPTaskManager.cpp}、dbms/src/Core/TiFlashDisaggregatedMode.h、dbms/src/Storages/StorageDisaggregated.cpp。默认值取自源码常量与配置（tidb_allow_mpp=true、tidb_enforce_mpp=false、IsolationRead.Engines=[tikv,tiflash,tidb]、tiflash_replica_read=all_replicas、MaxRemoteReadCountPerNodeForClosestReplicas=3 等）；TIFLASH_REPLICA 列来自 pkg/infoschema/tables.go。*
