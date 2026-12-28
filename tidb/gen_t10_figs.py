#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T10 内容配图（手机版，560px 逻辑宽）：MySQL 兼容地图、DM、方案选择、切流与选型。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "10-MySQL兼容与迁移-figs"


def fig1():
    b, y = header("图 1 · MySQL 兼容地图", "哪些一样，哪些不一样",
                  ["协议/语法高度兼容；事务、DDL、自增、对象支持有差异",
                   "迁移前逐项核对：事务/隔离、自增、对象、字符集、DDL"])

    y = section(b, y, "① 协议与语法")
    y = card(b, y, [
        "MySQL 协议：握手、COM_QUERY、预处理语句",
        "Parser：MySQL 语法 + TiDB 扩展；SHOW BUILTINS 查函数",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 行为差异")
    y = rows_card(b, y, [
        ("事务", "默认悲观；RR = 快照隔离（无 gap lock）"),
        ("自增", "全局唯一但可跳号；AUTO_RANDOM 打散热点"),
        ("DDL", "在线执行；ALGORITHM 仅断言；部分 DDL 受限"),
        ("对象", "无存储过程/触发器/事件；视图只读；临时表在内存"),
        ("外键/字符集", "外键 8.5 GA 有约束；默认 utf8mb4_bin"),
    ], color=TEAL, title_size=16, desc_size=14.5, row_h=44)

    y = footer_box(b, y, [
        "默认：utf8mb4 / utf8mb4_bin；lower_case_table_names=2 仅支持",
        "协议兼容 != 语义等价：先跑兼容清单与测试",
        "不支持对象/DDL：先改造或准备 skip/replace",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · DM 迁移链路", "全量 + 增量：MySQL 到 TiDB",
                  ["DM-master 调度；DM-worker 的 relay / dump / load / syncer",
                   "全量走 Dumpling+Lightning；增量读 ROW binlog，支持分库合并"])

    y = section(b, y, "① 一条迁移链路")
    y = step(b, y, "① 上游 MySQL",
             "开启 ROW binlog；库/表/GTID/位点；多库分表", BLUE)
    y = step(b, y, "② relay",
             "DM-worker 拉取 binlog 到 relay log；持久化位点", TEAL)
    y = step(b, y, "③ Dumpling 全量",
             "导 SQL/CSV；TiDB 侧 snapshot；MySQL 侧 flush", TEAL)
    y = step(b, y, "④ Lightning 装载",
             "local 物理或 tidb 逻辑；checkpoint 续传", TEAL)
    y = step(b, y, "⑤ syncer 增量",
             "解析 ROW binlog → 事务；路由/过滤；shard DDL", AMBER)
    y = step(b, y, "⑥ 校验与调度",
             "DM-master 调度/HA；checker / sync_diff_inspector", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "DM 要求 ROW binlog；DDL 须 TiDB parser 支持，不支持会报错",
        "DM 不复制视图 DDL/DML；触发器/存储过程/事件本身不支持",
        "切换前：lag 追到 0 + 一致性校验通过",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 迁移方案决策", "DM / Dumpling+Lightning / BR",
                  ["MySQL→TiDB：在线增量用 DM；离线一次性用 Dumpling+Lightning",
                   "TiDB→TiDB 用 BR；TiDB→下游用 TiCDC（不是入向工具）"])

    y = section(b, y, "① 按方向和场景选")
    y = rows_card(b, y, [
        ("MySQL→TiDB 在线", "DM：全量 + ROW binlog 增量；分库合并 / shard DDL"),
        ("MySQL→TiDB 离线", "Dumpling 导出 + Lightning 导入；local 要求空表"),
        ("TiDB→TiDB 备份", "BR：物理快照 + 日志备份 PITR；不能直接读 MySQL"),
        ("TiDB→下游同步", "TiCDC：TiKV CDC → MySQL/Kafka（方向为流出）"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=46)

    y = footer_box(b, y, [
        "先问方向：入向 MySQL→TiDB，还是出向 TiDB→下游",
        "再问窗口：可停机 → 逻辑导入；少停机 → DM",
        "BR 只用于 TiDB 侧物理备份/恢复（T8）",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 切换演练时间线", "从迁移到切流，分五步",
                  ["评估/预检 → 全量 → 增量追平 → 校验 → 切流/回滚",
                   "切换前 lag≈0；保留旧库快照与回滚路径"])

    y = section(b, y, "① 切换路径")
    y = step(b, y, "① 评估与预检",
             "版本/binlog/字符集/SQL mode/对象/DDL/容量", BLUE)
    y = step(b, y, "② 全量迁移",
             "DM 全量或 Dumpling+Lightning；记录位点/checkpoint", BLUE)
    y = step(b, y, "③ 增量追平",
             "relay/syncer；监控 lag 到 0；处理 DDL/冲突", TEAL)
    y = step(b, y, "④ 一致性校验",
             "sync_diff_inspector / checker；行数/校验和", TEAL)
    y = step(b, y, "⑤ 切流",
             "停写/只读 → lag 0 → 切连接；观察错误/延迟", AMBER)
    y = step(b, y, "⑥ 回滚预案",
             "旧库只读保留；必要时反向同步/切回；写窗口", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "全量之后从位点接增量，不能留空洞或重复",
        "先演练，再灰度，再全量；切流窗口越短越好",
        "回滚要提前设计：切流后的新写入如何回灌旧库",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 迁移前检查清单", "九个最容易踩的坑",
                  ["兼容性不只 SQL 能跑：字符集、事务、对象、DDL 都要核",
                   "逐项核对：不支持对象、排序规则、自增、外键、DDL、大事务"])

    y = section(b, y, "① 对象与结构")
    y = card(b, y, [
        "不支持：存储过程/触发器/事件/UDF/FULLTEXT/SPATIAL",
        "视图只读；本地临时表不导出；外键有限制",
        "字符集仅 ascii/latin1/binary/utf8/utf8mb4/gbk/gb18030",
        "lower_case_table_names=2；SQL mode/时区差异",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 事务与数据")
    y = card(b, y, [
        "RR 是快照隔离（无 gap lock）；写偏差/当前读差异",
        "自增不连续；显式值与 allocator 混用可能冲突",
        "排序规则/唯一键/隐式类型转换 → 冲突或慢查询",
        "大事务/binlog/长事务/DDL 不兼容：提前拆分或处理",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "迁移前跑 check-task/precheck；切流前跑一致性校验",
        "先完整演练：全量 + 增量 + 校验 + 切流 + 回滚",
        "兼容性逐条对照 8.5 mysql-compatibility 文档",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 选型对比", "TiDB / MySQL / PolarDB",
                  ["MySQL：单机/主从、生态成熟；TiDB：shared-nothing 分布式 + HTAP",
                   "PolarDB：共享存储/计算存储分离；各有适用场景"])

    y = section(b, y, "① 三种形态")
    y = rows_card(b, y, [
        ("MySQL", "单机/主从；InnoDB + binlog；运维简单，规模有上限"),
        ("TiDB", "SQL 无状态 + TiKV 分片 + PD；Raft/MVCC；TiFlash HTAP"),
        ("PolarDB", "MySQL 兼容 + 共享分布式存储；计算节点扩展"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=48)

    y = footer_box(b, y, [
        "选型看规模、可用性、HTAP、迁移成本与运维能力",
        "从 MySQL 迁 TiDB：先评估兼容边界与改造点",
        "TiDB 子系列 10 篇完结；下一站 PolarDB",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-compat-map", fig1), ("fig2-dm-pipeline", fig2),
                     ("fig3-migration-decision", fig3), ("fig4-cutover-timeline", fig4),
                     ("fig5-migration-checklist", fig5), ("fig6-tidb-vs-mysql-vs-polardb", fig6)):
        svg_path = Path(f"/tmp/t10-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
