# TiDB 源码深挖 ⑩/10 · MySQL 兼容与迁移：哪些“一样”其实不一样？

**TiDB 的卖点之一是“兼容 MySQL”：MySQL 客户端能连、Go 的 database/sql 能连、绝大多数 SQL 能跑、工具链也认识它。但“兼容协议和语法”不等于“每个行为的语义都一样”。TiDB 是分布式数据库：事务隔离用快照隔离实现 RR、没有 gap lock；自增 ID 只在单 TiDB 内连续、跨节点取号会跳号；DDL 全在线但有自己的限制；存储过程、触发器、事件、UDF 等对象不支持；视图只读、临时表放在内存里；外键在 8.5 GA 但有类型/索引/分区限制；字符集、排序规则、lower_case_table_names、SQL mode 的默认值也和 MySQL 有差别。迁移时把“能跑”当成“等价”，往往在切流后才暴露问题。这一篇是 TiDB 子系列的收官：把兼容边界、迁移工具链（DM / Dumpling + Lightning / BR）、切换与回滚讲清楚。**

> **系列说明**
>
> 「Java 常用数据库源码深挖」之 TiDB 子系列第十篇（收官）。前面九篇讲了整体架构、TiKV、事务、优化器、PD、TiFlash、DDL、备份/CDC、运维监控；这一篇讲 **MySQL 兼容与迁移**：协议/语法兼容、行为差异、DM 全量+增量、Dumpling + Lightning 逻辑导入、BR/TiCDC 的边界、切流与回滚，以及最后一张选型对比。
>
> **源码版本**：TiDB v8.5.8（commit 8b857ef）、TiKV v8.5.8（commit a1fdd6a）、TiFlow（DM/TiCDC）v8.5.8（commit b4d3c9a）。关键文件：TiDB 的 pkg/server/{conn.go,server.go,driver_tidb.go}、pkg/parser/{parser.y,yy_parser.go,parser.go}、pkg/types/、pkg/sessiontxn/isolation/{repeatable_read.go,readcommitted.go}、pkg/meta/{autoid/autoid.go,model/table.go}、pkg/ddl/foreign_key.go、pkg/sessionctx/variable/{sysvar.go,tidb_vars.go}、dumpling/export/、lightning/pkg/importer/；TiFlow 的 dm/{master,worker,loader,syncer,relay,checker,config,shardddl}/、sync_diff_inspector/。官方兼容清单以 v8.5 mysql-compatibility 文档为准逐条核对。

---

## 一、先说人话：兼容边界与迁移工具

### 1.1 兼容的层次

“兼容 MySQL”可以拆成四层看：

1. **协议兼容**：TiDB 用 MySQL 协议（握手、COM_QUERY、COM_STMT_PREPARE/EXECUTE 等）与客户端通信；MySQL CLI、JDBC、Go go-sql-driver/mysql、常见 GUI 可以连接，不需要改驱动。
2. **语法兼容**：TiDB 自研 parser（MySQL 语法 + TiDB 扩展），大部分 MySQL DDL/DML 能解析执行；但有一部分语法/对象不支持，SHOW BUILTINS 可以查函数支持列表。
3. **语义兼容**：分布式实现让事务隔离、锁、自增、DDL、系统变量默认值等与 MySQL 有差异；“SQL 能跑”不代表“结果/性能/并发行为一致”。
4. **生态工具兼容**：MySQL 生态工具多可连接；但 TiDB 不实现 MySQL replication protocol（binlog 复制协议），迁移与复制由 **DM / Dumpling / Lightning / BR / TiCDC** 承担。

![MySQL 兼容地图](10-MySQL兼容与迁移-figs/fig1-compat-map.png)

### 1.2 迁移工具怎么选

- **DM（TiDB Data Migration）**：MySQL/MariaDB/Aurora MySQL → TiDB 的在线迁移平台，支持全量 + 增量、分库分表合并、shard DDL 协调、relay log、checker；适合“要求少停机、持续同步”的迁移。
- **Dumpling + Lightning**：逻辑导出 + 导入；Dumpling 导 SQL/CSV，Lightning 导入（local 物理导入快但要求目标表为空、导入期间服务受限；tidb 逻辑导入慢但可正常服务、目标可已有数据）；适合离线/一次性导入。
- **BR**：TiDB 专用物理备份/恢复（快照 + 日志备份 PITR，见 T8），不能直接读 MySQL；用于 TiDB → TiDB。
- **TiCDC**：TiDB → 下游的持续变更流（MySQL/Kafka/对象存储等，见 T8）；方向是“从 TiDB 流出”，不是“MySQL 迁入 TiDB”的工具。
- **TiCDC / DM 配合**：割接前后若需要双写/回灌/回滚，要单独设计方向与数据一致性策略；DM 还有反向工具 sync-diff-inspector 做校验，DM 的 shard DDL 处理多库合并。

**一句话**：从 MySQL 到 TiDB，优先考虑 DM（要在线增量）；离线小批量用 Dumpling+Lightning；TiDB 到 TiDB 用 BR；TiDB 往下游持续同步用 TiCDC。

---

## 二、背景与误区

### 2.1 为什么不能照搬 MySQL 的“常识”

TiDB 的 SQL 层是无状态的，计算和存储分离；表数据按 Region 分片、副本由 Raft 复制、事务由 MVCC + 2PC 实现（T2/T3）。这带来几件事：

- **隔离级别**：TiDB 的 RR 按快照隔离（SI）实现；MySQL InnoDB 的 RR 还靠 next-key lock 防幻读/部分写偏差。TiDB 没有 gap lock，SELECT ... FOR UPDATE 的范围锁不会阻止范围里插入新行（文档明确给出示例）。
- **自增 ID**：为了多 TiDB 节点取号不冲突，TiDB 用全局 allocator + 缓存；跨节点取号会跳号、也不保证按提交顺序连续。它只保证唯一，不保证“连续/单调提交顺序”。
- **DDL**：TiDB 的 DDL 全部在线（T7 的状态机），不是 MySQL 的“锁表改结构”；ALGORITHM=INSTANT/INPLACE/COPY 在 TiDB 里只是断言，不会改变算法；部分类型变更和分区操作受限。
- **对象**：存储过程/函数、触发器、事件、UDF、FULLTEXT/SPATIAL 等不支持；视图支持但不可更新；临时表是 TiDB 内存中的本地临时表/全局临时表扩展。

### 2.2 五个常见误区

1. **“能连上、SQL 能跑就是兼容”**：不够。事务语义、唯一键在排序规则上的行为、自增、DDL、对象支持、默认变量都要验证。
2. **“TiDB RR 等于 MySQL RR”**：不等价。TiDB RR 是 SI，允许写偏差（write skew）和部分“宽幻影”，没有 gap lock；对并发写有强依赖的业务应评估 RC 或业务层约束。
3. **“自增 ID 和 MySQL 一样连续”**：不。TiDB 自增全局唯一，但在多 TiDB 节点、缓存/重启/显式插入后都可能跳号；AUTO_RANDOM 是为打散写热点设计的，ID 本身随机分布。
4. **“视图/存储过程/触发器迁移完就能直接用”**：不支持的对象只能改造；视图不可更新，写入要落到基表或改写；触发器/存储过程的逻辑要迁到应用层或中间层。
5. **“DM 全量+增量肯定没问题”**：受上游 binlog 格式（需 ROW）、DDL 兼容性、视图/对象限制、大事务、字符集、外键等约束；DM 的 precheck 和一致性校验不能省。

---

## 三、核心结构与兼容边界

### 3.1 协议与解析

- **协议入口**：pkg/server/conn.go 的 clientConn 负责握手、认证、命令分发；dispatch 根据 cmd 处理 COM_QUERY、COM_STMT_PREPARE、COM_STMT_EXECUTE 等；pkg/server/driver_tidb.go 把 session 接到 SQL 引擎。
- **Parser**：pkg/parser 是 TiDB 自研的 MySQL 兼容解析器；yy_parser.go 的 Parse/ParseOneStmt 接收 SQL、charset、collation，产出 AST；parser.y 是语法定义。TiDB 在 MySQL 语法基础上增加 TiDB 扩展（如 AUTO_RANDOM、SHARD_ROW_ID_BITS、TIFLASH REPLICA 等）。
- **时区/字符集**：解析与执行会用到 session 的 charset/collation/time_zone；TiDB 默认字符集 utf8mb4、默认排序规则 utf8mb4_bin，而 MySQL 8.x 默认是 utf8mb4_0900_ai_ci；排序规则不同会影响唯一键冲突、大小写比较与索引使用。

```go
// pkg/server/conn.go（TiDB v8.5.8，节选）
switch cmd {
case mysql.ComQuit:
    return io.EOF
case mysql.ComInitDB:
    node, err := cc.useDB(ctx, dataStr)
    ...
    return cc.writeOK(ctx)
case mysql.ComQuery: // Most frequently used command.
    ...
    return cc.handleQuery(ctx, dataStr)
case mysql.ComStmtPrepare:
    ...
    return cc.HandleStmtPrepare(ctx, dataStr)
case mysql.ComStmtExecute:
    return cc.handleStmtExecute(ctx, data)
case mysql.ComStmtClose:
    return cc.handleStmtClose(data)
...
}
```

```go
// pkg/parser/yy_parser.go（TiDB v8.5.8，节选）
func (parser *Parser) Parse(
    sql, charset, collation string,
) (stmt []ast.StmtNode, warns []error, err error) {
    return parser.ParseSQL(sql,
        CharsetConnection(charset), CollationConnection(collation))
}

func (parser *Parser) ParseOneStmt(sql, charset, collation string) (ast.StmtNode, error) {
    stmts, _, err := parser.ParseSQL(sql, CharsetConnection(charset), CollationConnection(collation))
    if err != nil {
        return nil, errors.Trace(err)
    }
    if len(stmts) != 1 {
        return nil, ErrSyntax
    }
    ast.SetFlag(stmts[0])
    return stmts[0], nil
}
```

### 3.2 事务模式与隔离级别

- **默认事务模式**：pessimistic（tidb_txn_mode 默认 pessimistic，pkg/sessionctx/variable/tidb_vars.go 的 DefTiDBTxnMode = PessimisticTxnMode）；新集群默认悲观（文档说明 v3.0.8 起新集群默认悲观，老集群升级不改变）。
- **默认隔离级别**：REPEATABLE-READ（transaction_isolation 默认 REPEATABLE-READ）；实现是快照隔离（SI），与 MySQL RR 有差异：
  - 快照读：读事务开始前已提交的数据版本（读 start_ts 快照）；
  - 当前读：UPDATE/DELETE/INSERT/SELECT FOR UPDATE 读最新提交版本并加锁；
  - **无 gap lock**：范围 FOR UPDATE 不阻止范围内的插入，可能出现幻影/写偏差；
  - **RC 只在悲观模式生效**：乐观模式下设置 READ-COMMITTED 不生效（文档明确说明）；
  - **当前读不是可重复读**：SELECT FOR UPDATE 读最新版本，TiDB 文档把它列为与 InnoDB 的差异之一。

```go
// pkg/sessiontxn/isolation/repeatable_read.go（TiDB v8.5.8，节选）
func (p *PessimisticRRTxnContextProvider) getForUpdateTs() (ts uint64, err error) {
    if p.forUpdateTS != 0 {
        return p.forUpdateTS, nil
    }
    var txn kv.Transaction
    if txn, err = p.ActivateTxn(); err != nil {
        return 0, err
    }
    if p.optimizeForNotFetchingLatestTS {
        p.forUpdateTS = p.sctx.GetSessionVars().TxnCtx.GetForUpdateTS()
        return p.forUpdateTS, nil
    }
    txnCtx := p.sctx.GetSessionVars().TxnCtx
    futureTS := newOracleFuture(p.ctx, p.sctx, txnCtx.TxnScope)
    if ts, err = futureTS.Wait(); err != nil {
        return 0, err
    }
    p.sctx.GetSessionVars().TxnCtx.SetForUpdateTS(ts)
    txn.SetOption(kv.SnapshotTS, ts)
    p.forUpdateTS = ts
    return
}

// Because the ForUpdateTS is used for the snapshot for reading data in DML.
// We can avoid allocating a global TSO here to speed it up by using the local TSO.
func (p *PessimisticRRTxnContextProvider) updateForUpdateTS() (err error) {
    sctx := p.sctx
    var txn kv.Transaction
    if txn, err = sctx.Txn(false); err != nil {
        return err
    }
    version, err := sctx.GetStore().CurrentVersion(sctx.GetSessionVars().TxnCtx.TxnScope)
    if err != nil {
        return err
    }
    sctx.GetSessionVars().TxnCtx.SetForUpdateTS(version.Ver)
    p.latestForUpdateTS = version.Ver
    txn.SetOption(kv.SnapshotTS, version.Ver)
    return nil
}
```

### 3.3 自增与主键

- **AUTO_INCREMENT**：全局唯一，但只在单个 TiDB 实例内连续；多 TiDB 实例、allocator 缓存、重启、回滚/失败插入都会造成跳号。**不能把“连续”当业务假设**。
- **AUTO_ID_CACHE**：表级选项，控制 auto ID 缓存；AUTO_ID_CACHE=1 时 SepAutoInc() 为真（pkg/meta/model/table.go），启用 MySQL 兼容模式（行 ID 与自增列使用独立 allocator；具体语义以 auto-increment 文档为准）。
- **AUTO_RANDOM**：用于打散单调递增主键造成的写热点；源码默认 shard bits = 5、range bits = 64（AutoRandomShardBitsDefault=5、AutoRandomRangeBitsDefault=64），shard bits 最大 15、range bits 最小 32。
- **隐藏行 ID**：没建主键/主键不是整数单列时，TiDB 用 _tidb_rowid；若无显式主键且存在自增列，_tidb_rowid 与自增列可能共享 allocator，出现 id 为 1、3、5 的“跳号”（文档示例）。
- 迁移时建议：保留主键与索引；导入时处理显式自增值，避免与 allocator 混用；大表用 AUTO_RANDOM/AUTO_ID_CACHE 评估热点和兼容性；不要依赖 ID 连续性。

```go
// pkg/meta/autoid/autoid.go（TiDB v8.5.8，节选）
const (
    // AutoRandomShardBitsDefault is the default number of shard bits.
    AutoRandomShardBitsDefault = 5
    // AutoRandomRangeBitsDefault is the default number of range bits.
    AutoRandomRangeBitsDefault = 64
    AutoRandomShardBitsMax     = 15
    AutoRandomRangeBitsMin     = 32
)

func (alloc *allocator) Alloc(
    ctx context.Context, n uint64, increment, offset int64,
) (minv, maxv int64, err error) {
    if alloc.tbID == 0 {
        return 0, 0, errInvalidTableID.GenWithStackByArgs("Invalid tableID")
    }
    if n == 0 {
        return 0, 0, nil
    }
    if alloc.allocType == AutoIncrementType || alloc.allocType == RowIDAllocType {
        if !validIncrementAndOffset(increment, offset) {
            return 0, 0, errInvalidIncrementAndOffset.GenWithStackByArgs(increment, offset)
        }
    }
    alloc.mu.Lock()
    defer alloc.mu.Unlock()
    if alloc.isUnsigned {
        return alloc.alloc4Unsigned(ctx, n, increment, offset)
    }
    return alloc.alloc4Signed(ctx, n, increment, offset)
}
```

### 3.4 DDL 的对象与限制

官方 8.5 兼容清单（mysql-compatibility）里，需要迁移前逐条核对：

- **不支持**：存储过程和函数、触发器、事件、UDF、FULLTEXT 语法与索引、SPATIAL/GIS 函数/类型/索引、ascii/latin1/binary/utf8/utf8mb4/gbk/gb18030 之外的字符集、优化器 trace、XML 函数、X-Protocol、列级权限、XA 语法、CREATE TABLE ... AS SELECT、CHECK/CHECKSUM/REPAIR/OPTIMIZE TABLE、HANDLER、CREATE TABLESPACE、降序索引、SKIP LOCKED、LATERAL 派生表执行、JOIN ON 子查询。
- **DDL 限制**：一条 ALTER TABLE 里对同一对象做多次修改不支持；一次修改多个 TiDB 特有对象（如 TIFLASH REPLICA、SHARD_ROW_ID_BITS、AUTO_ID_CACHE）不支持；某些类型变更不支持；ALGORITHM={INSTANT,INPLACE,COPY} 只做断言、不改变算法；聚簇主键 CLUSTERED 的增删不支持；索引类型 HASH|BTREE|RTREE|FULLTEXT 会被解析忽略；分区仅支持 HASH/RANGE/LIST/KEY，KEY 分区哈希算法与 MySQL 不同，SUBPARTITION/LINEAR 被忽略，部分分区操作不支持。
- **在线 DDL 的代价**：TiDB 的 DDL 是全在线的，但切流/迁移里若上游有复杂 DDL，DM 可能因 parser 不支持而报错，需要用 dmctl skip/replace；大表 DDL 也要评估回填时间（T7）。

### 3.5 字符集、排序规则与默认值

- 默认字符集：TiDB utf8mb4；MySQL 5.7 是 latin1，MySQL 8.x 是 utf8mb4。
- 默认排序规则：TiDB utf8mb4_bin（二进制比较、大小写敏感）；MySQL 5.7 utf8mb4_general_ci、MySQL 8.x utf8mb4_0900_ai_ci。**迁移后唯一键、大小写、排序/索引选择可能不同**，必须统一 collation 或在应用层归一化。
- 默认 SQL mode：TiDB 含 ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_AUTO_CREATE_USER,NO_ENGINE_SUBSTITUTION；与 MySQL 5.7 相同、与 MySQL 8.x 有差异（MySQL 8 无 NO_AUTO_CREATE_USER）。
- lower_case_table_names：TiDB 默认且仅支持 **2**；MySQL 在 Linux 默认 0、Windows 1、macOS 2。迁移时要检查表名大小写、查询里的大小写与“同名不同大小写”的对象。
- explicit_defaults_for_timestamp：TiDB 默认且仅支持 **ON**；MySQL 5.7 默认 OFF、8.x 默认 ON。
- 日期时间：TiDB 使用系统时区数据（如 tzdata）支持命名时区，不依赖导入时区表；MySQL 需要导入时区表，否则只能按系统时区/偏移。迁移含时区语义的列时要核对。
- 存储引擎：TiDB 接受 ENGINE=...，元数据按 InnoDB 处理以兼容 MySQL。

### 3.6 外键、临时表、视图

- **外键**：TiDB 从 v6.6 支持外键，**v8.5.0 GA**；foreign_key_checks 默认 ON。限制：父/子表都不能是临时表；父列和子列类型/长度/精度/字符集/排序规则一致；不能自引用；父表要有对应顺序的索引（否则报错），子表没有索引会自动建；不能建在 BLOB/TEXT、分区表、虚拟生成列上；外键引用动作 CASCADE/SET NULL/RESTRICT/NO ACTION/SET DEFAULT（SET DEFAULT 等同 RESTRICT）；STORED 生成列上的 CASCADE/SET NULL/SET DEFAULT 不支持；悲观事务里外键检查会锁父表行（默认等价 FOR UPDATE），高并发下可能锁冲突。命名生成规则也与 MySQL 不同（TiDB fk_1，MySQL table_ibfk_1）；内联 REFERENCES 会被解析但忽略。
- **临时表**：TiDB 有本地临时表（session 级，数据在 TiDB 内存，tidb_tmp_table_max_size 默认 64MB）和全局临时表（TiDB 扩展，事务级数据）；本地临时表不支持 ALTER TABLE、分区、外键、视图、AUTO_RANDOM、TiFlash 副本、stale read 等；**本地临时表不会被迁移工具导出/备份/复制**；全局临时表导出定义但不导数据。连接池场景下本地临时表可能因为连接复用/切换而不可见，要评估。
- **视图**：支持创建/查询，但**不可更新**（不能 UPDATE/INSERT/DELETE）；DM 不复制视图相关 DDL/DML，需要在下游手工创建视图。触发器/存储过程不支持，相关业务逻辑要改写。

---

## 四、迁移工具链与关键流程

### 4.1 DM：全量 + 增量的在线迁移

DM 架构由 **DM-master**（任务调度、元数据/checkpoint 协调）与 **DM-worker**（执行 datasource 任务）组成，通过 dmctl 管理；DM-worker 的 unit 包括 relay（拉取并持久化 binlog）、dump/load（全量迁移）与 syncer（增量回放）。dm/worker/subtask.go 的 createRealUnits 直接体现了任务模式：

```go
// dm/worker/subtask.go（TiFlow v8.5.8，节选）
func createRealUnits(cfg *config.SubTaskConfig, etcdClient *clientv3.Client,
    workerName string, relay relay.Process) []unit.Unit {
    us := make([]unit.Unit, 0, 3)
    switch cfg.Mode {
    case config.ModeAll:
        us = append(us, dumpling.NewDumpling(cfg))
        us = append(us, loader.NewLightning(cfg, etcdClient, workerName))
        us = append(us, syncer.NewSyncer(cfg, etcdClient, relay))
    case config.ModeFull:
        us = append(us, dumpling.NewDumpling(cfg))
        us = append(us, loader.NewLightning(cfg, etcdClient, workerName))
    case config.ModeIncrement:
        us = append(us, syncer.NewSyncer(cfg, etcdClient, relay))
    case config.ModeDump:
        us = append(us, dumpling.NewDumpling(cfg))
    case config.ModeLoadSync:
        us = append(us, loader.NewLightning(cfg, etcdClient, workerName))
        us = append(us, syncer.NewSyncer(cfg, etcdClient, relay))
    }
    return us
}

func (st *SubTask) run() {
    ...
    cu := st.CurrUnit()
    st.l.Info("start to run", zap.Stringer("unit", cu.Type()))
    pr := make(chan pb.ProcessResult, 1)
    st.resultWg.Add(1)
    go st.fetchResultAndUpdateStage(pr)
    go cu.Process(ctx, pr)
}
```

关键点：

- **ModeAll** 的链路是 Dumpling 导出 → Lightning 装载（loader.NewLightning）→ syncer 增量；relay 负责把上游 binlog 拉到本地/持久化，供增量消费。
- **前置条件**：上游开启 **ROW 格式 binlog**（binlog_format=ROW；MySQL 8 的 binlog 压缩事务 Transaction_payload_event 不支持）；DM 依赖 binlog 做增量，不是靠触发器。DM 文档要求 MySQL 5.6~8.4、MariaDB ≥ 10.1.2（实验特性；主从架构换用更高小版本），具体以所用版本文档为准。
- **DDL 兼容**：DM 用 TiDB parser 解析 DDL，不支持的 DDL 会报错；用 dmctl 处理（skip/replace），不要盲目跳过。
- **视图/对象**：不复制视图 DDL/DML；不支持对象要改造。
- **分库分表合并**：DM 支持多上游合并到一个 TiDB，处理 shard DDL（dm/pkg/shardddl 的乐观/悲观协调）；需要设计好 table routing、唯一键、冲突处理。
- **校验**：DM 的 continuous validator 或 sync_diff_inspector 做一致性校验；DM 支持 check-task 预检（版本、权限、binlog、字符集等）。
- **HA**：DM-master 多节点 + etcd；DM-worker 高可用；relay log 和 checkpoint 持久化，worker 故障可调度到其他 worker。

![DM 全量+增量迁移链路](10-MySQL兼容与迁移-figs/fig2-dm-pipeline.png)

### 4.2 Dumpling + Lightning：逻辑导出与导入

**Dumpling**（dumpling/export）适合全量逻辑导出：

- 支持 SQL、CSV 输出（新版还有 Parquet 等）；默认 --filetype sql，默认线程 -t 4，单文件分片 -F；默认 consistency 为 auto：TiDB 侧用 snapshot（TSO 快照），MySQL 侧用 flush（FTWRL）；也可用 --snapshot 指定 TSO/日期时间。
- TiDB 侧一致性：通过 tidb_snapshot/TSO 取一致快照，而不是 FLUSH TABLES WITH READ LOCK；如果能连到 PD 与 INFORMATION_SCHEMA.CLUSTER_INFO，Dumpling 会自动调整 GC 时间（否则手动 tidb_gc_life_time）；导出期间旧版本不能被 GC 回收。
- 权限：SELECT、PROCESS、RELOAD（flush）、LOCK TABLES（lock）等；导出视图需 SHOW VIEW。

**Lightning**（lightning/pkg/importer）把 Dumpling/CSV 等导入 TiDB：

- backend=local（物理导入）：将数据编码为 KV、写本地临时目录/SST，再 ingest 到 TiKV；速度快（文档量级 100~500 GiB/h），但目标表必须为空、导入期间服务受限、非 ACID；需要排序目录/磁盘空间。
- backend=tidb（逻辑导入）：把数据转 SQL 执行；速度较慢（文档量级 10~50 GiB/h），但目标表可已有数据、支持 ACID、可在线服务。
- 前置检查（precheck）、checkpoint/断点续传、冲突处理；导入外键表前建议关闭 foreign_key_checks（文档）；较新版本推荐评估 IMPORT INTO 作为 Lightning 的替代（按版本/场景）。

```go
// dumpling/export/dump.go（TiDB v8.5.8，节选）
func (d *Dumper) Dump() (dumpErr error) {
    ...
    repeatableRead := needRepeatableRead(conf.ServerInfo.ServerType, conf.Consistency)
    ...
    if conf.Consistency == ConsistencyTypeLock {
        conn, err = createConnWithConsistency(tctx, pool, repeatableRead)
        ...
        prepareTableListToDump(tctx, conf, conn)
    }
    conCtrl, err = NewConsistencyController(tctx, conf, pool)
    ...
    if err = conCtrl.Setup(tctx); err != nil {
        return errors.Trace(err)
    }
    defer func() { _ = conCtrl.TearDown(tctx) }()
    metaConn, err := createConnWithConsistency(tctx, pool, repeatableRead)
    ...
    // snapshot consistency: TiDB 以一开始的 TSO 快照为准
    err = m.recordGlobalMetaData(metaConn, conf.ServerInfo, false)
    ...
}
```

### 4.3 迁移方案决策

![迁移方案决策](10-MySQL兼容与迁移-figs/fig3-migration-decision.png)

| 场景 | 推荐工具 | 原因 |
|---|---|---|
| MySQL → TiDB，要求在线、持续增量 | DM | 全量 + binlog 增量、分库分表合并、relay/checkpoint、HA |
| MySQL → TiDB，离线/一次性、可停写 | Dumpling + Lightning | 逻辑导出/物理导入，速度快；local 要求空表 |
| TiDB → TiDB，备份/恢复/时间点恢复 | BR | 物理快照 + 日志备份 PITR，SST 直接 ingest（T8） |
| TiDB → 下游持续同步（MySQL/Kafka/对象存储） | TiCDC | 直接从 TiKV CDC 拉变更，checkpoint/redo（T8） |
| 上游 DDL/对象复杂、需支持触发器/存储过程 | 先改造应用/SQL | TiDB 不支持这些对象，工具无法替代 |

### 4.4 切换与回滚

完整迁移/切换建议按“评估 → 全量 → 增量追平 → 校验 → 切流 → 回滚预案”走：

1. **评估与预检**：版本、binlog ROW/GTID、字符集/排序规则、SQL mode、lower_case_table_names、不支持对象、DDL 类型、函数、外键、临时表、数据量与网络；DM check-task。
2. **全量迁移**：Dumpling + Lightning（或 DM ModeFull）；记录全量开始/结束的 binlog 位点；控制并发/磁盘/网络。
3. **增量追平**：DM syncer/relay 从位点接上 binlog；观察 checkpoint/延迟；处理 DDL 与冲突。
4. **一致性校验**：sync_diff_inspector（或 DM validator）做行数/校验和/抽样比较；对差异定位并修复（不要带差异切流）。
5. **切流**：停写/置只读 → 等 DM lag 归零 → 切应用连接/域名 → 观察延迟、错误率、慢查询；保留旧库只读一段时间。
6. **回滚**：保留旧 MySQL 快照与连接配置；若切流后已有新写入，回滚需要反向同步（TiCDC 支持 TiDB → MySQL sink，但需评估冲突/延迟/DDL）或明确数据丢失窗口。切换前把回滚步骤写成可执行 runbook。

![切换演练时间线](10-MySQL兼容与迁移-figs/fig4-cutover-timeline.png)

### 4.5 迁移前检查清单与常见坑

![迁移前检查清单](10-MySQL兼容与迁移-figs/fig5-migration-checklist.png)

1. **不支持对象**：存储过程/函数/触发器/事件/UDF/FULLTEXT/SPATIAL；视图只读、DM 不复制视图；需要改造或手工创建。
2. **排序规则与大小写**：MySQL 8 默认 utf8mb4_0900_ai_ci，TiDB 默认 utf8mb4_bin；唯一键在大小写/重音/尾随空格上行为不同；lower_case_table_names 只有 2；迁移前统一 collation、检查重复键。
3. **自增/主键**：IDs 跳号与激增、显式插入与 allocator 冲突、分布式写热点；考虑 AUTO_RANDOM/AUTO_ID_CACHE，导入后重设 auto_increment 边界（按业务/工具能力）。
4. **事务语义**：RR = SI、无 gap lock、当前读非可重复读、写偏差；对并发正确性敏感的业务评估 RC、加锁策略或业务约束；大事务/长事务注意内存与 1 小时默认 max-txn-ttl（悲观事务，文档）。
5. **DDL 兼容**：DM parser 不支持的 DDL、ALGORITHM/类型变更/分区操作限制；提前在 TiDB 预演 DDL；准备 dmctl skip/replace 或人工执行。
6. **外键**：8.5 GA 但有类型/索引/分区限制；DM v8.5.6+ 对外键表为实验支持（更早版本会禁用 foreign_key_checks、不复制级联）；迁移前明确是否保留外键或改由应用保证。
7. **字符集/时区**：TiDB 支持 utf8mb4/gbk/gb18030/ascii/latin1/binary/utf8；MySQL 其他字符集不支持；GBK/GB18030 的 DM 支持随版本变化（GBK >=5.4、GB18030 在 9.0 前不支持）；时间/时区列要对齐。
8. **SQL mode / 函数**：SHOW BUILTINS 查函数；注意 NO_AUTO_CREATE_USER、ONLY_FULL_GROUP_BY、零日期、除零、隐式类型转换；应用层 SQL 逐个回归。
9. **临时表/连接池**：本地临时表数据在内存、不可导出；连接池复用/切换可能让临时表不可见；迁移工具不迁移本地临时表数据。

---

## 五、设计取舍

**1. 协议/语法兼容 vs 分布式语义。** 兼容 MySQL 协议与大部分语法，能复用客户端与生态；但分布式实现让 RR/锁、自增、DDL 等无法逐条等同 MySQL。TiDB 选择“保留名称、明确差异”，而不是假装完全一致。

**2. 在线迁移（DM）vs 离线导入（Dumpling+Lightning）。** DM 能持续追 binlog，适合少停机；代价是链路复杂（relay/syncer/DDL/冲突/校验/HA）。Dumpling+Lightning 简单直接，local 后端快但停机/空表/资源要求高，tidb 后端温和但慢。按停机窗口、数据量、DDL/对象复杂度选择。

**3. 物理导入 vs 逻辑导入。** Lightning local 走 SST ingest（与 BR 同理），吞吐高但要求空表、会抢占资源、非 ACID；tidb 后端走 SQL，风险低、可在线，但速度受限。迁移前要预留磁盘/排序目录、评估对线上影响。

**4. 外键的兼容与性能取舍。** 外键在 8.5 GA，但检查会额外读/锁父表，悲观事务下可能锁冲突；分布式数据库的传统强项是应用层保证引用完整性。迁移时是否保留外键，需要评估正确性收益与性能/锁竞争成本。

**5. 迁移成本与回滚成本。** 兼容边界越复杂，迁移前改造成本越高；切流后回滚还要考虑反向同步、增量差异、唯一键冲突。好的迁移方案不是“工具能跑”，而是“可校验、可切流、可回滚”。

---

## 六、生产视角

**迁移前**：跑 DM check-task、Dumpling/Lightning precheck、SQL 兼容性扫描；先在测试环境把全量+增量+切流+回滚完整演练；确认版本（MySQL 5.6~8.4、MariaDB >=10.1.2，按版本文档）、ROW binlog、GTID、权限、字符集、SQL mode、不支持对象、DDL 类型、外键、临时表、时区。

**迁移中**：监控 DM 任务状态/延迟/错误、relay 磁盘、Lightning 进度/磁盘/冲突、TiDB 的写入延迟/Region/GC（T9）；全量期间注意 GC safepoint 与磁盘；增量期间关注 DDL 报错与大事务；分库分表要监控 shard DDL 协调状态。

**切流**：选低峰窗口；确认 DM lag≈0、sync_diff_inspector 通过、应用回归通过；准备回滚脚本与旧库只读/保留策略；切流后观察错误率、延迟、慢 SQL、连接；不要立即删除旧库/relay/checkpoint。

**常见生产坑**：

- 只看了“SQL 能执行”，没检查排序规则导致唯一键冲突/查询不走索引；
- lower_case_table_names 不一致导致表名/查询大小写问题；
- 自增与显式值混用、导入后 ID 冲突；依赖连续 ID 的业务逻辑被跳号打破；
- 触发器/存储过程逻辑未迁移到应用；
- 外键级联在 DM 中未复制（版本/配置）导致数据不一致；
- 长事务/大事务在 DM/TiDB 侧失败或拖慢；DDL 不兼容导致任务暂停；
- 视图没有在 TiDB 手工创建；临时表逻辑依赖连接池复用；
- 切流后才发现回滚没有反向同步方案。

**关键默认值/事实（v8.5.8 已核验）**：

| 项 | 默认/事实 | 说明 |
|---|---|---|
| 默认事务模式 | pessimistic | DefTiDBTxnMode；新集群默认悲观 |
| 默认隔离级别 | REPEATABLE-READ（SI） | 无 gap lock；RC 仅悲观模式生效 |
| 默认字符集/排序规则 | utf8mb4 / utf8mb4_bin | MySQL 8.x 默认 utf8mb4_0900_ai_ci |
| lower_case_table_names | 2（仅支持 2） | MySQL Linux 默认 0 |
| explicit_defaults_for_timestamp | ON（仅支持 ON） | MySQL 5.7 默认 OFF |
| 外键 | 6.6 支持、8.5 GA | foreign_key_checks 默认 ON |
| 临时表上限 | tidb_tmp_table_max_size=64MB | 本地/全局临时表数据在内存 |
| AUTO_RANDOM 默认 | shard bits 5 / range bits 64 | shard 最大 15、range 最小 32 |
| AUTO_ID_CACHE=1 | 启用 MySQL 兼容模式 | SepAutoInc |
| DM 上游 | MySQL 5.6~8.4、MariaDB ≥10.1.2 | 按版本文档；需 ROW binlog |
| Dumpling 默认 | --filetype sql、-t 4、-r 0、consistency=auto | TiDB 用 snapshot、MySQL 用 flush |
| Lightning 模式 | local / tidb | local 空表+受限服务，tidb 可在线 |
| 不支持对象 | 存储过程/函数、触发器、事件、UDF 等 | 视图只读；临时表数据不导出 |

---

## 七、横向对比与面试映射

### 7.1 TiDB vs MySQL vs PolarDB

| 维度 | MySQL | TiDB | PolarDB（MySQL 兼容） |
|---|---|---|---|
| 架构 | 单机/主从，InnoDB + binlog | SQL 无状态 + TiKV 分片 + PD 调度 | 计算存储分离，共享分布式存储 |
| 扩展性 | 垂直/分库分表 | 水平扩展（Region 分片） | 存储共享 + 读写节点扩展 |
| 事务/锁 | InnoDB RR + gap lock | MVCC + SI（RR 语义不同）、悲观/乐观 | InnoDB 兼容，共享存储 |
| HTAP | 需外部数仓 | TiFlash 列存 + MPP | 有列存/分析能力（按产品） |
| 迁移/生态 | 原生生态 | 高度兼容 MySQL 协议/语法；迁移用 DM/工具 | MySQL 兼容，迁移路径不同 |
| 典型场景 | 中小规模、强单机事务 | 大规模、分布式、HTAP | 云上弹性、共享存储 |

![TiDB / MySQL / PolarDB 对比](10-MySQL兼容与迁移-figs/fig6-tidb-vs-mysql-vs-polardb.png)

### 7.2 面试题

**问：TiDB 和 MySQL 有什么区别？**
答：TiDB 是分布式 SQL 数据库：SQL 层无状态、TiKV 按 Region 分片、Raft 多副本、PD 管元数据/TSO/调度；兼容 MySQL 协议与大部分语法，但事务隔离（RR 是 SI、无 gap lock）、自增（全局唯一但跳号）、DDL（在线状态机）、对象（不支持存储过程/触发器等）、默认字符集/排序规则等有差异；有 TiFlash 做 HTAP。

**问：怎么评估从 MySQL 迁到 TiDB？**
答：先做兼容性评估（版本、binlog ROW、字符集/排序规则、lower_case_table_names、SQL mode、对象、DDL/函数、外键、临时表、事务语义），选方案（在线增量 DM；离线 Dumpling+Lightning；TiDB→TiDB 用 BR；TiDB→下游用 TiCDC），再做全量+增量+校验+切流+回滚演练；迁移前检查清单和 precheck 必须过。

**问：TiDB 的 RR 和 MySQL 的 RR 一样吗？**
答：不一样。TiDB 的 RR 是快照隔离（SI）：快照读看事务开始时的版本，当前读（UPDATE/DELETE/SELECT FOR UPDATE）读最新提交版本并加锁；没有 gap lock，因此范围 FOR UPDATE 不阻止范围内插入，可能出现写偏差；MySQL InnoDB RR 用 next-key lock 阻止部分幻影。需要强一致性可评估 RC 或业务约束。

**问：DM 的迁移链路是什么？**
答：DM-master 调度，DM-worker 执行；全量用 Dumpling 导出 + Lightning 装载，增量用 syncer 读 ROW binlog（relay 负责拉取/持久化 binlog），支持分库分表合并与 shard DDL、checker/校验；上游 DDL 不支持会报错，需要 dmctl 处理。

**问：Dumpling+Lightning 和 BR 怎么选？**
答：Dumpling 是逻辑导出（SQL/CSV），Lightning 导入（local 物理导入快但要求空表/服务受限，tidb 逻辑导入慢但可在线）；适合 MySQL→TiDB 或跨版本/跨结构。BR 是 TiDB 专用物理备份（SST + BackupMeta + PITR），适合 TiDB→TiDB；不能读 MySQL。

**问：切流和回滚要注意什么？**
答：切流前要全量+增量追平、一致性校验通过、应用回归；切流时停写/只读、lag 归零、切连接；回滚要保留旧库快照与连接配置，若切流后已有新写入还要反向同步（TiCDC 等）并评估冲突与窗口；先演练再切。

### 7.3 容易答错的点

- 把“MySQL 协议兼容”等同于“事务/锁/DDL 全兼容”。
- 认为 TiDB RR 能防所有幻读/写偏差（实际无 gap lock）。
- 认为自增“连续且按提交顺序”（实际唯一但可跳号）。
- 认为触发器/存储过程可以直接迁移（实际不支持）。
- 把 TiCDC 当 MySQL→TiDB 的迁移工具（方向相反，入向用 DM）。
- 认为 Lightning local 可以在线导入且目标表已有数据（local 要求空表、服务受限）。
- 忽略外键/视图/临时表/排序规则/lower_case_table_names 等迁移边界。

---

## 八、写在最后：TiDB 子系列收官

这篇把 TiDB 的“MySQL 兼容”拆成了协议、语法、语义与工具四层，并给出迁移路径：

1. **兼容边界**：协议/大部分语法兼容；RR 是 SI、无 gap lock；自增全局唯一但跳号；DDL 在线但有限制；存储过程/触发器/事件不支持；视图只读；临时表内存化；外键 8.5 GA 但有约束；默认 utf8mb4/utf8mb4_bin、lower_case_table_names=2。
2. **迁移路径**：MySQL→TiDB 在线用 DM（全量+ROW binlog 增量），离线用 Dumpling+Lightning；TiDB→TiDB 用 BR；TiDB→下游用 TiCDC。
3. **迁移纪律**：预检 → 全量 → 增量 → 校验 → 切流 → 回滚预案；先演练，再切流。

关键数字速查：

| 数字 / 名称 | 含义 |
|---|---|
| pessimistic / REPEATABLE-READ | 默认事务模式 / 隔离级别（SI） |
| utf8mb4 / utf8mb4_bin | TiDB 默认字符集 / 排序规则 |
| lower_case_table_names=2 | 仅支持 2 |
| 5 / 64 | AUTO_RANDOM shard bits / range bits 默认（shard 最大 15） |
| 8.5 GA | 外键 GA 版本（6.6 起支持） |
| 64MB | tidb_tmp_table_max_size 默认 |
| 4 / 0 | Dumpling 默认线程数 / -r 默认值 |
| local / tidb | Lightning 物理导入 / 逻辑导入 |
| 10m | TiDB GC 默认 life time（T8/T9） |

**TiDB 子系列 10 篇到此完结**：T1 整体架构 → T2 TiKV 存储/Multi-Raft → T3 事务/Percolator/TSO → T4 优化器/执行引擎 → T5 PD 调度/高可用 → T6 TiFlash/MPP → T7 DDL/Online Schema Change → T8 备份恢复/CDC → T9 运维监控/调优 → T10 MySQL 兼容/迁移。收尾会补一份 tidb/00-索引 与知识地图，并同步更新仓库总索引；下一个子系列进入 **PolarDB（MySQL 兼容 + 共享存储）**，继续“源码深挖”。

---

*来源与核验：源码引用自 TiDB v8.5.8（commit 8b857ef）、TiKV v8.5.8（commit a1fdd6a）、TiFlow v8.5.8（commit b4d3c9a）。关键文件：pkg/server/{conn.go,server.go,driver_tidb.go}、pkg/parser/{yy_parser.go,parser.y}、pkg/sessiontxn/isolation/{repeatable_read.go,readcommitted.go}、pkg/meta/{autoid/autoid.go,model/table.go}、pkg/ddl/foreign_key.go、pkg/sessionctx/variable/{sysvar.go,tidb_vars.go}、dumpling/export/{dump.go,config.go}、lightning/pkg/importer/、dm/worker/subtask.go、dm/loader/lightning.go、dm/pkg/shardddl/、sync_diff_inspector/。兼容性差异与限制逐条参照 8.5 官方文档：mysql-compatibility、transaction-isolation-levels、pessimistic-transaction、foreign-key、temporary-tables、dm-overview、dumpling-overview、tidb-lightning-overview（https://docs.pingcap.com/tidb/v8.5/ 对应页面；写作时对照源码与文档，差异以 v8.5.8 源码/对应版本文档为准）。默认值：DefTiDBTxnMode=pessimistic、transaction_isolation=REPEATABLE-READ、utf8mb4/utf8mb4_bin、lower_case_table_names=2、explicit_defaults_for_timestamp=ON、AutoRandomShardBitsDefault=5/AutoRandomRangeBitsDefault=64、tidb_tmp_table_max_size=64MB、Dumpling -t=4/-r=0/consistency=auto、DM MySQL 5.6~8.4（按版本文档）等。*
