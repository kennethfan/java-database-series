#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P8 内容配图（手机版，560px 逻辑宽）：监控、慢 SQL、计划/资源隔离、CPU/锁/成本。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-运维监控与性能调优-figs"


def fig1():
    b, y = header("图 1 · 监控—诊断—治理", "先看见，再定位，后治理",
                  ["监控：集群/代理/节点/性能事件；QPS/TPS/CPU/连接/Redo",
                   "诊断：慢 SQL/性能洞察/会话/锁/空间；治理：SQL/计划/隔离/扩展"])

    y = section(b, y, "① 三层")
    y = card(b, y, [
        "监控：集群/代理/节点/性能事件；秒级监控频率",
        "指标：QPS/TPS/MPS、CPU/内存、连接、Redo、存储",
        "DAS 实时性能大盘；告警阈值/沉默/通知",
    ], color=BLUE, size=15, line_h=26)
    y += 14
    y = section(b, y, "② 诊断")
    y = card(b, y, [
        "慢 SQL >1s；16KB 截断；趋势/统计/明细",
        "性能洞察：内存≥8GB + performance_schema",
        "会话/锁/空间/诊断报告/自治中心",
    ], color=TEAL, size=15, line_h=26)
    y += 14
    y = section(b, y, "③ 治理")
    y = card(b, y, [
        "SQL/索引/Outline/Plan Cache/自适应执行",
        "CCL/Resource Control/多租户/Thread Pool",
        "只读/ePQ/IMCI/Serverless/升配",
    ], color=AMBER, size=15, line_h=26)

    y = footer_box(b, y, [
        "不要 CPU 高就升配；先 SQL/锁/IO/连接/只读",
        "监控/诊断有版本/权限/参数前提；按官方",
        "治理后回归验证；保留诊断报告/复盘",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 慢 SQL 与性能洞察", "先看谁在耗资源，再看 SQL",
                  ["慢 SQL：执行 >1s；16KB 截断；慢日志/统计/明细",
                   "性能洞察：SQL 资源/次数/扫描行/耗时；最多近一月 7 天"])

    y = section(b, y, "① 排查路径")
    y = step(b, y, "① 慢 SQL",
             ">1s；按时间/节点/SQL ID；趋势/事件分布", BLUE)
    y = step(b, y, "② 统计/明细",
             "SQL 模板/次数/耗时；用户/客户端分布", BLUE)
    y = step(b, y, "③ 性能洞察",
             "内存≥8GB + performance_schema；资源消耗", TEAL)
    y = step(b, y, "④ SQL 诊断",
             "DAS 建议；可能>20s；索引/改写", TEAL)
    y = step(b, y, "⑤ 治理",
             "SQL 限流；自动 SQL 优化（索引建议/无锁建索引）", AMBER)
    y = step(b, y, "⑥ IMCI 提示",
             "执行>20s 且扫描>20万行；无列存节点时提示", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "慢日志有 16KB 截断；只看慢日志不够",
        "次数多总量高 vs 单次很慢：治理手段不同",
        "诊断建议要验证；自动索引需评估锁/空间/写入",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 稳定计划与资源隔离", "管住坏计划和突发流量",
                  ["计划：Outline / Plan Cache / 自适应执行",
                   "资源：CCL / Resource Control / 多租户 / Thread Pool"])

    y = section(b, y, "① 计划稳定性")
    y = card(b, y, [
        "Outline：固定索引/JOIN/变量；DBMS_OUTLN",
        "Plan Cache：OFF/AUTO/DEMAND/ENFORCE；统计/DDL 失效",
        "自适应：行列分流；有序索引选择",
    ], color=BLUE, size=15, line_h=26)
    y += 14
    y = section(b, y, "② 资源隔离")
    y = card(b, y, [
        "CCL：TYPE/SCHEMA/TABLE/KEYWORD/DIGEST；WAIT/REFUSE",
        "Resource Control：企业版；CPU 1~100%；需 Thread Pool",
        "多租户：resource_config + tenant；min_cpu=0 共享 / >0 独享",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "Outline 双刃剑；数据变后可能固定坏计划",
        "CCL 是 SQL 并发控制；Resource Control 是 CPU 限；别混",
        "版本/权限/参数限制多；先优化 SQL/索引",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · CPU 高排查", "先找根因，不要先加规格",
                  ["慢 SQL/坏计划/锁/并发/资源竞争 → 逐层定位",
                   "治理：SQL/索引/Outline/CCL/读写扩展/升配"])

    y = section(b, y, "① 排查顺序")
    y = step(b, y, "① 看全景",
             "集群/节点/代理；QPS/TPS/CPU/内存/连接/Redo", BLUE)
    y = step(b, y, "② 找 SQL",
             "慢 SQL/性能洞察/会话；SQL ID/模板/次数", BLUE)
    y = step(b, y, "③ 看计划",
             "EXPLAIN；索引/统计/扫描行/临时表/排序", TEAL)
    y = step(b, y, "④ 看锁/事务",
             "DAS 锁分析/SHOW ENGINE INNODB STATUS；长事务/MDL", AMBER)
    y = step(b, y, "⑤ 处置",
             "SQL/索引/Outline；CCL/资源控制；只读/ePQ/IMCI/Serverless", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "加规格可能掩盖坏 SQL；先定性再定量",
        "只读慢先分 LSN 回放 vs Buffer Pool 冷/存储读慢",
        "改动后看指标是否转移：CPU→IO/写/锁？",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 锁与 IO/存储排障", "死锁、MDL、锁等待、共享存储",
                  ["DAS 锁分析：最近死锁/全量死锁/事务阻塞/MDL",
                   "IO：Buffer Pool 命中、Redo/flush、Chunk、备份/DDL"])

    y = section(b, y, "① 排查顺序")
    y = step(b, y, "① 看锁现场",
             "processlist/innodb_trx/lock waits；INNODB STATUS", BLUE)
    y = step(b, y, "② 死锁",
             "DAS 经济/企业版；innodb_deadlock_detect/print_all_deadlocks", BLUE)
    y = step(b, y, "③ 事务阻塞/MDL",
             "8.0 performance_schema；5.6 不支持事务阻塞分析", TEAL)
    y = step(b, y, "④ IO 指标",
             "页读/写延迟；Buffer Pool；Redo；Chunk 分布", AMBER)
    y = step(b, y, "⑤ 处置",
             "SQL/索引/热点行/Blink Tree；限流；存储/备份错峰", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "死锁看事务顺序/索引/锁范围，不是只看日志",
        "MDL 等待常因长事务/慢查询；先清阻塞源",
        "共享存储 IO 与备份/DDL 错峰；P2/P5 指标",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 成本与告警", "先量化，再优化",
                  ["计算/存储/备份日志/代理/DTS；Serverless PCU",
                   "告警：集群/代理/节点/性能事件；阈值/沉默/通知"])

    y = section(b, y, "① 成本维度")
    y = step(b, y, "① 计算",
             "规格/只读数/Serverless PCU/ePQ/IMCI", BLUE)
    y = step(b, y, "② 存储",
             "数据/日志/临时空间；碎片/膨胀；冷数据归档", TEAL)
    y = step(b, y, "③ 备份日志",
             "一级/二级/日志保留；Redo 35~50MB/s 风险", TEAL)
    y = step(b, y, "④ 代理/DTS/网络",
             "代理规格/连接；DTS 增量；跨地域流量", AMBER,
             arrow_next=False)
    y += 14

    y = section(b, y, "② 告警要点")
    y = card(b, y, [
        "CPU/内存/连接/存储/Redo；慢 SQL/锁；备份/只读",
        "阈值+沉默周期+生效时间；回调/日志/MNS/FC",
        "性能洞察：内存≥8GB、performance_schema ON",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "不要只看计算；存储/备份/日志常被忽略",
        "Serverless 省成本≠无成本上限；PCU/存储/备份都计费",
        "先监控定位，再调参/扩规格；变更后验证",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-monitor-stack", fig1), ("fig2-slow-sql", fig2),
                     ("fig3-plan-resource", fig3), ("fig4-cpu-decision", fig4),
                     ("fig5-lock-io", fig5), ("fig6-cost", fig6)):
        svg_path = Path(f"/tmp/p8-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
