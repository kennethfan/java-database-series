#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P3 内容配图（手机版，560px 逻辑宽）：只读节点回放、LSN 与一致性级别。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-只读节点与一致性读-figs"


def fig1():
    b, y = header("图 1 · 只读节点回放", "共享数据，物理复制内存",
                  ["共享存储：一份数据 + redo；主节点写，只读节点读",
                   "只读节点回放 redo → 更新 Buffer Pool / 事务状态 / 缓存"])

    y = section(b, y, "① 只读节点怎么追")
    y = step(b, y, "① 主节点写 redo",
             "事务提交前 WAL 落共享存储；记录 LSN", BLUE)
    y = step(b, y, "② 只读节点读 redo",
             "按 LSN / 位点从共享存储读 redo", TEAL)
    y = step(b, y, "③ 回放 redo",
             "更新 Buffer Pool 页、事务信息、缓存", TEAL)
    y = step(b, y, "④ 读共享页",
             "命中 Buffer Pool；未命中 libpfs 读共享存储", AMBER)
    y = step(b, y, "⑤ 代理追踪 LSN",
             "各节点已应用 LSN；用于一致性读路由", PURPLE)
    y = step(b, y, "⑥ 返回读",
             "在满足一致性级别的节点上执行", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "数据共享，但内存状态各节点自己维护",
        "只读节点不拷贝数据；redo 回放是复制核心",
        "Buffer Pool 冷热与 LSN 落后是两回事",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · LSN 与滞后", "主节点 LSN0，只读追到哪",
                  ["LSN：日志序号；代理追踪各节点 applied LSN",
                   "Session LSN 按会话记录；全局一致性看主最新 LSN0"])

    y = section(b, y, "① 三条 LSN 水位")
    y = rows_card(b, y, [
        ("Primary", "LSN0（最新）；提交写 redo"),
        ("RO-1", "applied LSN = LSN0 → 可读最新"),
        ("RO-2", "applied LSN = LSN0 - N → 落后"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=44)
    y += 14

    y = section(b, y, "② 代理怎么用")
    y = card(b, y, [
        "Session 一致性：节点 LSN ≥ Session LSN 才发读；否则等",
        "全局一致性：等至少 1 个 RO 到 LSN0；超时回主/报错",
    ], color=TEAL, size=15, line_h=27)

    y = footer_box(b, y, [
        "LSN 落后 = redo 还没回放；Buffer Pool 冷 = 缓存未命中",
        "等待有超时：ConsistTimeout 默认 20ms",
        "全局一致性不是等所有 RO",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 四种一致性级别", "保证什么，代价是什么",
                  ["最终 / 会话 / 全局 / 全局（高性能模式）",
                   "越高越可能等待或回主；官方推荐会话一致性"])

    y = section(b, y, "① 级别对照")
    y = rows_card(b, y, [
        ("最终一致性", "不等待；可能读旧；尽量分担只读"),
        ("会话一致性", "Session LSN；同会话写后读；推荐默认"),
        ("全局一致性", "等至少 1 个 RO 到 LSN0；超时回主/报错"),
        ("全局（高性能）", "PolarTrans CTS + RDMA；内核级强一致；5.6 不支持"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=46)

    y = footer_box(b, y, [
        "一致性级别只影响通过代理的读请求；DDL/DML 等仍走主",
        "全局一致性超时策略：0 回主 / 1 报错",
        "所有一致性都基于异步物理复制（一般毫秒级）",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 会话 vs 全局", "两种 LSN 等待，两种问题",
                  ["会话一致性：每个连接记 Session LSN；解决同会话写后读",
                   "全局一致性：拿主最新 LSN0 等 RO；解决跨连接/连接池因果"])

    y = section(b, y, "① 写后读怎么保证")
    y = step(b, y, "① 写事务提交",
             "主节点写 redo；Session LSN 前进", BLUE)
    y = step(b, y, "② 同会话读",
             "代理比较 Session LSN 与 RO applied LSN", TEAL)
    y = step(b, y, "③ 跨会话/连接池",
             "业务依赖跨连接；Session LSN 不覆盖", AMBER)
    y = step(b, y, "④ 全局读",
             "向主要 LSN0（批量优化）；等至少 1 个 RO 到 LSN0", AMBER)
    y = step(b, y, "⑤ 超时/选路",
             "ConsistTimeout 20ms；回主或超时错误", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "会话一致性绑定数据库连接，不是业务线程",
        "连接池复用连接时，需要全局一致性/高性能模式/强制主",
        "用连接池的事务拆分要按官方说明开启",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 代理路由规则", "哪些读能到只读",
                  ["写/DDL/事务内/临时表/多语句/用户变量/存储过程…→主",
                   "非事务读、只读事务 → 只读或主（看主库是否接受读）"])

    y = section(b, y, "① 强制主节点")
    y = card(b, y, [
        "写/DDL/事务内（未拆分）→ 主",
        "UDF/存储过程/LOCK/多语句/临时表 → 主",
        "last_insert_id()/用户变量/binlog dump → 主",
        "非事务读/只读事务 → 只读或主（看主库是否接受读）",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② Hint 与健康检查")
    y = card(b, y, [
        "FORCE_MASTER 优先级最高；CLI 加 -c",
        "只读地址：只读模式不写，binlog dump 固定 RO",
        "节点宕机/延迟超阈值 → 暂不分配读；恢复自动纳回",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "事务拆分仅会话/全局一致性下支持；默认事务全走主",
        "Multi Statements/存储过程后后续请求回主，需重连",
        "新增/重启只读节点只影响新连接",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 一致性排障", "读旧、超时、压力大看哪",
                  ["先看一致性级别/连接/路由，再看 LSN 与缓存",
                   "LSN 落后 ≠ Buffer Pool 冷；超时可能回主/报错"])

    y = section(b, y, "① 排查顺序")
    y = step(b, y, "① 读旧值",
             "最终一致性？跨连接？LSN 落后？事务拆分？", BLUE)
    y = step(b, y, "② 一致性超时",
             "ConsistTimeout；RO 回放；存储/网络/写压力", TEAL)
    y = step(b, y, "③ 主节点压力",
             "超时回主/强制主/事务拆分/Hint 太多", AMBER)
    y = step(b, y, "④ 只读延迟",
             "LSN 正常但 Buffer Pool 冷/共享存储读慢", PURPLE,
             arrow_next=False)
    y += 14

    y = section(b, y, "② 关键默认")
    y = card(b, y, [
        "ConsistTimeout=20ms；范围 0~60000",
        "Action=0 回主；1 报超时错误",
        "会话一致性推荐；全局等 ≥1 个 RO",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "FORCE_MASTER/START TRANSACTION READ ONLY 显式控制路由",
        "新只读节点需重连才接流量；健康检查会摘除慢节点",
        "跨连接因果：全局一致性/高性能模式/强制主",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-replay", fig1), ("fig2-lsn-lag", fig2),
                     ("fig3-consistency-levels", fig3), ("fig4-session-global", fig4),
                     ("fig5-routing-rules", fig5), ("fig6-ops", fig6)):
        svg_path = Path(f"/tmp/p3-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
