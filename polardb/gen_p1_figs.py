#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P1 内容配图（手机版，560px 逻辑宽）：计算存储分离、共享存储与连接路由。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-架构与计算存储分离-figs"


def fig1():
    b, y = header("图 1 · PolarDB 架构", "计算存储分离：一份数据，多计算节点",
                  ["计算节点：SQL / InnoDB / Buffer Pool / 事务与锁",
                   "共享存储：PolarStore/PolarFS；Chunk 3 副本 + ParallelRaft"])

    y = section(b, y, "① 计算层")
    y = rows_card(b, y, [
        ("Primary", "读写；生成 Redo；Buffer Pool / 事务"),
        ("Read-only", "只读；回放 redo；Buffer Pool / 缓存"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=44)

    y = section(b, y, "② 共享存储层")
    y = card(b, y, [
        "PolarFS / PolarStore：Chunk Server + libpfs + PolarSwitch",
        "Chunk 3 副本；ParallelRaft；RDMA + NVMe",
        "数据文件与 Redo 在远端；元数据/内存状态在计算节点",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "只加只读节点：1 主 + 最多 15 只读；不拷数据",
        "只读节点通过 libpfs 挂载共享存储，按 Chunk 路由 IO",
        "主节点故障：只读节点可切换接管（RTO<10s / RPO=0）",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 为什么不用拷数据", "MySQL 主从 vs PolarDB 共享存储",
                  ["MySQL：每个从库一份数据 + binlog 逻辑复制",
                   "PolarDB：一份共享数据；只读节点回放 redo 更新内存"])

    y = section(b, y, "① MySQL 主从")
    y = card(b, y, [
        "主库：本地数据文件 + redo/binlog",
        "从库：再存一份数据；IO/SQL 线程回放 binlog",
        "加从库 → 全量拷贝 + 追日志",
    ], color=GREY, size=15, line_h=26)
    y += 14

    y = section(b, y, "② PolarDB 共享存储")
    y = card(b, y, [
        "主/只读：数据文件与 redo 都在共享存储",
        "只读节点：读同一份数据；回放 redo 更新 Buffer Pool",
        "加只读节点 → 只加计算节点，不拷数据",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "共享存储底层仍有 3 副本（不是没有副本）",
        "物理复制 vs 逻辑复制：重放 redo，不重新执行 SQL",
        "只读节点有内存状态：Buffer Pool / 事务 / 缓存",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 物理复制", "只读节点：从 redo 追内存状态",
                  ["主节点写 Redo 到共享存储；只读节点从共享存储读 Redo",
                   "回放修改 Buffer Pool 页/事务/缓存；不重新执行 SQL"])

    y = section(b, y, "① 一次物理复制")
    y = step(b, y, "① 主节点写 Redo",
             "事务提交前 WAL 落盘；Redo 在共享存储", BLUE)
    y = step(b, y, "② 共享存储复制",
             "Chunk 3 副本 + ParallelRaft；RDMA 返回", TEAL)
    y = step(b, y, "③ 只读节点读 Redo",
             "按 LSN / 位点从共享存储读取 redo", TEAL)
    y = step(b, y, "④ 回放 redo",
             "更新 Buffer Pool 的 Page、事务信息、缓存", AMBER)
    y = step(b, y, "⑤ 数据页读取",
             "命中 Buffer Pool；未命中通过 libpfs 读共享存储", AMBER)
    y = step(b, y, "⑥ 可见性",
             "位点 / 一致性级别决定读新或等 redo（P3）", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "共享存储只有一份 Redo：不再给只读节点额外写 binlog",
        "物理复制的延迟取决于 redo 回放与页面可见性",
        "MySQL 基线：log0write / log0recv / buf0flu / buf0rea 是理解起点",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 写路径与读路径", "一次写、一次读分别走哪",
                  ["写：SQL → InnoDB → redo 落共享存储 → 脏页后台刷",
                   "读：代理 → 只读节点 → Buffer Pool / 共享存储"])

    y = section(b, y, "① 写路径")
    y = step(b, y, "① 写请求进主节点",
             "主地址/集群地址写路由 → Primary；SQL/事务", BLUE)
    y = step(b, y, "② 生成 Redo + 脏页",
             "InnoDB 改 Buffer Pool 页；redo 先写", BLUE)
    y = step(b, y, "③ WAL 落盘 + 页回写",
             "提交等 redo 落盘；page cleaner 后台刷脏页", TEAL,
             arrow_next=False)
    y += 18

    y = section(b, y, "② 读路径")
    y = step(b, y, "④ 读请求进只读节点",
             "集群地址/只读地址 → Read-only（代理路由）", TEAL)
    y = step(b, y, "⑤ 查 Buffer Pool",
             "命中直接读；未命中 libpfs 读共享存储", AMBER)
    y = step(b, y, "⑥ 可见性检查",
             "回放位点 / 一致性级别；必要时等 redo（P3）", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "写必须在主节点；读可在只读节点（取决于地址/模式）",
        "页的 LSN/redo 位点决定只读节点能读到哪；不是自动最新",
        "代理负责读写分离；主地址绕过代理",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 连接路由与地址", "主地址 / 集群地址 / 自定义地址",
                  ["主地址：直连主节点，不经代理；主故障自动切新主",
                   "集群/自定义地址：经 PolarProxy，读写分离/负载均衡/一致性"])

    y = section(b, y, "① 三种地址")
    y = rows_card(b, y, [
        ("主地址", "1 个；直连主；读/写都到主；不经代理"),
        ("默认集群地址", "1 个；经代理；写→主、读→只读（自动分离）"),
        ("自定义地址", "最多 5 个；经代理；可配读写模式/负载均衡"),
    ], color=BLUE, title_size=16, desc_size=14, row_h=44)
    y += 14

    y = section(b, y, "② 代理能力与限制")
    y = card(b, y, [
        "一致性：最终 / 会话 / 全局；事务拆分仅中/强一致性",
        "连接池、连接保持、防闪断、过载保护",
        "事务内默认全走主；多语句/存储过程后续走主",
        "新增/重启只读节点只影响新连接，旧连接不自动迁移",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "主地址绕过代理，适合直连主/管理；一般业务用集群地址",
        "单节点自定义地址不作为生产（故障可能长时间不可用）",
        "读写模式地址：一个应用连接会对每个后端节点建连",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 生产连接与排障", "连接、读延迟、切换先看什么",
                  ["连接：地址/读写模式/一致性/连接池超时",
                   "排障：只读 redo 回放、Buffer Pool、共享存储、代理"])

    y = section(b, y, "① 排查顺序")
    y = step(b, y, "① 连接地址",
             "主/集群/自定义；模式；一致性级别", BLUE)
    y = step(b, y, "② 只读延迟",
             "redo 回放位点；Buffer Pool 命中；冷启动", TEAL)
    y = step(b, y, "③ 共享存储/代理",
             "IOPS / 带宽 / 队列；代理连接数 / CPU / 路由", AMBER)
    y = step(b, y, "④ 主节点/切换",
             "事务 / 锁 / CPU；RTO<10s；备份快照", PURPLE,
             arrow_next=False)
    y += 16

    y = section(b, y, "② 关键数字")
    y = card(b, y, [
        "1 主 + 最多 15 只读；1 主地址 + 默认集群 + 最多 5 自定义",
        "3 副本 + ParallelRaft；RDMA；RTO<10s / RPO=0",
        "MySQL 5.6/5.7/8.0 兼容；代理规格：通用 1/6、独享 1/4",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "新只读节点/重启只影响新连接；旧连接需重连才迁移",
        "只读模式最大连接数≈所有只读节点之和；读写模式受单节点限制",
        "不要用单节点自定义地址承载生产",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-architecture", fig1), ("fig2-no-copy", fig2),
                     ("fig3-physical-replication", fig3), ("fig4-write-read", fig4),
                     ("fig5-routing-endpoints", fig5), ("fig6-ops", fig6)):
        svg_path = Path(f"/tmp/p1-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
