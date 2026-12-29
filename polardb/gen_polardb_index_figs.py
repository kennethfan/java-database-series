#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 PolarDB 索引页配图（手机版）：8 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("架构与存储", "计算存储分离 · PolarFS/PolarStore", BLUE, [
            ("① 架构与计算存储分离", "1主+15读 · 共享存储 · 物理复制"),
            ("② 共享存储 PolarFS 与 IO", "libpfs/PolarSwitch · ParallelRaft"),
        ]),
        ("只读与事务", "redo 回放 · 2PL+MVCC", TEAL, [
            ("③ 只读节点与一致性读", "LSN · 四种一致性 · 代理路由"),
            ("④ 事务、锁与 DDL 兼容", "锁分片 · PolarTrans · 热点行/Blink"),
        ]),
        ("高可用与弹性", "多 AZ · 半同步 · ePQ/Serverless", AMBER, [
            ("⑤ 高可用与备份恢复", "切换 · 备份/PITR · 多 AZ"),
            ("⑥ 弹性扩展与并行查询", "ePQ · PCU · Limitless 多主"),
        ]),
        ("迁移与运维", "MySQL 迁移 · 排障方法", PURPLE, [
            ("⑦ MySQL 迁移与兼容性", "克隆/升级 · DTS · 割接/回滚"),
            ("⑧ 运维监控与性能调优", "慢 SQL · 锁/IO · 资源/成本"),
        ]),
    ]
    return knowledge_map(
        "PolarDB for MySQL 8 篇",
        ["计算存储 → IO → 一致性 → 事务/高可用",
         "→ 弹性/迁移 → 监控调优；共享存储主线"],
        groups,
        ["PolarDB MySQL 内核闭源；官方文档 2026-12-28 读取",
         "MySQL 8.0.40 公共基线 · 8 篇 · 约 4.64 万字",
         "48 张代码截图 · 48 张内容配图"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/polardb-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
