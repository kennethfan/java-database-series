#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P4 内容配图（手机版，560px 逻辑宽）：提交、锁系统、热点行、Blink Tree 与 DDL。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-事务锁与DDL兼容-figs"


def fig1():
    b, y = header("图 1 · 事务提交与共享存储", "提交：Redo 先落盘，RO 回放",
                  ["InnoDB：改页/Undo/Redo → WAL 落盘 → 提交释放锁",
                   "PolarDB：Redo 写共享存储；RO 回放 redo；binlog 走逻辑用途"])

    y = section(b, y, "① 一次提交")
    y = step(b, y, "① 执行 DML",
             "加行锁；改 Buffer Pool 页；写 Undo/Redo", BLUE)
    y = step(b, y, "② Redo 落盘",
             "提交前 WAL；共享存储；只读节点可读", TEAL)
    y = step(b, y, "③ binlog（如开）",
             "按 MySQL 兼容顺序写 binlog（下游/订阅用途）", AMBER)
    y = step(b, y, "④ 提交 / 释放锁",
             "事务状态更新；锁释放；Undo 供 MVCC/回滚", AMBER)
    y = step(b, y, "⑤ RO 回放",
             "只读节点回放 redo → 更新 Buffer Pool/事务状态", PURPLE)
    y = step(b, y, "⑥ 下游",
             "binlog 给下游逻辑订阅；RO 不依赖 binlog", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "共享存储改变 Redo/数据落点，不改变提交/锁语义",
        "WAL 先于脏页：提交等 Redo；页后台刷（P2）",
        "binlog 与 redo 分工：一个逻辑用途、一个物理复制/恢复",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 2PL 与分片锁系统", "读走 MVCC，写走 2PL",
                  ["读：快照（ReadView/Undo）；写：表锁/记录锁/谓词锁",
                   "Partitioned Lock System：lock_sys 拆成多个 LockSysShard"])

    y = section(b, y, "① 并发控制")
    y = card(b, y, [
        "读：MVCC 快照；读写不互阻",
        "写：2PL 锁；行/表/谓词锁；写写冲突排队",
        "冲突检查：lock_rec_other_has_conflicting（基线）",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 锁系统分片")
    y = card(b, y, [
        "lock_sys → 多个 LockSysShard",
        "每个 Shard 独立局部 mutex；打散全局争用",
        "锁语义不变；等待/死锁检测照旧",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "MVCC 不解决写写冲突；高并发写仍看锁",
        "分片是竞争扩展，不是换锁协议",
        "热点行锁冲突是秒杀场景的根因（下页）",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 热点行优化", "同键更新，分组流水线",
                  ["自动识别 autocommit / commit_on_success 的更新",
                   "按主键/唯一键 Hash 分组；Leader/Follower + Row Cache"])

    y = section(b, y, "① 一条更新的流水线")
    y = step(b, y, "① 识别",
             "更新标记 autocommit / commit_on_success", BLUE)
    y = step(b, y, "② Hash 分组",
             "按主键/唯一键分桶；按到达顺序分组", TEAL)
    y = step(b, y, "③ Leader 执行",
             "Leader 遍历索引/持锁；更新 Row Cache", TEAL)
    y = step(b, y, "④ Follower 复用",
             "Follower 不等待锁；从 Row Cache 取新行", AMBER)
    y = step(b, y, "⑤ 双组流水线",
             "组1 提交时组2 收集；交替并行", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "官方口径：单热点行 8 核场景提升近 64 倍",
        "只适用于特定更新语义/场景；长事务/跨行不适用",
        "收益：减少锁等待 + 减少重复索引遍历",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · Blink Tree", "SMO 不阻塞读",
                  ["传统 B+Tree：同一时刻一个 SMO；阻塞该分支读",
                   "PolarDB：多 SMO 并发；Ladder Latch 逐层加锁；后继链接"])

    y = section(b, y, "① B+Tree vs Blink Tree")
    y = step(b, y, "① B+Tree SMO",
             "Page Split/Merge；传统全局/分支加锁", BLUE)
    y = step(b, y, "② 前序问题",
             "同一 B+Tree 一次一个 SMO；SMO 分支读被阻塞", BLUE)
    y = step(b, y, "③ Blink Tree",
             "节点后继链接；Split 中间状态也能找到正确子节点", TEAL)
    y = step(b, y, "④ Ladder Latch",
             "逐层加锁/放锁；修改一层再上一层", AMBER)
    y = step(b, y, "⑤ 并发 SMO",
             "不同分支可多个 SMO；读不被 SMO 阻塞", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "官方口径：交易场景读写性能提升约 20%",
        "索引结构/锁协议更复杂；需正确性验证",
        "热点页/SMO 密集场景收益更明显",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · DDL、MDL 与只读节点", "主节点改结构，RO 也要看见",
                  ["DDL 只由主节点执行；代理把 DDL 路由到主",
                   "MDL 协调 DDL/DML；Online DDL（INSTANT/INPLACE/COPY）"])

    y = section(b, y, "① 一次 DDL")
    y = step(b, y, "① DDL 到主节点",
             "代理/连接路由；DDL 不在 RO 执行", BLUE)
    y = step(b, y, "② MDL",
             "获取元数据锁；与长事务/慢查询可能互等", BLUE)
    y = step(b, y, "③ Inplace alter",
             "ha_innobase::inplace_alter_table（基线）", TEAL)
    y = step(b, y, "④ 元数据/数据变更",
             "数据字典/表结构；数据页/redo 在共享存储", AMBER)
    y = step(b, y, "⑤ RO schema 同步",
             "只读节点必须用新 schema 读新页", PURPLE)
    y = step(b, y, "⑥ 备份/只读",
             "大表 DDL 与备份/RO 扩容错峰", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "DDL 兼容 MySQL 8.0 语义（MDL/Online DDL）",
        "只读节点 schema 不一致会读错；由内核同步（闭源）",
        "DDL 期间看 MDL 等待、RO 状态、IO/CPU",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 事务/锁/DDL 排障", "写慢、锁等、DDL 卡看哪",
                  ["写慢：锁冲突/热点行/大事务/Redo/fsync",
                   "DDL：MDL 等长事务、Online DDL 成本、RO schema"])

    y = section(b, y, "① 排查顺序")
    y = step(b, y, "① 锁等待",
             "行锁/表锁/谓词锁；热点行；死锁", BLUE)
    y = step(b, y, "② 事务/提交",
             "事务大小；Redo/fsync；binlog；锁释放", TEAL)
    y = step(b, y, "③ 索引维护",
             "SMO 热点；Blink Tree 收益；B+Tree 读阻塞", AMBER)
    y = step(b, y, "④ DDL 卡点",
             "MDL 等待；大表重建；RO schema/备份", PURPLE,
             arrow_next=False)
    y += 14

    y = section(b, y, "② 关键事实")
    y = card(b, y, [
        "2PL+MVCC；锁分片；PolarTrans CTS",
        "热点行 64× / Blink Tree 20%（官方口径）",
        "DDL：MDL + INSTANT/INPLACE/COPY",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "热点行优化有适用条件；不要当通用加速",
        "DDL 前查长事务/备份窗口/RO 状态",
        "只读节点复制看 redo LSN，不看 binlog",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-commit", fig1), ("fig2-lock-system", fig2),
                     ("fig3-hot-row", fig3), ("fig4-blink-tree", fig4),
                     ("fig5-ddl-mdl", fig5), ("fig6-ops", fig6)):
        svg_path = Path(f"/tmp/p4-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
