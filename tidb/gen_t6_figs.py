#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T6 内容配图（手机版，560px 逻辑宽）：TiFlash 副本、DeltaMerge、MPP 与一致性读。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-TiFlash与HTAP-figs"


def layer_box(b, y, tag, title, desc, color, h=52, lw=74):
    b.append(rect(M, y, lw - 4, h, PAPER, LINE, r=8))
    b.append(txt(M + 10, y + h / 2 + 5, tag, 13, color, "600", family=M))
    b.append(rect(M + lw, y, 512 - lw, h, CARD, LINE, r=8))
    b.append(f'<rect x="{M+lw}" y="{y}" width="4" height="{h}" rx="2" fill="{color}"/>')
    b.append(txt(M + lw + 16, y + 21, title, 16, INK, "700"))
    b.append(txt(M + lw + 16, y + 41, desc, 13.5, SUB))
    return y + h


def fig1():
    b, y = header("图 1 · TiFlash 与行列副本", "一份数据，两种存储",
                  ["TiKV：行存 + Raft；TiFlash：列存 Learner，不投票",
                   "写先落 TiKV，异步复制；分析读走列存 + MPP"])

    y = section(b, y, "① 三个角色")
    y = rows_card(b, y, [
        ("TiDB（协调者）", "写事务、读路由、MPP 协调（MPPGather）"),
        ("TiKV（行存）", "Raft 多数派；事务读写、日志复制"),
        ("TiFlash（列存）", "Learner + proxy + 列存 DBMS；不投票"),
    ], color=BLUE, title_size=16.5, desc_size=14.5, row_h=48)

    y = section(b, y, "② 写与读两条路")
    y = step(b, y, "① 写：只等 TiKV 多数派",
             "TiFlash 是 Learner：收日志/快照，但不投票、不阻塞提交", BLUE)
    y = step(b, y, "② 复制：proxy apply 到 Delta",
             "TiFlash 可能落后；落后只影响它自己能不能读", TEAL)
    y = step(b, y, "③ 读：MPP 走列存",
             "优化器按代价选 TiFlash；TiDB 协调、TiFlash 并行计算", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "TiFlash 不锁写：写成功与否由 TiKV 的多数派决定",
        "列存副本服务分析；行存副本服务事务",
        "一份事务数据，两种执行路径：OLTP 与 OLAP 不靠 ETL",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · Learner 与复制", "从 Raft 日志到 DeltaMerge",
                  ["TiFlash 是 Raft Learner：接收日志与快照，不投票",
                   "proxy 复用 raftstore；日志 apply 到 Delta，再 merge 到 Stable"])

    y = section(b, y, "① 一条日志的旅程")
    y = step(b, y, "① TiKV Leader 提交",
             "多数派（TiKV 副本）落盘即提交；TiFlash 不在多数派", BLUE)
    y = step(b, y, "② AppendEntries / Snapshot",
             "Leader 把日志/快照发给 TiFlash 的 Learner peer", BLUE)
    y = step(b, y, "③ Proxy 接收",
             "Rust raftstore 扩展：解码日志、管理 Region", TEAL)
    y = step(b, y, "④ Apply 到 Delta",
             "写进 DeltaMerge 的 Delta：内存 + 列文件", TEAL)
    y = step(b, y, "⑤ 后台 Merge",
             "Delta 合并成 Stable DTFile；GC 清理旧版本", AMBER)
    y = step(b, y, "⑥ 读前等 ReadIndex",
             "apply 追上 read_index 才返回可见数据（图 5）", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "Learner 只复制、不投票：不改变 TiKV 的多数派与写延迟",
        "TiFlash 落后不影响 TiKV 提交，只影响自己的读就绪",
        "Proxy 与 DBMS 同节点部署；proxy 是 Raft 侧，DBMS 是计算/存储侧",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · DeltaMerge", "Delta + Stable：列存里的 LSM",
                  ["Segment 按主键范围切分；每个 Segment = Delta + Stable",
                   "写进 Delta，后台 merge 到 Stable；读时合并并做 MVCC 过滤"])

    y = section(b, y, "① 写入与后台合并")
    y = layer_box(b, y, "Δ", "Delta（可变）",
                  "MemTableSet（内存）+ ColumnFileTiny / Big（列文件）", BLUE)
    b.append(arrow(280, y, 280, y + 26, color=BLUE, sw=2))
    b.append(txt(294, y + 18, "后台 merge", 12.5, SUB))
    y += 26
    y = layer_box(b, y, "S", "Stable（不可变）",
                  "DTFile：列式块/页 + 索引与过滤", TEAL)
    y += 20

    y = section(b, y, "② Delta 里有什么")
    y = card(b, y, [
        "ColumnFileInMemory：内存表（写入先落这里）",
        "ColumnFileTiny / Big：落盘的小/大列文件",
        "ColumnFileDeleteRange：删除区间标记",
        "merge：Delta 内小文件合并 + Delta → Stable",
    ], color=PURPLE, size=15, line_h=25)

    y = section(b, y, "③ 读与回收")
    y = card(b, y, [
        "DTFile：不可变列存；包级统计/过滤可裁剪数据块",
        "MVCC：按 read_ts 过滤旧版本；del mark 处理删除",
        "GC 清理旧版本；merge 把 Delta 摊平成 Stable",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "DeltaMerge 用 LSM 式合并摊平写入，Stable 保持列式顺序读",
        "Delta 文件越多，读要合并的流越多；merge 在后台消化",
        "TiFlash 的 MVCC 也是 LSM 风格：旧版本由 GC 清理",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · MPP 执行", "把计算分片下推到 TiFlash",
                  ["TiDB 生成 root task 并调度；TiFlash 执行 Scan / Join / Agg",
                   "Exchange 通过 gRPC 重分布数据：broadcast / hash / 直通"])

    y = section(b, y, "① TiDB 侧")
    y = step(b, y, "① 计划选 mpp[tiflash]",
             "优化器按代价选引擎；生成 MPP 计划碎片", BLUE)
    y = step(b, y, "② 派发任务",
             "DispatchMPPTask：fragment + Region 信息发给 TiFlash", TEAL)
    y = step(b, y, "③ 收集结果",
             "MPPGather 从 root task 读 Chunk 返回上层", PURPLE, arrow_next=False)

    y = section(b, y, "② TiFlash 侧（一个 MPP query）")
    y = rows_card(b, y, [
        ("MPPTask", "注册 Exchange tunnel；执行一个 fragment"),
        ("TableScan / Filter", "列存块扫描 + 谓词过滤"),
        ("HashJoin", "build 建表 → probe；两侧经 Exchange 重分布"),
        ("Aggregate / TopN", "局部聚合/排序；root task 汇总结果"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=46)

    y = section(b, y, "③ Exchange 类型")
    y = card(b, y, [
        "broadcast：小表复制到各节点（如广播小侧做 Join）",
        "hash partition：按 join key 哈希分区（大表 Join）",
        "pass through：单分片透传（如收尾的 TopN / 聚合）",
    ], color=AMBER, size=15, line_h=26)

    y = footer_box(b, y, [
        "MPP 下推的是计算，不是把原始表整份搬到 TiDB",
        "协调在 TiDB；数据交换在 TiFlash 任务的 tunnel 之间",
        "MPP 失败/超时按重试或报错处理；计划由代价与可用性决定",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 读一致性", "异步复制，为什么读不脏",
                  ["默认读：批量取 ReadIndex → 等本地 appliedIndex 追上",
                   "再按 read_ts 做 MVCC 过滤；epoch/锁冲突则重试或解决"])

    y = section(b, y, "① 一次 TiFlash 读")
    y = step(b, y, "① 收到读请求",
             "TiDB 带 start_ts/read_ts 与 Region 列表；TiFlash 处理分片", BLUE)
    y = step(b, y, "② 批量 ReadIndex",
             "LearnerReadWorker → proxy → TiKV 取每个 Region 的 read_index", BLUE)
    y = step(b, y, "③ 等 apply",
             "region->waitIndex：appliedIndex ≥ read_index 才能读", TEAL)
    y = step(b, y, "④ 读数据",
             "合并 Delta + Stable；按 read_ts 做 MVCC 过滤", TEAL)
    y = step(b, y, "⑤ 校验",
             "validateQueryInfo 校验 Region 版本；变化则重试", AMBER)
    y = step(b, y, "⑥ 锁处理",
             "遇到未提交锁 → LockException → TiDB 按 T3 流程解决", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "TiFlash 只读已 apply 的数据：异步复制不等于脏读",
        "epoch 不匹配 / Region 不可用 / 等超时 → 重新取路由或重试",
        "显式 stale read 才可能跳过等待；默认读是新鲜的一致快照",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · TiFlash 排障", "副本没追上，还是没走？",
                  ["先分：副本可用性 / 是否选 TiFlash / 运行等待与失败",
                   "看 TIFLASH_REPLICA、EXPLAIN 的 task 列、ReadIndex/wait 指标"])

    y = section(b, y, "① 按链路排查")
    y = step(b, y, "① 副本状态",
             "TIFLASH_REPLICA：REPLICA_COUNT、AVAILABLE、PROGRESS", BLUE)
    y = step(b, y, "② 计划选择",
             "EXPLAIN：task 是否 mpp[tiflash]；allow_mpp / engines 开关", TEAL)
    y = step(b, y, "③ 读等待/超时",
             "wait index / ReadIndex / apply 延迟；副本落后或 TiFlash 慢", AMBER)
    y = step(b, y, "④ 执行失败",
             "函数/算子不支持、MPP 内存/落盘、任务失败；看 TiFlash 日志", PURPLE,
             arrow_next=False)

    y = section(b, y, "② 默认与常用开关")
    y = card(b, y, [
        "tidb_allow_mpp=true；tidb_enforce_mpp=false",
        "tidb_isolation_read_engines=tikv,tiflash,tidb",
        "tiflash_replica_read=all_replicas",
        "副本默认 0；用 ALTER TABLE ... SET TIFLASH REPLICA=n",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "先看副本是否可用，再看优化器是否选了 TiFlash",
        "副本不可用/落后会等待或报错；改引擎要显式处理",
        "TiFlash 独立资源：MPP 内存、Exchange 与磁盘要单独看",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-tiflash-arch", fig1), ("fig2-learner-sync", fig2),
                     ("fig3-deltamerge", fig3), ("fig4-mpp", fig4),
                     ("fig5-read-consistency", fig5), ("fig6-troubleshoot", fig6)):
        svg_path = Path(f"/tmp/t6-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
