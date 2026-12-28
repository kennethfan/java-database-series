# TiDB 源码深挖 ⑦/10 · DDL 与 Online Schema Change：加索引为什么不锁表？

**在 TiDB 里给一张上亿行的表执行 ALTER TABLE users ADD INDEX idx_name(name)：这条 SQL 会变成一个 DDL job，交给集群里某一个 TiDB 节点的 DDL owner 去推进；其他 TiDB 节点继续接读写，写入先在新旧索引之间按“状态”维护，历史数据由后台回填（backfill），最后索引从不可见变成 public。整个过程不是靠外部工具（gh-ost / pt-osc）做影子表，而是靠三件事：**job 状态机、索引状态机、schema 版本同步**。这一篇把 add index 的全流程、schema lease、owner 故障接管和 8.5 的 fast reorg / dist task 讲清楚。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 TiDB 子系列第七篇。前面讲了 TiKV（T2）、事务（T3）、优化器（T4）、PD（T5）、TiFlash（T6）；这一篇讲 **DDL 与 Online Schema Change**：一个 DDL 如何被调度、如何改 schema、如何在线回填、如何保证所有 TiDB 节点的 schema 一致，以及 owner 挂了会怎样。
>
> **源码版本**：TiDB v8.5.8（commit 8b857ef）。关键文件：pkg/ddl/{job_scheduler.go,job_submitter.go,job_worker.go,job_scheduler.go,owner_mgr.go,dist_owner.go,index.go,backfilling.go,backfilling_dist_scheduler.go,backfilling_dist_executor.go,multi_schema_change.go,table_lock.go,constant.go,schema_version.go,schemaver/syncer.go}、pkg/meta/model/{job.go,table.go,index.go,column.go}、pkg/owner/manager.go、pkg/domain/{domain.go,schema_validator.go}、pkg/sessionctx/variable/{tidb_vars.go,sysvar.go}、pkg/config/config.go。

---

## 一、先说人话：DDL 是“一个 job + 一个状态机 + 一次版本扩散”

TiDB 的 DDL 和 MySQL 有一个根本差别：MySQL 的 DDL 在一个实例上完成；TiDB 有多个 TiDB 节点，表结构（schema）是全局共享的。为了在“多个节点、在线数据、可能失败”的情况下安全地改表结构，TiDB 这样建模：

1. **DDL 是一个 job**：SQL 被执行器构造成 model.Job（类型、参数、目标 schema/table、状态等），交给 DDL 框架排队；**任意 TiDB 都能提交 job，但 job 的状态推进/调度只有 DDL owner 执行（dist task 的回填子任务可分到其他 TiDB 节点）**。
2. **DDL 是一个状态机**：一个 ADD INDEX 不会一步完成，而是按 schema 状态推进：none → delete-only → write-only → write-reorg → public。每一步只做一件事，并且在切换前等所有 TiDB 节点的 schema 版本同步。
3. **schema 版本是同步屏障**：owner 改完 meta 后，把全局 schema 版本推进并等待所有活跃 TiDB 跟上；各 TiDB 节点通过本地 domain 缓存对应版本的 schema。**版本没对齐，下一步不开始。**
4. **回填是单独的后台工作**：历史数据需要写入新索引；回填按范围/批次执行，有 checkpoint、可重试、可换 owner 继续。

![DDL 的生命周期](07-DDL与在线Schema变更-figs/fig1-ddl-lifecycle.png)

把这三件事串起来，就理解了为什么 ADD INDEX 不锁整张表：读始终按旧 schema 读，写入按当前状态维护索引，历史数据后台补；只有最后切 public 前要过一次 schema 版本同步。

---

## 二、背景与误区

### 2.1 为什么“分布式 DDL”难

单机 MySQL 改表结构只需要“本地元数据 + 表锁/online DDL 算法”。TiDB 需要处理：

- 多个 TiDB 节点各自的 schema 缓存：如何保证某个节点不会用旧 schema 解释新数据？
- 在线写入与回填并存：写入要在新索引存在之前/之后都正确处理，回填要与写入不重不漏；
- 失败与切换：DDL 可能跑几小时，owner 可能换、TiDB 可能重启、机器可能宕机；
- 并发的 DDL：不同表可以并行，同一张表上的变更要互斥或有序；
- 与事务、MVCC 的交互：schema 变更与旧事务的可见性、统计信息、TiFlash 副本同步等。

TiDB 的答案不是“全局表锁”，而是**状态机 + 版本同步 + 异步回填**。代价是机制复杂、DDL 可能等待（等版本同步、等回填、等长事务/metadata lock），但换来的是业务写入不被整表阻塞。

### 2.2 为什么不用 gh-ost / pt-osc

gh-ost / pt-osc 这类工具的经典思路是：建影子表 → 触发器/binlog 复制增量 → 回填 → rename 切换。它们解决的是 MySQL 在线 DDL 的限制。

TiDB 的 schema 变更本身是分布式的，不能靠“单机 rename 影子表”完成；而且 TiDB 的每个 Region 数据都要按新 schema 重新解释/重组，需要帧级的状态机与 schema 版本协调。TiDB 把在线变更做进了 DDL 框架：加索引/改列类型/重组分区等 DDL 内建回填与状态转换，不需要外部工具维护影子表和触发器。但这不意味着 DDL 免费：回填仍消耗大量 IO/CPU/网络，业务侧仍要评估大表 DDL 的影响。

### 2.3 schema lease 与 metadata lock

- **schema lease**（默认 45s，DefSchemaLease）：每个 TiDB 节点缓存 schema 有“租约”；domain 会在 lease 内刷新 schema 并更新版本；schemaValidator 记录 latestSchemaExpire。版本同步 + lease 保证“节点不会无限期使用过期 schema”。
- **metadata lock（MDL）**：8.5 源码默认开启（DefTiDBEnableMDL=true），用于协调 DDL 与仍在使用旧 schema 的事务；长事务可能让 DDL 在状态切换点等待。它和“表锁”不是一回事：LOCK TABLES 是显式的表锁 DDL（pkg/ddl/table_lock.go 的 ActionLockTable 之类），而 online DDL 靠的是状态机与版本同步。

### 2.4 五个常见误区

1. **“DDL 会锁整张表，期间不能读写”**：不准确。TiDB 的 online DDL 期间写入继续（按状态维护），普通读继续走旧 schema；但会有短暂的 schema 版本切换等待、回填负载，以及 MDL/长事务导致的等待。
2. **“任何 TiDB 节点都能执行 DDL”**：不是。任何节点可以提交 DDL/构造 job，但只有一个 DDL **owner** 推进 job 的状态机（调度器与状态推进都在 owner 进程里；分布式回填的子任务可由 dist task 分到其他 TiDB 节点）。
3. **“owner 挂了 DDL 就丢了”**：不丢。job 在 mysql.tidb_ddl_job 里持久化，owner 是 etcd 选出来的；owner 挂了，租约过期后新 owner 会接管、重载 schema 并从 job 当前状态/checkpoint 继续。
4. **“schema 版本只是个数字，出错重来就行”**：schema 版本是全局同步屏障；owner 必须等所有 TiDB 节点同步到新版本才能继续下一步，否则会出现“新节点按新 schema、旧节点按旧 schema”的不一致。
5. **“fast reorg / ingest 一定比 txn 回填快”**：不一定。ingest 依赖 Lightning 环境、磁盘/S3 与 SST 导入开销；不满足条件会退回 txn-merge 或 txn 回填。默认开启不代表所有 DDL 都走同一条路径。

---

## 三、核心数据结构

### 3.1 Job、job 状态与 schema 状态

pkg/meta/model/job.go 的 Job 是 DDL 的核心结构：ID、Type（ActionAddIndex / ActionDropIndex / ActionCreateTable / ActionTruncateTable 等）、State、SchemaID、TableID、SchemaState、SchemaVersion、Query、Args、ReorgMeta、MultiSchemaInfo 等。

**Job 状态**（JobState）：none、running、rollingback、rollback done、done、cancelled、synced、cancelling、queueing、paused、pausing。其中 synced 表示 job 已经完成且 schema 同步到所有节点；tidb_ddl_job 表里保留进行中的 job，完成的进入 tidb_ddl_history。

**Schema 状态**（SchemaState）：none、delete-only、write-only、write-reorg、public。它们描述“这个索引/列现在对读写可见到什么程度”：

- none：尚未创建；
- delete-only：只允许删除相关项；
- write-only：写操作维护它，但读不使用它；
- write-reorg：回填历史数据中，写也继续维护它；
- public：读写都可以使用，优化器可见。

ReorgMeta 记录回填相关选项，如 ReorgTp（回填方式）、IsFastReorg、IsDistReorg、UseCloudStorage、BackfillState、AnalyzeState、ResourceGroupName 等；MultiSchemaInfo 用于一次变更多个 schema 对象（例如一条 ALTER TABLE ... ADD INDEX a, ADD INDEX b）。

### 3.2 job 的持久化与队列

pkg/ddl/constant.go 定义了三张系统表：

- mysql.tidb_ddl_job：待执行/执行中的 DDL job；
- mysql.tidb_ddl_history：已完成的 job 历史；
- mysql.tidb_ddl_reorg：reorg 回填的 checkpoint（供恢复）。

job_submitter.go 的 JobSubmitter 负责把 DDL job 批量写入这些表/队列并分配 ID；默认写入 tidb_ddl_job（DDLForce2Queue 默认 false），并通过 etcd 通知 owner；owner 进程内也有本地通知通道。8.5 还支持 fast-create-table：批量 CREATE TABLE 会被合并成一次批量建表（tidb_enable_fast_create_table 默认 true）。

### 3.3 owner 与调度器

- **owner 选举**：pkg/owner/manager.go 用 etcd 的 session + election 竞选主节点；默认 session TTL 60s（ManagerSessionTTL=60）。DDL owner 的 key 是 DDL（pkg/ddl/owner_mgr.go 的 DDLOwnerKey）。
- **jobScheduler**：只在 owner 上运行；轮询 mysql.tidb_ddl_job，把 job 按类型（普通 DDL vs reorg DDL）分配给不同 worker 池。
- **runningJobs**：记录正在运行 job 涉及的 schema/table（InvolvingSchemaInfo），判断冲突：独占（exclusive）对象不能同时被两个 job 操作，共享对象可以并发。pkg/ddl/ddl_running_jobs.go。
- **worker 池**：普通 DDL worker 池 + reorg worker 池（ddl_workerpool.go）；回填 worker 并发由 tidb_ddl_reorg_worker_cnt（默认 4）等控制。

### 3.4 schema 版本与 lease

- pkg/ddl/schemaver/syncer.go 定义 Syncer 接口：OwnerUpdateGlobalVersion、WaitVersionSynced 等；etcdSyncer 用 etcd 路径保存全局 schema 版本（DDLGlobalSchemaVersion）与各 TiDB 节点的版本（DDLAllSchemaVersions）。
- pkg/domain/domain.go 的 domain 负责本节点 schema 的加载与刷新；schemaValidator 维护本节点的 schemaVersion 与 latestSchemaExpire，在 lease 内保证 schema 有效。
- pkg/ddl/schema_version.go 的 updateSchemaVersion 为 job 生成 SchemaDiff 并推进版本；waitVersionSynced 调 WaitVersionSynced 等所有节点追上。

### 3.5 在线回填的三种方式

pkg/ddl/index.go 的 pickBackfillType 决定回填路径：

- **ReorgTypeTxn**：tidb_ddl_enable_fast_reorg 关闭时的普通事务回填（tidb_ddl_reorg_worker_cnt=4、batch=256）；
- **ReorgTypeTxnMerge**：fast reorg 开启、但 Lightning 环境不可用时的 txn-merge 回填路径；
- **ReorgTypeIngest**：fast reorg 开启且 Lightning ingest 可用时，用 Lightning 生成 SST 并 ingest 到 TiKV（支持本地临时目录，或分布式模式下的 S3 等云存储；tidb_ddl_reorg_max_write_speed 默认 0 表示不限速）。

默认值（v8.5.8）：tidb_ddl_enable_fast_reorg=true、tidb_enable_dist_task=true、tidb_max_dist_task_nodes=-1（不限制）、tidb_ddl_reorg_worker_cnt=4、tidb_ddl_reorg_batch_size=256（范围 32~10240）、tidb_ddl_reorg_priority=PRIORITY_LOW。

### 3.6 表锁与 metadata lock

- pkg/ddl/table_lock.go 处理 LOCK TABLES 的 DDL job（表锁状态、锁信息）；这是显式业务表锁，不是 online DDL 的基础设施。
- tidb_enable_metadata_lock 默认 true（DefTiDBEnableMDL）；它协调 DDL 与旧 schema 事务。源码 delayForAsyncCommit 说明：如果 MDL 未开启，DDL 在可能影响 async commit 一致性时需要等待 SafeWindow + AllowedClockDrift 的安全窗口；开启 MDL 时，靠 schema 版本/锁的协调避免这一窗口。

---

## 四、关键流程

### 4.1 提交：从 SQL 到 tidb_ddl_job

pkg/executor/ddl.go 的 DDL 执行器把语句转成 job（类型、参数、目标表/schema），调用 DDL 接口提交；JobSubmitter.submitLoop 把多个 job 合并成批，默认写入 mysql.tidb_ddl_job：

```go
// pkg/ddl/job_submitter.go（TiDB v8.5.8，节选）
func (s *JobSubmitter) addBatchDDLJobs(jobWs []*JobWrapper) {
    ...
    toTable := !variable.DDLForce2Queue.Load()
    fastCreate := variable.EnableFastCreateTable.Load()
    if toTable {
        if fastCreate {
            newWs, err = mergeCreateTableJobs(jobWs)
            ...
        }
        err = s.addBatchDDLJobs2Table(jobWs)
    } else {
        err = s.addBatchDDLJobs2Queue(jobWs)
    }
    ...
    for _, jobW := range jobWs {
        jobW.NotifyResult(err)
        ...
    }
    ...
    s.notifyNewJobSubmitted()
    ...
}
```

提交后：

- 如果提交者就是 owner，走本地通知通道；否则通过 etcd 通知 owner（notifyNewJobByEtcd）；
- 提交 DDL 的会话等待 job 结果（轮询/被通知），但**其他会话继续读写**；
- job 的 State 初始为 queueing/running，直到 owner 的 worker 把它推进到完成/回滚。

### 4.2 owner 调度：读表、判冲突、选 worker

owner 的 jobScheduler.schedule 监听通知/定时 tick，然后 loadAndDeliverJobs：

```go
// pkg/ddl/job_scheduler.go（TiDB v8.5.8，节选）
func (s *jobScheduler) loadAndDeliverJobs(se *sess.Session) error {
    ...
    const getJobSQL = `select reorg, job_meta from mysql.tidb_ddl_job ` +
        `where job_id >= %d %s order by job_id`
    ...
    rows, err := se.Execute(context.Background(), sql, "load_ddl_jobs")
    ...
    for _, row := range rows {
        reorgJob := row.GetInt64(0) == 1
        targetPool := s.generalDDLWorkerPool
        if reorgJob {
            targetPool = s.reorgWorkerPool
        }
        jobBinary := row.GetBytes(1)
        job := model.Job{}
        err = job.Decode(jobBinary)
        ...
        involving := job.GetInvolvingSchemaInfo()
        ...
        if !s.runningJobs.checkRunnable(job.ID, involving) {
            s.runningJobs.addPending(involving)
            continue
        }
        wk, err := targetPool.get()
        ...
        s.deliveryJob(wk, targetPool, model.NewJobW(&job, jobBinary))
    }
    return nil
}
```

要点：

- job 表按 job_id 顺序读取，跳过分给同一 worker 的 pending job；
- **冲突判断**基于 InvolvingSchemaInfo：同一张表/同一 DB 的互斥操作不能并行，不同表可并行；
- reorg job 进 reorg worker 池，普通 DDL 进 general 池；
- deliveryJob 把 job 交给 worker 异步执行；worker 每跑完一步会更新 tidb_ddl_job 里的 job_meta 和 schema 版本，错误则按状态机回滚/重试。

### 4.3 ADD INDEX 的状态机：从不可见到 public

onCreateIndex（pkg/ddl/index.go）是 add index 的核心状态机：

```go
// pkg/ddl/index.go（TiDB v8.5.8，节选）
switch allIndexInfos[0].State {
case model.StateNone:
    // none -> delete only
    ...
    for _, indexInfo := range allIndexInfos {
        indexInfo.State = model.StateDeleteOnly
    }
    ...
    job.SchemaState = model.StateDeleteOnly
case model.StateDeleteOnly:
    // delete only -> write only
    for _, indexInfo := range allIndexInfos {
        indexInfo.State = model.StateWriteOnly
    }
    ...
    job.SchemaState = model.StateWriteOnly
case model.StateWriteOnly:
    // write only -> reorganization
    for _, indexInfo := range allIndexInfos {
        indexInfo.State = model.StateWriteReorganization
    }
    ...
    job.SnapshotVer = 0
    job.SchemaState = model.StateWriteReorganization
case model.StateWriteReorganization:
    // reorganization -> public
    done, ver, err = doReorgWorkForCreateIndex(w, jobCtx, job, tbl, allIndexInfos)
    if !done {
        return ver, err
    }
    ...
    for _, indexInfo := range allIndexInfos {
        indexInfo.State = model.StatePublic
    }
    ...
    job.FinishTableJob(model.JobStateDone, model.StatePublic, ver, tblInfo)
}
```

每个状态对读写意味着什么？

| 状态 | 写入行为 | 读取行为 | 说明 |
|---|---|---|---|
| delete-only | 只处理删除（清理可能存在的旧项） | 不使用新索引 | 新索引尚未被查询看到；生命周期的起点 |
| write-only | INSERT/UPDATE/DELETE 维护新索引 | 仍不走新索引 | 增量写入开始维护索引，历史数据尚未回填 |
| write-reorg | 写入继续维护；后台回填历史数据 | 仍不走新索引 | 回填进行中；SnapshotVer 记录回填快照 |
| public | 正常读写 | 优化器可以使用 | 回填完成 + 版本同步后，索引正式可用 |

注意：**delete-only 也有其作用**——在状态切换的边界，确保对索引的删除/旧项处理不会遗漏；它不是“新索引已经对外可用”。索引在 public 之前一直对优化器不可见，所以读取不会用到一个尚未回填完的索引。

状态每次切换都要 updateSchemaVersion 并等待所有 TiDB 同步（见 4.5）。最后，若满足条件，TiDB 可能对新索引触发 ANALYZE（ReorgMeta.AnalyzeState 的 Running → Done/Skipped），让优化器拿到统计信息后，再进入 public。

![ADD INDEX 的状态机](07-DDL与在线Schema变更-figs/fig2-add-index-states.png)

### 4.4 回填：txn、txn-merge 还是 ingest

doReorgWorkForCreateIndex 调用 pickBackfillType 选择路径：

```go
// pkg/ddl/index.go（TiDB v8.5.8，节选）
func pickBackfillType(job *model.Job) (model.ReorgType, error) {
    if job.ReorgMeta.ReorgTp != model.ReorgTypeNone {
        return job.ReorgMeta.ReorgTp, nil
    }
    if !job.ReorgMeta.IsFastReorg {
        job.ReorgMeta.ReorgTp = model.ReorgTypeTxn
        return model.ReorgTypeTxn, nil
    }
    if ingest.LitInitialized {
        if job.ReorgMeta.UseCloudStorage {
            job.ReorgMeta.ReorgTp = model.ReorgTypeIngest
            return model.ReorgTypeIngest, nil
        }
        if err := ingest.LitDiskRoot.PreCheckUsage(); err != nil {
            return model.ReorgTypeNone, err
        }
        job.ReorgMeta.ReorgTp = model.ReorgTypeIngest
        return model.ReorgTypeIngest, nil
    }
    job.ReorgMeta.ReorgTp = model.ReorgTypeTxnMerge
    return model.ReorgTypeTxnMerge, nil
}
```

- **txn 回填**：按 Region/主键范围切分任务，reorg worker 池并发执行（默认 4 个 worker）；每个范围再按 batch（默认 256 行）用内部事务回填。pkg/ddl/backfilling.go 的开头注释画得很清楚：worker master 分范围、worker 分 batch、每批一个 KV 事务。
- **txn-merge**：fast reorg 的 txn 路径，使用临时索引/合并流程，适合 Lightning 不可用时。
- **ingest**：fast reorg 的 Lightning 路径：生成 SST 文件后 ingest 到 TiKV（本地目录或 CloudStorageURI 指向的对象存储），速度受磁盘/S3 与导入并发影响。分布式模式（tidb_enable_dist_task=true）把回填任务拆到多个 TiDB 节点（pkg/disttask、backfilling_dist_scheduler.go、backfilling_dist_executor.go）。
- **恢复**：回填 checkpoint 记录在 mysql.tidb_ddl_reorg / job 的 ReorgMeta / BackfillState；owner 切换或 TiDB 重启后可以从检查点继续，而不是从头扫表。

![回填：txn / ingest / 分布式任务](07-DDL与在线Schema变更-figs/fig3-backfill.png)

### 4.5 schema 版本扩散与 lease：为什么必须等

owner 每次推进 job 状态，都会 updateSchemaVersion（递增 schema 版本，设置 SchemaDiff），并通过 WaitVersionSynced 等待所有 TiDB 的本地版本跟上：

```go
// pkg/ddl/schema_version.go（TiDB v8.5.8，节选）
func waitVersionSynced(
    ctx context.Context,
    jobCtx *jobContext,
    job *model.Job,
    latestSchemaVersion int64,
) (err error) {
    ...
    // WaitVersionSynced returns only when all TiDB schemas are synced(exclude the isolated TiDB).
    err = jobCtx.schemaVerSyncer.WaitVersionSynced(ctx, job.ID, latestSchemaVersion)
    if err != nil {
        ...
        return err
    }
    ...
    return nil
}
```

各 TiDB 节点通过 domain 加载 schema；schemaValidator 拿到新的 schema 版本时续租：

```go
// pkg/domain/schema_validator.go（TiDB v8.5.8，节选）
func (s *schemaValidator) Update(
    leaseGrantTS uint64, oldVer, currVer int64,
    change *transaction.RelatedSchemaChange,
) {
    ...
    // Renew the lease.
    s.latestSchemaVer = currVer
    leaseGrantTime := oracle.GetTimeFromTS(leaseGrantTS)
    leaseExpire := leaseGrantTime.Add(s.lease - time.Millisecond)
    s.latestSchemaExpire = leaseExpire
    ...
    if currVer != oldVer {
        s.enqueue(currVer, change)
        ...
    }
}
```

- **schema lease 默认 45s**（pkg/config/config.go 的 DefSchemaLease）；domain 会在 lease 内刷新 schema（domain.go 按 lease/2 检查刷新）。
- **MDL / 版本同步**：owner 等所有节点到达新版本后，job 才能进入下一个 schema 状态；waitVersionSynced 的注释明确说“排除 isolated TiDB”，也就是说失联节点不会无限阻塞，但一个**活着但不刷新 schema 的节点**会让 owner 等待，导致 DDL 卡住。
- 如果某个 TiDB 的 schema lease 过期，schemaValidator.IsLeaseExpired() 会判定本地 schema 已过期，domain 需要重新加载到有效 schema 后再提供服务。这保证“不会在租约过期后继续用旧 schema 读写”。

![schema 版本扩散与 lease](07-DDL与在线Schema变更-figs/fig4-schema-version.png)

### 4.6 owner 故障与 DDL 恢复

owner 用 etcd 会话竞选/续约（pkg/owner/manager.go，默认 ManagerSessionTTL=60 秒）：

1. 正常时：owner 续约，跑 jobScheduler 的 scheduleLoop，从 mysql.tidb_ddl_job 读 job 并执行；
2. owner 崩溃/失联：etcd 会话 TTL 到期，其他 TiDB 可以竞选为新 owner；新 owner 先 mustReloadSchemas，再读 job 表；
3. 恢复：job 的 SchemaState、SchemaVersion、ReorgMeta、回填 checkpoint 都在持久化存储里；新 owner 从当前状态继续/回滚。这正是“DDL job 的状态机必须幂等”的原因——某个步骤可能被重跑，但状态推进与 schema 版本检查会保证一致性；
4. 客户端：DDL 语句的会话在等待 job 完成；owner 切换期间可能超时/报错，客户端可重试；正在运行的 job 通常继续（不会因为客户端断开就自动取消）；
5. 取消：ADMIN CANCEL DDL JOBS 会把 job 标记为 cancelling，由状态机在安全点处理（某些中间状态不能立即取消，需要回滚）。

![owner 故障切换与恢复](07-DDL与在线Schema变更-figs/fig5-owner-failover.png)

### 4.7 multi-schema change 与并发 DDL

- pkg/ddl/multi_schema_change.go：一条语句里多个 schema 变更（如 ALTER TABLE t ADD INDEX a, ADD INDEX b）作为一个父 job 管理多个子 job，状态推进需整体协调（避免半套 schema 暴露）。
- 不同表上的 DDL 通过 runningJobs 的 schema 信息并行；同一张表的互斥变更会排队。
- tidb_enable_fast_create_table=true 时，并发的 CREATE TABLE 可以合并成批处理，提升建表吞吐。

### 4.8 哪些 DDL 要回填，哪些只是元数据

- **只改元数据**：如改表名、加注释、设置 TTL 等，通常更新 schema 即可，不需要扫描数据；
- **需要回填/重组**：ADD INDEX、DROP INDEX（有 delete-only/reorg 过程）、修改列类型、重组分区、部分列变更（如改变长度/类型、增加带默认值的列等，视具体路径）；
- **需要数据搬迁**：分区重组、TRUNCATE 等（action 类型不同，代价不同）。

生产上评估大表 DDL 时，要先看它属于哪类：只是改元数据，还是需要回填（txn/ingest）？有没有 ALGORITHM 可调整？当前 fast reorg/dist task 是否可用？


### 4.9 一次 ADD INDEX 在时间轴上的样子

把上面的流程按时间排开（示意）：T0 提交 SQL，job 进入 mysql.tidb_ddl_job，owner 被通知；T1 owner 校验并进入 delete-only，等 schema 版本同步；T2 进入 write-only，新的 DML 开始维护新索引，但查询仍不走它；T3 进入 write-reorg，回填历史数据（txn 或 ingest，进度看 ROW_COUNT/日志）；T4 回填完成、必要的话做新索引统计（AnalyzeState），等待版本同步后转 public；T5 job 变为 done/synced，写入历史表。每一步之间没有“整表锁”，但每一步都要等 schema 版本传播；回填耗时最长，也最受磁盘/网络/并发设置影响。


---

## 五、设计取舍

**1. 在线状态机 vs 全局表锁。** 状态机把“加索引”拆成多个可同步的小步，读写不被整表锁住，失败可恢复；代价是每一步要等 schema 版本同步、要与长事务/MDL 协调，逻辑复杂、DDL 尾延迟可能变长。TiDB 选择在线与可用性，而不是 MySQL 式的一次性 DDL。

**2. 异步 job + 单 owner vs 所有节点都执行。** 单 owner 简化了元数据修改的串行化与冲突判断，也让 schema 版本推进有唯一顺序；代价是 owner 成为 DDL 的可用性依赖——owner 挂了虽然能换主，但会有 60s 级 lease 过期/重选延迟（实际取决于 etcd 会话 TTL）。

**3. schema 版本同步 vs 各节点 final 一致。** 版本同步让所有 TiDB 在继续下一步之前看到同一份 schema，避免跨节点语义不一致；waitVersionSynced 要等所有活跃节点，节点一多/一慢，DDL 就可能被拖住。lease 45s 是刷新间隔与 stale schema 风险之间的折中。

**4. txn 回填 vs ingest 回填。** txn 回填实现直接、可用性依赖少，但按批事务写索引慢、回填期间写放大与锁冲突大；ingest 生成 SST 直接导入，速度快但依赖 Lightning 环境、临时磁盘/S3 与导入流程。默认 fast reorg + dist task 让大表 DDL 更可并行，但运维要理解回填路径、磁盘容量与失败降级（pickBackfillType 在 Lightning 不可用时会退回 txn-merge）。

**5. metadata lock 的严格性。** MDL 让 DDL 与旧 schema 事务不打架，但也可能让 DDL 等待长事务；关闭 MDL 会退化成依赖安全窗口/版本同步的旧模型，async commit 等场景要多等 SafeWindow + AllowedClockDrift。默认开启是更安全的选择，代价是 DDL 可能被长事务拖住。

**6. cancel / rollback 的复杂度。** DDL 不是随时可 kill：写入一半的索引/数据已存在，需要状态机回滚（add index 回滚等价于 drop index）。这保证了失败一致性，但也意味着“取消 DDL”可能本身需要时间。


**7. DDL 与 MVCC / 事务的边界。** DDL 不会把所有旧版本数据一次性重写：加索引是在已有 MVCC 数据之外补建索引项，改列类型等需要重组的 DDL 才涉及数据重写；schema 状态与版本决定“哪些事务按哪版 schema 解释”。MDL 与 schema lease 的作用，就是避免旧 schema 事务与新 schema 事务在同一时刻对同一行产生无法解释的结果。理解这一点，就能理解为什么 DDL 可以边写边做、为什么长事务可能挡住 DDL。


---

## 六、生产视角

**看 DDL 状态的工具**：

- ADMIN SHOW DDL JOBS / ADMIN SHOW DDL JOBS N：看 job 的 ID、类型、表、SCHEMA_STATE、STATE、ROW_COUNT、起止时间、query 等；
- ADMIN SHOW DDL JOB QUERIES <job_id>：看某 job 对应的原始 SQL；
- ADMIN CANCEL DDL JOBS <job_id>：取消（实际由状态机在安全点处理）；
- 元数据表：mysql.tidb_ddl_job（进行中）、mysql.tidb_ddl_history（历史）、mysql.tidb_ddl_reorg（回填 checkpoint）。

**监控与排查顺序**：

1. **先看 owner 是否健康**：哪个 TiDB 是 owner、是否存活、etcd/PD 是否正常、是否有频繁 owner 切换（会增加 DDL 等待）。
2. **再看 job 正在等什么**：ADMIN SHOW DDL JOBS 的 STATE/SCHEMA_STATE；若卡在 schema 版本同步，检查是否有 TiDB 节点失联/慢/版本落后（waitVersionSynced 等所有活跃节点）；若卡在 write-reorg，则看回填。
3. **回填慢**：
   - 大表、索引列多/宽、写入压力大是根本因素；
   - 看是否走 ingest（fast reorg 默认开）还是 txn/ txn-merge（Lightning 不可用/磁盘不足会退化）；
   - 看磁盘/S3 带宽、tidb_ddl_reorg_worker_cnt、tidb_ddl_reorg_batch_size、tidb_ddl_reorg_max_write_speed、dist task 节点与 tidb_max_dist_task_nodes；
   - 看是否有长事务/MDL 等待（tidb_enable_metadata_lock 相关）、TiDB 节点重启。
4. **DDL 取消/报错**：ADMIN CANCEL DDL JOBS 后观察状态到 cancelled/rollback done；有些中间状态需要回滚或不能立即取消，不要反复提交新 DDL。
5. **业务影响**：大表 DDL 的回填会消耗 CPU/磁盘/网络；ingest 还会临时占用本地目录或 S3。建议在低峰、预留磁盘、限速（如 tidb_ddl_reorg_max_write_speed 只对 Lightning local backend 生效——按文档/版本确认）并分批变更。

**大表 DDL 前置检查清单**：一、确认 job 类型是否要回填、表有多大、是否有主键/唯一键约束、索引列宽度；二、确认 fast reorg / dist task 开关、Lightning/本地磁盘或云存储、tidb_ddl_reorg_max_write_speed 限速；三、避开业务高峰、预留磁盘、确认 TiDB 节点健康（schema 同步）；四、评估是否有长事务/MDL 等待；五、准备好取消/回滚预案，提交后持续看 ADMIN SHOW DDL JOBS 的 ROW_COUNT 与 SCHEMA_STATE。

**关键默认值（TiDB v8.5.8 已核验）**：

| 项 | 默认 | 说明 |
|---|---|---|
| schema lease | 45s | DefSchemaLease |
| owner etcd session TTL | 60s | ManagerSessionTTL |
| DDL owner key | DDL | pkg/ddl/owner_mgr.go |
| tidb_ddl_enable_fast_reorg | true | 开启 Lightning 加速回填（不可用则回退） |
| tidb_enable_dist_task | true | 分布式后台任务（含回填） |
| tidb_max_dist_task_nodes | -1 | 不限制节点数 |
| tidb_ddl_reorg_worker_cnt | 4 | txn 回填 worker 数 |
| tidb_ddl_reorg_batch_size | 256 | 每批行数（32~10240） |
| tidb_ddl_reorg_priority | PRIORITY_LOW | 回填优先级 |
| tidb_ddl_reorg_max_write_speed | 0 | 不限速（Lightning 本地后端） |
| tidb_enable_metadata_lock | true | 元数据锁 |
| tidb_enable_fast_create_table | true | 批量建表优化 |
| 系统表 | tidb_ddl_job / tidb_ddl_history / tidb_ddl_reorg | job/历史/回填检查点 |

![DDL 卡住排查](07-DDL与在线Schema变更-figs/fig6-ddl-troubleshoot.png)

---

## 七、横向对比与面试映射

### 7.1 TiDB DDL vs MySQL 8.0 Online DDL vs gh-ost / pt-osc

| 维度 | MySQL 8.0 online DDL | gh-ost / pt-osc | TiDB DDL |
|---|---|---|---|
| 执行位置 | 单实例 | 外部工具 + 影子表 + 触发器/日志 | 所有 TiDB 中只有一个 owner 执行 job |
| 加索引方式 | INPLACE/COPY 算法，可能重建表 | 影子表回填 + 增量复制 + rename | 状态机：delete-only → write-only → write-reorg → public，回填历史数据 |
| schema 一致性 | 单实例元数据 | 切换时 rename；外部协调 | schema 版本 + lease + WaitVersionSynced |
| 故障恢复 | 服务重启恢复 | 工具重启/人工处理 | job 持久化 + 新 owner 接管 + checkpoint |
| 资源开销 | 单机 | 影子表双写 + 工具 | 回填负载；fast reorg/ingest 与 dist task |

一句话：TiDB 把“在线加索引”作为数据库内核的一部分，靠状态机与 schema 版本同步保证多节点一致性；gh-ost/pt-osc 是在单机 MySQL 外面搭一套影子表流程；MySQL 8.0 online DDL 则是单实例内的 inplace/copy 算法。

### 7.2 面试题

**问：TiDB 加索引为什么不用锁表？**
答：DDL 被拆成状态机：delete-only → write-only（新写入维护索引，读不用）→ write-reorg（后台回填历史数据，写入继续维护）→ public；读始终走旧 schema/旧索引，写按状态维护；每一步通过 schema 版本同步保证所有 TiDB 一致，所以不需要整表锁。

**问：DDL owner 是干什么的？挂了怎么办？**
答：只有 owner 执行 DDL job（scheduler/worker）；owner 通过 etcd 竞选与续约。挂了后 etcd session 过期（默认 60s），其他 TiDB 竞选新 owner，重载 schema 后从 mysql.tidb_ddl_job 读 job、按持久化的 schema 状态与回填 checkpoint 继续。客户端可能超时/重试，但 job 不丢。

**问：schema lease 与 schema 版本的作用？**
答：owner 改 schema 后推版本并 WaitVersionSynced 等所有活跃 TiDB 同步，保证下一步不会有节点用旧 schema 解释新数据；schema lease（默认 45s）是每个节点 schema 缓存的租约，过期必须刷新，防止永久使用过期 schema。

**问：add index 的回填有哪几种方式？**
答：txn（fast reorg 关闭，按范围/批事务）、txn-merge（fast reorg 但 Lightning 不可用）、ingest（fast reorg + Lightning，SST 导入 TiKV；本地或云存储）；默认 fast reorg ON，dist task 默认 ON 可把回填拆到多节点；失败可从 tidb_ddl_reorg/BackfillState 检查点恢复。

**问：DDL 会不会被长事务阻塞？**
答：可能。metadata lock 默认开启时，DDL 需要在状态切换点与仍在用旧 schema 的事务协调；长事务可能让 DDL 等待。排查时看 DDL job 状态、MDL/事务情况，必要时终止长事务或避开高峰。

**问：ADMIN SHOW DDL JOBS 看什么？**
答：看 job 的 STATE（running/rollingback/done 等）、SCHEMA_STATE（write-only/write-reorg/public 等）、ROW_COUNT（回填进度）、起止时间与 query；卡住时先看它在哪个阶段。

### 7.3 容易答错的点

- 说“DDL 只有 owner 能提交”——错，任何 TiDB 能提交，只有 owner 执行。
- 说“改 schema 会等所有 TiDB 节点都完成回填”——错，回填由 owner/worker 执行；等待的是 schema 版本同步。
- 说“write-only 就能读新索引”——错，write-only 只维护写，读不用；回填完且转 public 后才可读。
- 说“owner 挂了要人工恢复”——不，有 lease 与 job 持久化，新 owner 接管。
- 说“fast reorg 一定走 ingest”——不，Lightning 不可用/磁盘不足会回退 txn-merge。

---

## 八、写在最后

TiDB DDL 的核心就三件事：

1. **job 化 + 单 owner 调度**：任何 TiDB 提交 job，owner 里的 scheduler/worker 执行；job 状态持久化在 tidb_ddl_job/tidb_ddl_history，失败/切换可恢复。
2. **schema 状态机 + 版本同步**：add index 走 delete-only → write-only → write-reorg → public；每一步推进都要等所有 TiDB 的 schema 版本同步，lease 保证节点不会长期使用过期 schema。
3. **后台回填**：默认 fast reorg + dist task，优先 ingest，否则 txn-merge/txn；范围/批处理 + checkpoint 使大表 DDL 可在后台慢慢做，不锁整表。

关键数字速查：

| 数字 / 名称 | 含义 |
|---|---|
| 45s | schema lease 默认 |
| 60s | owner etcd session TTL 默认 |
| 4 / 256 | reorg worker 数 / batch size 默认（batch 范围 32~10240） |
| true / true | fast reorg 默认 / dist task 默认 |
| -1 | tidb_max_dist_task_nodes 默认（不限） |
| delete-only → write-only → write-reorg → public | ADD INDEX 的 schema 状态路径 |
| tidb_ddl_job / tidb_ddl_history / tidb_ddl_reorg | job / 历史 / 回填检查点 |
| ADMIN SHOW DDL JOBS 等 | DDL 诊断入口 |

下一篇：**T8 · 备份恢复与 CDC**——BR 如何做物理备份与 PITR、TiCDC 如何不依赖 binlog 捕获 TiKV 的每一条变更、以及两者如何和 GC safe point 配合。

---

*来源与核验：源码引用自 TiDB v8.5.8（commit 8b857ef）。关键文件：pkg/ddl/{job_scheduler.go,job_submitter.go,index.go,backfilling.go,constant.go,schema_version.go,owner_mgr.go,ddl_running_jobs.go,multi_schema_change.go,table_lock.go}、pkg/meta/model/job.go、pkg/owner/manager.go、pkg/domain/{domain.go,schema_validator.go}、pkg/config/config.go、pkg/sessionctx/variable/{tidb_vars.go,sysvar.go}、pkg/ddl/schemaver/syncer.go、pkg/executor/ddl.go。默认值取自源码常量/配置（DefSchemaLease=45s、ManagerSessionTTL=60s、DefTiDBDDLReorgWorkerCount=4、DefTiDBDDLReorgBatchSize=256、DefTiDBEnableFastReorg=true、DefTiDBEnableDistTask=true、DefTiDBMaxDistTaskNodes=-1、DefTiDBEnableMDL=true、DefTiDBEnableFastCreateTable=true 等）；add index 状态机取自 pkg/ddl/index.go 的 onCreateIndex（8.5 起始状态为 StateDeleteOnly）；回填方式取自 pickBackfillType。*
