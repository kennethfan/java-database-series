# TiDB 源码深挖 ⑧/10 · BR 物理备份与 TiCDC：不锁表也能捕获每一次变更？

**TiDB 没有 MySQL 那样贯穿始终的 binlog 让外部工具消费，也不靠触发器或影子表做变更捕获。它的答案有两个：**BR 负责备份/恢复**——在某个时间戳 backupTS 上取一个 MVCC 一致快照，把数据按 Region 扫成 SST 写到对象存储；要回到任意时刻，再接上**日志备份**（TiKV 持续把变更写文件、BR 推进全局 checkpoint），做 PITR。**TiCDC** 负责持续变更流——TiKV 内部 CDC observer 从 Raft apply 的写入批次里提取行变更，TiCDC 的 puller 订阅 Region、sorter 排序、sink 写下游，checkpoint 续传。两者都绕不开同一条生命线：GC safepoint。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 TiDB 子系列第八篇。前面讲了 TiKV（T2）、事务与 TSO（T3）、PD（T5）、TiFlash（T6）、DDL（T7）；这一篇讲 **备份恢复与 CDC**：BR 的物理备份/恢复与 PITR、BR 日志备份、TiCDC 的变更捕获与 checkpoint、以及它们和 GC safepoint 的关系。
>
> **源码版本**：TiDB v8.5.8（commit 8b857ef）、TiKV v8.5.8（commit a1fdd6a）、PD v8.5.8（commit 4ecadf2）、TiFlow（TiCDC）v8.5.8（commit b4d3c9a）。关键文件：TiDB 的 br/pkg/{backup,restore,task,checkpoint,stream,streamhelper,metautil,pdutil,utils}/、br/cmd/br/、dumpling/；TiKV 的 components/{backup,backup-stream,compact-log-backup,cdc,resolved_ts}/src/；TiFlow 的 cdc/{capture,owner,processor,puller,sink,redo,scheduler,kv,entry,model}/。

---

## 一、先说人话：BR 和 TiCDC 各解决什么问题

**BR（Backup & Restore）**：

- **快照备份**：选一个时间戳 backupTS，从 PD/TiKV 得到一致的数据快照，把数据按 Region 扫成 SST 文件写到外部存储（本地、S3、GCS 等），同时写 BackupMeta（schema、DDL、数据文件清单、校验和等）。
- **快照恢复**：读 BackupMeta → 恢复 schema → 把 SST ingest 回 TiKV（按 Region split/scatter）→ 校验、加载统计、等 TiFlash 等。
- **日志备份 + PITR**：先用全量备份做基线，再让 TiKV 持续把变更（行/DDL）写成日志文件上传；恢复时先恢复全量，再重放到指定的 restored-ts，回到任意时间点。

**TiCDC**：

- 从 TiKV 拉取变更事件（行变更、DDL、resolved_ts），按表分表复制到下游（MySQL、Kafka、对象存储等）。
- 不依赖 binlog/触发器；源库写入继续，CDC 作为旁路观察者读取 TiKV 内部变更流。
- checkpoint 记录每张表已复制到哪个时间戳；故障后从 checkpoint 续传；需要跨表/全库一致时可开启 redo（consistent）日志。

**共同点**：BR 的 backupTS、日志备份的 startTS、TiCDC 的 checkpointTs，都必须保证所需的旧版本数据没有被 GC 回收。它们通过 PD 的 **service GC safepoint** 注册一个带 TTL 的安全点（BR 与 TiCDC 各自注册），GC 只能推进到所有 safepoint 的最小值。

---

## 二、背景与误区

### 2.1 为什么快照要选一个时间戳

TiDB 的数据是多版本（MVCC）的：同一个 key 可能存在多个 commit_ts 的版本。如果 BR 边扫边取最新数据，期间有事务提交，不同 Region 读到的就不是同一时刻的快照。BR 的做法是：

1. 从 PD 取 TSO 作为 backupTS（也可以用 --backupts 指定）；
2. 所有 TiKV 都按 backupTS 读 MVCC 快照，只返回 commit_ts <= backupTS 的版本；
3. 备份期间的新写入被 MVCC 隔离在外，数据是一致快照。

前提是这个 backupTS 之后还要能读到——也就是 GC 不能越过 backupTS。BR 会先用 CheckGCSafePoint 检查，再注册自己的 service safepoint。

### 2.2 为什么 TiDB 不靠 binlog

TiDB 早期有 TiDB Binlog，但 4.0 之后 TiCDC 成为主流的变更捕获方案：TiKV 内部已经有 Raft apply 的写入批处理与 MVCC，CDC observer 可以直接在 TiKV 侧把每个 Region 的写入转成行变更事件，无需额外维护一套 binlog 文件、Pump/Drainer 链路。代价是：

- 需要在 TiKV 上增加 CDC observer 与 resolved_ts 计算；
- TiCDC 需要自己解决表调度、排序、checkpoint、DDL 同步、下游一致性；
- 下游可能收到重复写入（默认 at-least-once），需要幂等或 redo。

### 2.3 快照备份 vs 逻辑导出

- **物理备份（BR）**：按 Region 扫 RocksDB 生成 SST，速度快、适合大数据量；恢复是 SST ingest；版本/集群绑定较紧。
- **逻辑导出（Dumpling / mysqldump）**：导 SQL 或 CSV，灵活、可跨版本/跨库；慢、恢复需要重新执行 SQL/导入。
- **TiCDC**：持续增量流，适合同步、双活、下游数仓/消息队列；不等于备份（它不存全量，且依赖 GC safepoint）。

### 2.4 五个常见误区

1. **“BR 备份会锁表”**：快照备份读的是 MVCC 快照，不锁业务写入；影响主要是扫描/网络/存储 IO，可用并发与限速控制。但备份期间要保护 GC safepoint，否则旧版本被 GC 后备份失败。
2. **“TiCDC 靠 binlog，所以 TiDB 必须有 binlog”**：不需要。TiCDC 通过 TiKV 的 CDC gRPC 接口拉变更；DDL 也是从 TiKV 的 DDL job 记录拉取，不是 binlog。
3. **“TiCDC 不会重复”**：默认语义是 at-least-once；故障恢复可能重放 checkpoint 之后的数据，需要下游按主键幂等或使用 redo 来保证一致性。
4. **“TiCDC 删了任务，GC 就自动恢复”**：不一定。service safepoint 有 TTL；任务退出/暂停后 TTL 未过期时仍可能挡住 GC，要让 GC 恢复需等 TTL 过期或显式处理（源码里 pause/stop 有对应的安全点行为，使用时按版本确认）。
5. **“日志备份 = 增量快照”**：不是。日志备份是持续捕获变更的 WAL 式文件流，PITR 靠“全量基线 + 重放日志”；BR 的增量快照则是 --lastbackupts 的另一条路径，两者目的和恢复方式不同。


### 2.5 备份与 CDC 的分工

BR 解决“回到过去”：在某个时间点有一份完整、可恢复的数据；TiCDC 解决“持续向前”：把变化不断送到下游。两者可以并存，但职责不同：不要把 TiCDC 当备份（它依赖源集群的 GC safepoint 和历史数据，且不保留全量基线），也不要用 BR 替代实时同步（BR 是批式快照/日志重放，不是毫秒级流）。生产上常见的是“BR 定期全量 + 日志备份做 PITR”，“TiCDC 做下游同步/数仓/消息流”，两者各自注册 safepoint，互不影响但共同约束 GC 能推进到哪里。

---

## 三、核心数据结构

### 3.1 BR 的备份元数据与文件

- **BackupMeta**：一次备份的总元数据：StartVersion/EndVersion（backupTS）、ClusterId、ClusterVersion、BrVersion、schema/DDL、数据文件（SST）列表、checksum、存储后端等。metautil.MetaWriter 支持把大 meta 拆成多个 MetaFile（源码 MetaFileSize = 128 MiB）。
- **备份文件**：TiKV 在 backupTS 扫描出的 SST 文件（按 Region/CF）；BR 记录它们的 key range、大小、校验和。
- **checkpoint**：BR 默认开启 checkpoint mode（--use-checkpoint，默认 true）；进度按 key range 记录在存储上，失败可续传。开启 checkpoint 时默认 GC TTL 从 5min 提高到 72min（DefaultCheckpointGCSafePointTTL）。
- **DDL**：备份元数据里带 schema（建库建表、索引等）；增量快照会记录 (lastBackupTS, backupTS] 之间的 DDL job 到 meta，恢复时回放。

### 3.2 BR 的恢复

RestoreTables（snapclient）完成 SST 恢复：下载/读取备份的 SST，按 Region 切分、ingest 到 TiKV，并让 PD split/scatter 这些 Region；之后 RestorePipeline 做 checksum、加载统计、等待 TiFlash 副本等。恢复 schema 的 DDL 必须先执行，且目标表/库需要是空或可覆盖的状态。

### 3.3 日志备份（BR log backup）的存储结构

- TiKV backup-stream 组件按 Region 观察变更，把行变更/DDL 写入临时文件（按表/范围组织），flush 时上传到外部存储（SST/数据文件 + 元数据）。默认 max_flush_interval=3min，后台每 5s 检查一次，超过间隔的 80% 就触发 flush（router.should_flush）。
- BR 侧的 CheckpointAdvancer（br/pkg/streamhelper/advancer.go）向 TiKV 查询各 Region 的 GetLastFlushTSOfRegion，合并出全局 checkpoint，写入日志备份的 metadata。checkpoint 决定“能恢复到哪一刻”。
- 日志备份任务的 StartTs（br log start --start-ts）是日志的起点；任务信息包含 Storage、StartTs、EndTs、Name、TableFilter、压缩方式等。

### 3.4 GC safepoint：BR/CDC 的生命线

PD 维护全局 GC safepoint；此外各任务（BR、TiCDC 等）通过 UpdateServiceGCSafePoint 注册 **service safepoint**：一个 ID + TTL + 安全点时间戳。GC 推进时不能越过所有 safepoint 的最小值。

- BR 快照备份：backupTS 必须 ≥ 当前 GC safepoint；注册 safepoint 并定期续期（默认 TTL 5min；checkpoint 模式 72min）。
- BR 日志备份：startTS 之前的数据要保留；启动任务时 safepoint TTL 默认 30min，pause 时 24h（DefaultStreamStartSafePointTTL=1800、DefaultStreamPauseSafePointTTL=86400）。
- TiCDC：owner 为每个 upstream 计算所有 changefeed 的最小 checkpointTs，注册 checkpointTs - 1 作为 safepoint upper bound（因为 changefeed 启动时会做 (checkpointTs-1) 的快照读）。

### 3.5 TiCDC 的核心结构

- **Capture / Owner**：TiCDC 集群由多个 capture 组成；通过 etcd 选主，owner 负责调度 changefeed 和表（table span）到 capture。
- **Changefeed / Processor / Table**：changefeed 是复制任务；processor 是 capture 上的执行单元；表被拆成 table span 分配给 capture；每个表有 puller → sorter → sink 的流水线。
- **Puller**：TiCDC 侧通过 TiKV CDC gRPC 订阅 Region 变更；MultiplexingPuller 多路复用多个表的订阅，处理 KV 事件与 Resolved 事件。
- **DDL puller / ddl manager**：DDLJobPuller 从 TiKV 拉取 DDL job；ddlManager 记录 pending DDL，等相关表的 checkpointTs 追上 DDL commitTs 后才执行 DDL（全局 DDL 等所有表，非全局 DDL 只等相关表），保证 schema 与数据顺序一致。
- **Sorter / Sink**：按表/commitTs 排序后写入下游；sink 支持 MySQL（事务）、Kafka、对象存储、blackhole 等（按版本与配置）；sink 有 checkpoint 推进。
- **Redo**：可选的一致性日志（meta + row + DDL 文件；默认 flush 1000ms、单文件最大 64MB），恢复时按 commitTs/startTs 重排后应用，用于跨表一致性/故障恢复。

---

## 四、关键流程

### 4.1 快照备份：从 backupTS 到 BackupMeta

1. 解析参数、连接 PD/TiKV、初始化存储（--send-credentials-to-tikv 默认 true，--checksum 默认 true，压缩默认 zstd，--ratelimit 默认不限速，备份并发默认 4/TiKV 节点、上限 256）。
2. client.GetTS 取 backupTS，并检查 GC safepoint；BR 注册 service safepoint 并启动 keeper（到期续期）。
3. BuildBackupRangeAndSchema 按表过滤条件得到 key ranges 与 schema（以及 placement policies）；metautil.MetaWriter 写 BackupMeta。
4. 构造 backuppb.BackupRequest（含 backupTS、存储后端、并发、压缩、校验、资源组等），调用 client.BackupRanges：BR 按 Region/Store 把请求发给 TiKV；TiKV 在 backupTS 扫描 RocksDB（按 CF），生成 SST 写入外部存储。
5. 汇总数据文件与校验和，写完 BackupMeta；若有 checkpoint，则更新进度；完成后移除 service safepoint（或按 checkpoint 模式保留以便续传）。

```go
// br/pkg/task/backup.go（TiDB v8.5.8，节选）
backupTS, err := client.GetTS(ctx, cfg.TimeAgo, cfg.BackupTS)
if err != nil { return errors.Trace(err) }
sp := utils.BRServiceSafePoint{
    BackupTS: backupTS,
    TTL:      client.GetGCTTL(),
    ID:       client.GetSafePointID(),
}
...
err = utils.StartServiceSafePointKeeper(cctx, mgr.GetPDClient(), sp)
...
ranges, schemas, policies, err := client.BuildBackupRangeAndSchema(
    mgr.GetStorage(), cfg.TableFilter, backupTS, isFullBackup(cmdName))
...
metawriter := metautil.NewMetaWriter(client.GetStorage(),
    metautil.MetaFileSize, cfg.UseBackupMetaV2, "", &cfg.CipherInfo)
...
checksumMap, err := client.BackupRanges(ctx, ranges, req, uint(cfg.Concurrency),
    cfg.RangeLimit, cfg.ReplicaReadLabel, metawriter, progressCallBack)
```

BackupRequest 里 StartVersion=lastBackupTS、EndVersion=backupTS；增量快照通过 --lastbackupts 指定上一次的 TS，并额外备份区间内的 DDL job。

![快照备份与恢复](08-备份恢复与CDC-figs/fig1-snapshot-backup-restore.png)

### 4.2 快照恢复：schema、SST、校验

RunRestore 大致按“读 meta → 恢复 schema → 恢复表数据 → pipeline 收尾”：

1. 读 BackupMeta（可能是分片 MetaFile），解析 schema 与表信息；
2. 通过 ExecDDLs 执行建库/建表/索引等 DDL（--no-schema 可跳过，但目标表需已存在且为空）；
3. RestoreTables：按表/Region 下载 SST，ingest 到 TiKV，并通过 PD split/scatter Region；
4. RestorePipeline：checksum、load stats、等待 TiFlash 副本等；
5. 如果有日志备份，PITR 会先恢复到全量基线，再进入日志重放阶段（RestoreTS 指定目标时间）。

```go
// br/pkg/task/restore.go（TiDB v8.5.8，节选）
if err = client.ExecDDLs(ctx, ddlJobs); err != nil {
    return errors.Trace(err)
}
...
rtCtx := snapclient.RestoreTablesContext{
    SplitSizeBytes: kvConfigs.MergeRegionSize.Value,
    SplitKeyCount:  kvConfigs.MergeRegionKeyCount.Value,
    ...
}
if err := client.RestoreTables(ctx, rtCtx); err != nil {
    return errors.Trace(err)
}
plCtx := snapclient.PipelineContext{
    Checksum:   cfg.Checksum && !client.IsIncremental(),
    ...
    RestoreTS:  restoreTS,
}
if err := client.RestorePipeline(ctx, plCtx, createdTables); err != nil {
    return errors.Trace(err)
}
```

恢复并发默认 128；恢复前应确认目标集群空间、TiKV 磁盘/Region 调度正常；恢复期间 TiKV 要 ingest SST 并 split/scatter，属于较重操作。

### 4.3 日志备份与 PITR

流程分三段：

1. **开启日志备份**：br log start --task-name ... --start-ts ... --storage ... 在存储上创建任务元数据（含范围、storage、startTS、filter），注册 GC safepoint（TTL 30min），TiKV backup-stream 开始按任务范围观察 Region；
2. **持续捕获**：TiKV backup-stream 的 observer 拿到 Region 变更后，写入临时文件；每 5s 检查 flush，达到 max_flush_interval 的 80% 就 flush 并上传；BR 的 CheckpointAdvancer 查询各 Region 的 last flush TS，推进全局 checkpoint，写入日志备份 meta；
3. **PITR 恢复**：br restore point 先做全量恢复（到全量备份的 backupTS），再从日志文件重放 (backupTS, restored-ts] 的变更。--restored-ts 指定目标时刻；恢复前要先确认日志覆盖范围、GC safepoint 未被越过。

```rust
// components/backup-stream/src/endpoint.rs（TiKV v8.5.8，节选）
async fn starts_flush_ticks(router: Router) {
    loop {
        // check every 5s.
        tokio::time::sleep(Duration::from_secs(5)).await;
        router.tick().await;
    }
}

// components/backup-stream/src/router.rs（节选）
pub fn should_flush(&self, flush_interval: &Duration) -> bool {
    // 0.8x 时开始准备，给真正 flush 留缓冲
    self.get_last_flush_time().saturating_elapsed_secs()
        >= flush_interval.as_secs_f64() * 0.8
}
```

关键数字：TiKV max_flush_interval 默认 **3min**（下限 10s），BR 日志备份启动 safepoint TTL **30min**，pause 时 **24h**。flush 越频繁，RPO 越小，但 TiKV 的写放大/上传开销越大。

![日志备份](08-备份恢复与CDC-figs/fig2-log-backup.png)

![PITR 时间线](08-备份恢复与CDC-figs/fig3-pitr-timeline.png)

### 4.4 GC safepoint：不让旧数据被回收

- **BR 快照**：CheckGCSafePoint(backupTS) 确认 backupTS 没被 GC；注册 safepoint 并周期续期（checkGCSafePointGapTime = 5s 检查一次）；完成后 TTL=0 释放。
- **BR 日志备份**：startTS 之前的数据不能回收；任务存活时靠 safepoint + TTL 保护；pause 用 24h 长 TTL 保证暂停期间仍可恢复。
- **TiCDC**：owner 的 calculateGCSafepoint 取每个 upstream 下所有 changefeed 的最小 checkpointTs；updateGCSafepoint 注册 checkpointTs - 1，并通过 GCManager 续期。changefeed 被删除/暂停后，需要按 TiCDC 逻辑清理 safepoint。
- **GC 推进**：PD 的 GC safepoint 不能超过任何 service safepoint；否则旧版本被删，BR/CDC 之后会报“safe point 已过”或拿不到需要的数据。

```go
// cdc/owner/owner.go（TiCDC v8.5.8，节选）
// GcSafepoint is the minimum checkpointTs of all changefeeds ...
func (o *ownerImpl) updateGCSafepoint(
    ctx context.Context, state *orchestrator.GlobalReactorState,
) error {
    minChekpoinTsMap, forceUpdateMap := o.calculateGCSafepoint(state)
    for upstreamID, minCheckpointTs := range minChekpoinTsMap {
        ...
        // start 时 CDC 会做 (checkpointTs - 1) 的快照读，因此上界是 checkpointTs - 1
        gcSafepointUpperBound := minCheckpointTs - 1
        ...
        err := up.GCManager.TryUpdateGCSafePoint(ctx, gcSafepointUpperBound, forceUpdate)
        ...
    }
    return nil
}
```

![GC safepoint 保护](08-备份恢复与CDC-figs/fig4-gc-safepoint.png)

### 4.5 TiCDC：从 TiKV CDC 到下游

1. **创建 changefeed**：写入任务配置（sink、filter、startTS、consistent/redo 等），owner 调度到 capture；
2. **TiKV CDC observer**：delegate.on_batch 在 Region 的 Raft 写入被 apply 时处理 CmdBatch，把 Put/Delete/Commit 等转换成行事件（包括 old value，用于 UPDATE/DELETE 的下游回填）；resolved_ts 组件计算每个 Region 的安全 resolvedTs（没有早于它的未提交事务）；
3. **Puller**：TiCDC 的 MultiplexingPuller 通过 TiKV CDC gRPC 订阅 Region，收到 KV 事件交给消费函数，收到 Resolved 事件更新表级 progress/frontier；
4. **DDL**：DDLJobPuller 从 TiKV 拉 DDL job；ddlManager 等相关表的 checkpointTs 追上 DDL 的 commitTs 后才执行 DDL，避免“数据先到、表结构还没到”；
5. **Sorter / Sink**：按表/commitTs 排序后写入 sink；sink 成功后 checkpoint 推进；redo 开启时先写 redo 日志（meta/row/DDL；默认 1s 或 64MB 触发 flush/rotate），恢复时按 commitTs 重排；
6. **checkpoint 与调度**：owner 维护 changefeed 的 checkpoint；capture 故障时 owner 把表重新调度到其他 capture，从表 checkpoint 续传；默认 at-least-once。

```rust
// components/cdc/src/delegate.rs（TiKV v8.5.8，节选）
pub fn on_batch(&mut self, batch: CmdBatch, ...) -> Result<()> {
    if batch.cdc_id != self.handle.id {
        return Ok(());
    }
    for cmd in batch.into_iter(self.region_id) {
        let Cmd { index, term: _, mut request, mut response } = cmd;
        ...
        if !request.has_admin_request() {
            let flags = WriteBatchFlags::from_bits_truncate(request.get_header().get_flags());
            self.sink_data(index, request.requests.into(), flags,
                old_value_cb, old_value_cache, statistics)?;
        } else {
            self.sink_admin(request.take_admin_request(), response.take_admin_response())?;
        }
    }
    Ok(())
}
```

```go
// cdc/puller/multiplexing_puller.go（TiCDC v8.5.8，节选）
func (p *MultiplexingPuller) runEventHandler(ctx context.Context,
    inputCh <-chan kv.MultiplexingEvent) error {
    for {
        var e kv.MultiplexingEvent
        select {
        case <-ctx.Done():
            return ctx.Err()
        case e = <-inputCh:
        }
        progress := p.getProgress(e.SubscriptionID)
        if progress == nil {
            continue
        }
        if e.Val != nil {
            if err := progress.consume.f(ctx, e.Val, progress.spans); err != nil {
                return errors.Trace(err)
            }
        } else if e.Resolved != nil {
            ...
            progress.resolvedEventsCache <- e
            p.schedule(ctx, progress)
        }
    }
}
```

![TiCDC 数据流](08-备份恢复与CDC-figs/fig5-cdc-pipeline.png)

### 4.6 为什么 DDL 和数据能对上

TiCDC 的 DDL 不是简单地“收到 DDL 就执行”：

- **全局 DDL**（如 CREATE/DROP DATABASE、建表）影响所有表：ddlManager 要等所有相关表 checkpoint 追上 DDL commitTs 才执行；
- **非全局 DDL**（如某表加索引/改列）只需等相关表 checkpoint 追上；
- **DDL sink** 执行到下游后，changefeed 的 schema 状态才更新，后续该表的数据才能按新 schema 写；
- 被过滤掉的 DDL/不支持的 DDL 要有明确的 filter 规则；DDL 卡住（等表 checkpoint）时，changefeed 会表现为 lag。

这样保证了“下游看到的表结构与事件顺序一致”，代价是 DDL 期间 changefeed 可能短暂等待。

### 4.7 增量快照备份与 PITR 的区别

- **BR 增量快照**：--lastbackupts 备份 (lastBackupTS, backupTS] 内的变化与 DDL，恢复时按基线+增量叠加；适合定期快照、节省空间。
- **PITR（日志备份）**：持续日志流，目标时间可以是任意 TS；恢复点是“全量 + 日志重放”，适合误删/故障回滚；对日志文件的完整性、GC safepoint 和任务持续运行要求更高。

两者都依赖 backupTS 的一致性，但增量快照是离散的，PITR 是连续的。


### 4.8 BR 与 TiCDC 在 GC 上的会合点

虽然 BR 和 TiCDC 是两套独立系统，但它们最终都落到 PD 的 GC safepoint 上：

- **BR 快照**关心 backupTS 之前的版本还在不在；
- **BR 日志备份**关心 startTS 起的历史变更是否被保留，以及日志任务是否还在续期 safepoint；
- **TiCDC** 关心每个 upstream 的 min(checkpointTs) 之后的数据不被 GC 回收。

如果一张大表上有多个 TiCDC changefeed 和长期日志备份，PD 的 GC 会一直被最小 safepoint 按住，MVCC 版本堆积、TiKV 磁盘上涨。排查“磁盘一直涨”时，除了业务写入，也要看是否存在被遗忘的 BR/CDC safepoint。反过来，如果任务长时间停止导致 TTL 过期，GC 越过安全点，之后再恢复任务会失败，需要重新做全量备份或调整恢复点。

---

## 五、设计取舍

**1. 物理备份 vs 逻辑导出。** BR 生成 SST 并按 Region 并行，吞吐高、恢复快，适合大数据量；但备份文件的版本/集群/加密/存储耦合更紧。Dumpling 导 SQL/CSV，跨版本灵活但慢，恢复要重放 SQL。生产上常见组合是“定期 BR 全量 + 日志备份做 PITR + 必要时 Dumpling 做逻辑归档”。

**2. 全量 + 日志备份 vs 频繁增量快照。** 日志备份能提供任意时间点恢复，但要求 TiKV 长期开 backup-stream、维护日志文件与全局 checkpoint、占用存储与网络；增量快照更简单，但恢复点取决于快照频率。RPO/RTO 的取舍要看业务能接受丢多少数据、恢复多久。

**3. 物理备份对在线业务的影响。** 备份读 MVCC 快照不锁写，但扫描 RocksDB、生成/上传 SST、网络带宽都会影响在线延迟；BR 提供并发（默认 4/TiKV 节点）、--ratelimit、--compression-type 等旋钮。备份的安全点如果设得太长会阻止 GC、增加存储，设得太短又容易失败/续传。

**4. TiCDC 无锁旁路 vs binlog。** 直接读 TiKV CDC 省掉 binlog 链路，但也让 CDC 成为 TiKV 内部的观察者：Region 多、表多时 observer/resolved_ts 有成本；TiCDC 自己承担调度、排序、checkpoint、DDL 协调。好处是接入简单、延迟低，且能拿到 MVCC 语义下的完整变更。

**5. at-least-once vs redo 一致性。** 默认至少一次让实现简单、性能好，但下游要处理重复；redo 要在写路径多写一份日志（磁盘/S3、1s flush、64MB 文件），恢复时还要重排，换来跨表一致性与更安全的断点恢复。是否启用要看下游是否能幂等、是否接受重复。

**6. GC safepoint 的生命线。** BR/CDC 都通过 service safepoint 阻止 GC 越界；好处是无需停写/停 GC，代价是 TTL 与任务存活状态必须被监控：任务挂了但 TTL 还很长会长期阻止 GC（磁盘涨）；TTL 到期而任务没续上又会导致备份/CDC 失败。


**7. 安全点 TTL 的取舍。** TTL 太短：任务进程抖动/网络抖动时 safepoint 先过期，GC 可能越过安全点导致备份/CDC 失败；TTL 太长：任务已停但 safepoint 还挡着 GC，存储成本上升。BR/KV 侧默认值 5min、checkpoint 72min、日志备份 start 30min/pause 24h，TiCDC 由 owner 持续刷新；生产中要监控“任务状态”和“safepoint 是否存在”两个维度，而不是只看任务进程活着。

---

## 六、生产视角

**BR 备份/恢复**：

- 备份策略：定期全量 BR + 持续日志备份；保留周期按合规与 RTO/RPO 设计；定期做恢复演练（尤其 PITR 到指定时间点）。
- 常用参数（源码已核验默认值）：--concurrency=4（每 TiKV 节点并发，最大 256）、--ratelimit（默认不限，MB/s per node）、--checksum 默认 true、压缩默认 zstd、--send-credentials-to-tikv 默认 true、--use-checkpoint 默认 true、--ignore-stats 默认 true；恢复并发默认 128。
- 观测：备份/恢复进度、checkpoint 是否推进、S3/对象存储权限与限流、TiKV 磁盘/IO/网络、备份耗时与数据量；备份失败时看 CheckGCSafePoint 是否报 safe point 太老、checkpoint 是否可续传、存储是否可写。
- 注意：备份期间 backupTS 需被 GC safepoint 保护；checkpoint 模式默认 GC TTL 72min；日志备份的 startTS 不可早于全量备份的 backupTS 之后仍被 GC 清理的数据；restored-ts 必须在日志覆盖范围内。

**TiCDC**：

- 监控：changefeed 的 checkpointTs/resolvedTs lag、sink latency、puller/sorter 内存与缓冲、capture/processor 状态、DDL 等待、GC safepoint、redo 目录/S3 容量。
- 常见故障：
  1. **checkpoint lag 大**：上游大事务/长事务导致 resolvedTs 上不去；TiKV CDC observer 压力；下游 sink 慢或重试；表调度不均；先分上下游；
  2. **GC safepoint 阻挡**：changefeed 的 checkpoint 太旧，service safepoint 让 GC 不能推进；磁盘增长，需处理滞后 changefeed；
  3. **DDL 卡住**：等表 checkpoint 追上 DDL commitTs，或 DDL 不被支持/被过滤规则影响；
  4. **下游重复/顺序问题**：默认 at-least-once，崩溃恢复可能重放；下游按主键幂等，需要全局一致时启用 redo；
  5. **capture 故障**：owner 重新调度表到其他 capture，从 checkpoint 续传；检查 capture 存活与 etcd。
- tiup cdc cli changefeed query 等命令可查看 changefeed 状态；结合 Grafana 的 TiCDC 面板看 lag 与 sink 指标。

**GC safepoint 的运维提醒**：

- BR 快照 TTL 默认 5min，checkpoint 模式 72min；日志备份 start TTL 30min、pause 24h；TiCDC 由 owner 按 min checkpointTs - 1 持续更新；
- 任务异常退出时，注意 TTL 窗口：TTL 内的 GC 保护可能存在，TTL 过后如果任务还要续用旧数据就会失败；及时清理不用的备份/CDC 任务，但不要误删仍在使用的 safepoint。

**关键默认值（v8.5.8 已核验）**：

| 项 | 默认 | 说明 |
|---|---|---|
| BR backup concurrency | 4 | 每 TiKV 节点并发，最大 256 |
| BR restore concurrency | 128 | restore 并发 |
| BR checksum | true | 备份/恢复校验；增量备份会关闭 |
| BR compression-type | zstd | 可选 lz4 / zstd / snappy |
| BR ratelimit | 0（不限） | MB/s per node |
| BR use-checkpoint | true | 断点续传 |
| BR GC TTL | 300s / 4320s | 普通 5min；checkpoint 模式 72min |
| BR backupmeta version | v2 | use-backupmeta-v2=true |
| BR meta file size | 128 MiB | metautil.MetaFileSize |
| log backup start / pause TTL | 1800s / 86400s | 30min / 24h |
| log backup max flush interval | 3min（下限 10s） | TiKV backup-stream；每 5s tick，80% 触发 |
| TiCDC redo flush | 1000ms / 64MB | 默认刷盘间隔 / 单文件上限 |
| TiCDC GC safepoint | checkpointTs - 1 | 每个 upstream 取 changefeed 最小 checkpointTs |
| TiCDC changefeed 语义 | at-least-once | 故障恢复可能重放；redo 提供一致恢复 |

![备份/CDC 排障](08-备份恢复与CDC-figs/fig6-cdc-troubleshoot.png)

---

## 七、横向对比与面试映射

### 7.1 BR vs XtraBackup vs mysqldump

| 维度 | BR | XtraBackup | mysqldump / Dumpling |
|---|---|---|---|
| 备份方式 | 物理：按 Region 扫 MVCC 快照生成 SST | 物理：拷贝 InnoDB 数据页/redo | 逻辑：导 SQL/CSV |
| 一致性 | 取 backupTS 的一致快照 | 一致性锁/备份锁 + redo | 一致性快照（需锁/事务） |
| 分布式 | 面向 TiKV 多节点并行 | 单机 MySQL | 单机导出 |
| 恢复 | SST ingest + split/scatter | 文件恢复 + redo apply | 重放 SQL/导入 |
| PITR | 全量 + 日志备份重放到 restored-ts | 全量 + binlog | 全量 + binlog（外部工具） |

### 7.2 TiCDC vs Canal/Debezium vs TiDB Binlog

| 维度 | TiCDC | Canal / Debezium（MySQL binlog） | TiDB Binlog（早期） |
|---|---|---|---|
| 变更来源 | TiKV CDC gRPC，读取 Raft apply 的行变更与 resolved_ts | MySQL binlog | TiDB binlog 文件 |
| 侵入性 | 源库无触发器，TiKV 侧 observer | 依赖 binlog 格式与位点 | 额外 Pump/Drainer 组件 |
| 调度/续传 | capture/owner/processor + 表 checkpoint | 外部工具位点管理 | Pump/Drainer 管理 |
| 一致性 | 默认至少一次；redo 可选 | 位点 + 下游事务；依配置 | 依赖 binlog 顺序 |
| DDL | DDL puller + ddlManager 等表 checkpoint | DDL 解析/过滤 | 依赖 binlog DDL |

### 7.3 面试题

**问：BR 怎么做一致性备份？**
答：取一个 backupTS（PD TSO），所有 TiKV 按 backupTS 读 MVCC 快照生成 SST；BR 注册 service GC safepoint 防止旧版本被 GC；写 BackupMeta 记录 schema/SST/checksum；备份不锁业务写入。

**问：PITR 原理？**
答：先做全量备份得到基线；再开启 BR 日志备份，TiKV backup-stream 持续把行/DDL 变更 flush 上传；BR 的 CheckpointAdvancer 收集各 Region 的 flush 时间戳推进全局 checkpoint；恢复时先恢复全量到 backupTS，再重放日志到 restored-ts。整个链路需要 GC safepoint 保护日志起点。

**问：TiCDC 为什么不需要 binlog？**
答：TiCDC 通过 TiKV 的 CDC gRPC 接口订阅 Region 变更，TiKV 的 CDC observer 在 Raft apply 的 CmdBatch 中提取行变更，resolved_ts 组件推进安全时间戳；TiCDC 自己完成 sorter、sink、DDL 同步、checkpoint。不需要触发器或 binlog。

**问：TiCDC 如何保证不丢/一致性？**
答：表 checkpoint 记录已复制到的时间点，故障从 checkpoint 续传；默认 at-least-once；需要更高一致性时开启 redo（consistent），redo 文件按 commitTs 重排后恢复。最终一致性还依赖下游幂等和正确配置。

**问：GC safepoint 在备份/CDC 里起什么作用？**
答：BR backupTS、日志备份 startTS、TiCDC checkpointTs 之后的数据版本都不能被 GC 回收；BR/TiCDC 通过 PD 的 service GC safepoint（ID + TTL）阻止 GC 越过该点；TTL 过期/任务异常会导致数据被回收而恢复失败。

**问：为什么 BR 备份不会锁表但会影响性能？**
答：一致性由 MVCC 快照保证，不需要加表锁；但扫描 RocksDB、生成/上传 SST、网络与磁盘占用都会影响在线延迟；可用并发、限速、压缩、资源组/标签等控制。

### 7.4 容易答错的点

- 把 BR 快照备份说成“加锁拷贝数据”——不，MVCC 快照 + GC safepoint。
- 把日志备份说成“binlog”——不，TiKV backup-stream 的变更日志文件，PITR 重放。
- 把 TiCDC 说成“exactly-once”——默认 at-least-once；redo/下游幂等另说。
- 认为 TiCDC 删除后 GC 立刻恢复——TTL 可能还在保护。
- 认为 backupTS 越新越好——越新越接近当前，但需要保证 GC 不越过它，也可能影响在线；备份必须早于/等于当前并受 safepoint 保护。

---

## 八、写在最后

把 T8 压缩成四句话：

1. **BR 快照**：backupTS 的 MVCC 一致快照，按 Region 扫 SST 写存储，BackupMeta 记 schema/文件/校验；恢复先建 schema，再 ingest SST 并校验。
2. **PITR**：全量基线 + 日志备份；TiKV backup-stream flush 变更文件，BR advancer 推进全局 checkpoint；恢复时全量 + 重放日志到 restored-ts。
3. **TiCDC**：TiKV CDC observer 从 Raft apply 提行变更，TiCDC puller 订阅、sorter 排序、sink 写入、checkpoint 续传；DDL 等表 checkpoint 追上再执行。
4. **GC safepoint**：BR/TiCDC 通过 PD service safepoint 阻止 GC 越界；TTL 与任务存活状态必须监控；任务失败/过期是恢复失败的头号原因。

关键数字速查：

| 数字 / 名称 | 含义 |
|---|---|
| 4 / 256 | BR 备份并发默认 / 最大（每 TiKV 节点） |
| 128 | BR 恢复并发默认 |
| 300s / 4320s | BR GC safepoint TTL（普通 / checkpoint 模式） |
| 1800s / 86400s | 日志备份 start / pause 的 safepoint TTL |
| 3min / 5s | 日志备份 max flush interval / tick 间隔 |
| 1s / 64MB | TiCDC redo 默认 flush / 单文件上限 |
| at-least-once | TiCDC 默认投递语义 |
| checkpointTs - 1 | TiCDC 为 upstream 注册的 GC safepoint 上界 |

下一篇：**T9 · 运维、监控与性能调优**——把 TiDB / TiKV / PD / TiFlash 的观测面、慢日志、TopSQL、火焰图与排障决策树串起来。

---

*来源与核验：源码引用自 TiDB v8.5.8（commit 8b857ef）、TiKV v8.5.8（commit a1fdd6a）、TiFlow v8.5.8（commit b4d3c9a）。关键文件：br/pkg/task/{backup.go,restore.go,stream.go}、br/pkg/backup/client.go、br/pkg/utils/safe_point.go、br/pkg/metautil/metafile.go、br/pkg/streamhelper/advancer.go、br/pkg/restore/snap_client/、components/backup-stream/src/{endpoint.rs,router.rs}、components/cdc/src/delegate.rs、cdc/owner/owner.go、cdc/puller/multiplexing_puller.go、cdc/redo/doc.go、cdc/owner/ddl_manager.go、cdc/puller/ddl_puller.go。默认值取自源码常量/flag（backup concurrency=4、max=256、restore concurrency=128、checksum=true、compression=zstd、ratelimit=0、use-checkpoint=true、use-backupmeta-v2=true、BR GC TTL=300s/4320s、MetaFileSize=128MiB、StreamStartSafePointTTL=1800、StreamPauseSafePointTTL=86400、backup-stream max_flush_interval=3min & tick=5s、redo flush=1000ms & max 64MB、TiCDC GC=min checkpointTs - 1 等）；快照/恢复/日志/CDC 流程分别取自 RunBackup、RunRestore、backup-stream 与 CDC/owner/puller 源码。*
