#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T9 内容配图（手机版，560px 逻辑宽）：慢 SQL 拆解、监控地图、排障树、GC/内存、工具与变更。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "09-运维监控与调优-figs"


def fig1():
    b, y = header("图 1 · 慢 SQL 耗时拆解", "一条慢 SQL，不止 TiDB",
                  ["TiDB：Parse/Compile/Execute；TiKV：Coprocessor process + wait",
                   "事务：Prewrite/Commit/Backoff；Region/调度/GC 也会拖慢"])

    y = section(b, y, "① 耗时链路")
    y = step(b, y, "① 接入 / 解析",
             "连接、Parse、Compile；看 Parse_time / Compile_time", BLUE)
    y = step(b, y, "② 优化 / 计划",
             "统计信息、代价；EXPLAIN ANALYZE 对比估算与实际", BLUE)
    y = step(b, y, "③ 执行 / Cop",
             "TiDB 执行器；Process_time 高 = TiKV 在算/扫", TEAL)
    y = step(b, y, "④ 事务 / 提交",
             "Prewrite_time / Commit_time / Backoff_time / 锁等待", TEAL)
    y = step(b, y, "⑤ 存储 / 调度",
             "TiKV apply/IO、Region 热点、PD TSO、GC/compaction", AMBER)
    y = step(b, y, "⑥ 汇总证据",
             "慢日志 / STATEMENTS_SUMMARY / 指标归因", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "Process_time 高 → 扫描/计算；Wait_time 高 → 排队/等待",
        "Backoff_time 高 → 冲突/热点；Prewrite/Commit 高 → 事务成本",
        "先拆层，再决定加索引、改 SQL、限流还是扩容",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 监控地图", "TiDB / TiKV / PD 看什么",
                  ["TiDB：查询延迟、连接、慢查询；TiKV：apply/request wait、Raft",
                   "PD：TSO 延迟、Region 健康、热点；面板是入口，指标要下钻"])

    y = section(b, y, "① TiDB")
    y = rows_card(b, y, [
        ("查询延迟", "tidb_server_handle_query_duration_seconds"),
        ("慢查询", "slow_query_{process,cop,wait}_duration_seconds"),
        ("基础", "connections；tidb_summary.json / performance_overview.json"),
    ], color=BLUE, title_size=16, desc_size=14, row_h=42)
    y += 14

    y = section(b, y, "② TiKV")
    y = rows_card(b, y, [
        ("Raft/apply", "tikv_raftstore_apply_duration_secs；apply_wait_time"),
        ("请求/日志", "request_wait_time；raft_ready_handled_total；raft_log_gc_skipped"),
        ("面板", "tikv_details / performance_read / performance_write"),
    ], color=TEAL, title_size=16, desc_size=14, row_h=42)
    y += 14

    y = section(b, y, "③ PD")
    y = rows_card(b, y, [
        ("TSO", "pd_cluster_tso_operation_duration_seconds"),
        ("面板", "pd.json：Region 健康 / 热点 / 调度"),
    ], color=PURPLE, title_size=16, desc_size=14, row_h=42)

    y = footer_box(b, y, [
        "先看哪层异常：TiDB CPU？TiKV apply/IO？PD TSO？",
        "指标看趋势与分位；慢日志 / EXPLAIN 看单条",
        "TiFlash：MPP / read index wait；BR/CDC：checkpoint / safepoint",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 排障决策树", "慢？先分型再定位",
                  ["读慢 / 写慢 / CPU 高 / 连接多 / 报错：走不同链路",
                   "用慢日志、EXPLAIN、事务表与指标逐层缩小"])

    y = section(b, y, "① 按层次缩小")
    y = step(b, y, "① 现象分型",
             "读慢？写慢？CPU/IO 高？连接多？报错？", BLUE)
    y = step(b, y, "② 看 SQL",
             "慢日志、STATEMENTS_SUMMARY、EXPLAIN ANALYZE", BLUE)
    y = step(b, y, "③ 看事务与锁",
             "TIDB_TRX / DATA_LOCK_WAITS / DEADLOCKS；backoff", TEAL)
    y = step(b, y, "④ 看 Region / 热点",
             "TIDB_HOT_REGIONS；Region 数量/大小；PD 调度", TEAL)
    y = step(b, y, "⑤ 看存储 / 资源",
             "TiKV apply/IO/compaction；GC；内存 / 连接", AMBER)
    y = step(b, y, "⑥ 处置与复盘",
             "改 SQL / 索引 / 限流 / 扩缩容 / kill；留证据", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "读慢先看扫描行数/回表/热点；写慢先看锁/事务/apply",
        "CPU 高先分辨 TiDB 计算 vs TiKV 扫描/compaction",
        "不要只重启：先留指标、慢日志与火焰图证据",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · GC 与内存护栏", "别让 GC / OOM 拖垮集群",
                  ["GC：run_interval 10m、life_time 10m；safepoint 保护历史版本",
                   "内存：单查询 1GB；告警 0.8；TopSQL 默认关闭"])

    y = section(b, y, "① GC 一路怎么走")
    y = step(b, y, "① 选 safe point",
             "GC worker 根据 life_time / safepoint 计算可回收集合", BLUE)
    y = step(b, y, "② 处理锁与版本",
             "resolveLocks → 保存 safe point → delete ranges → doGC", TEAL)
    y = step(b, y, "③ 资源影响",
             "GC 并发 / 长事务 / 锁多会拖慢；旧版本堆积涨磁盘", AMBER,
             arrow_next=False)
    y += 16

    y = section(b, y, "② 内存与资源")
    y = card(b, y, [
        "tidb_mem_quota_query=1GB（单查询额度）",
        "memory_usage_alarm_ratio=0.8（告警阈值）",
        "TopSQL 默认关（tidb_enable_top_sql=false）",
        "资源控制默认开（tidb_enable_resource_control=true）",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "长事务 / 长读会挡住 GC 与 safepoint 推进",
        "内存告警先看大查询、Join/排序、连接数",
        "GC / 内存 / 磁盘要一起看，不要只调一个参数",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 工具地图", "先用对表，再下结论",
                  ["单条：慢日志 / SLOW_QUERY / EXPLAIN ANALYZE",
                   "全局：STATEMENTS_SUMMARY / TIDB_TRX / DATA_LOCK_WAITS"])

    y = section(b, y, "① SQL 与事务")
    y = card(b, y, [
        "SLOW_QUERY / 慢日志：单条 SQL 耗时字段",
        "STATEMENTS_SUMMARY：按 digest 聚合（次数/总耗时/最大）",
        "TIDB_TRX / DATA_LOCK_WAITS / DEADLOCKS：事务与锁",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 热点与执行")
    y = card(b, y, [
        "TIDB_HOT_REGIONS：读写热点",
        "EXPLAIN ANALYZE：估算 vs 实际、算子耗时",
        "SHOW PROCESSLIST：当前会话 / 阻塞",
    ], color=TEAL, size=15, line_h=26)
    y += 14

    y = section(b, y, "③ 集群与变更")
    y = card(b, y, [
        "Grafana：tidb_summary / tikv_details / pd.json",
        "TiUP：cluster display / scale / upgrade / restart",
        "ADMIN SHOW DDL JOBS：DDL 卡在哪个状态",
    ], color=PURPLE, size=15, line_h=26)

    y = footer_box(b, y, [
        "先分层：SQL → 事务 → Region/调度 → 存储/资源",
        "指标看趋势，日志看单条，EXPLAIN 看计划",
        "保留证据再操作；每次变更只动一个变量",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 容量与变更", "扩缩容 / 升级 / 备份的顺序",
                  ["TiUP 管集群；扩缩容后 PD 调度、Leader 迁移需要时间",
                   "变更前留基线，变更中限流/错峰，变更后有回滚与复盘"])

    y = section(b, y, "① 变更路径")
    y = step(b, y, "① 容量评估",
             "CPU / 内存 / 磁盘 / 连接；Region/热点/大表索引", BLUE)
    y = step(b, y, "② 变更前",
             "TiUP display/check；备份可恢复；CDC checkpoint 正常", BLUE)
    y = step(b, y, "③ 扩缩容",
             "scale-out/in；PD balance-leader/region；观察迁移", TEAL)
    y = step(b, y, "④ 滚动升级",
             "逐节点 restart；DDL/备份/CDC 错峰；版本兼容", TEAL)
    y = step(b, y, "⑤ 变更后",
             "延迟/错误/Region/GC/备份；留基线、做复盘", AMBER, arrow_next=False)

    y = footer_box(b, y, [
        "扩缩容不是瞬间完成：Region/Leader 迁移与热点平衡需要时间",
        "升级前确认副本健康、备份可恢复、备份/CDC 不抢占",
        "先备份、一次一个变量、保留回滚方案",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-slow-sql", fig1), ("fig2-metrics-map", fig2),
                     ("fig3-troubleshoot-tree", fig3), ("fig4-gc-memory", fig4),
                     ("fig5-tools-map", fig5), ("fig6-capacity-upgrade", fig6)):
        svg_path = Path(f"/tmp/t9-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
