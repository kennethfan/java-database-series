#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成数据库系列全局索引页配图（手机版）：MySQL → TiDB → PolarDB。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from mobile_fig import AMBER, BLUE, PURPLE, TEAL, knowledge_map, render  # noqa: E402

FIG_DIR = ROOT / "00-索引-figs"


def fig1():
    groups = [
        ("MySQL · 已完成 · 12 篇（5+7）", "InnoDB/索引 · SQL/优化器 · 事务/锁 · 复制/MGR", BLUE, [
            ("M1–M3 存储与索引", "页结构；B+树/聚簇索引；change buffer/AHI"),
            ("M4–M6 SQL 执行与优化", "执行全流程；优化器选错索引；索引失效"),
            ("M7–M10 事务与锁", "三种日志；MVCC/ReadView；锁体系；next-key"),
            ("M11–M12 复制与高可用", "主从复制/读写分离；MGR 与分库分表"),
        ]),
        ("TiDB · 已完成 · 10 篇（5+5）", "架构/TiKV · 分布式事务 · 优化器/PD · HTAP/迁移", TEAL, [
            ("T1–T2 架构与存储", "TiDB/TiKV/PD；计算存储分离；Region/Multi-Raft/RocksDB"),
            ("T3 分布式事务", "Percolator 2PC；TSO；乐观/悲观；冲突重试"),
            ("T4–T5 优化器与 PD", "统计/成本/索引；执行计划；PD 调度与高可用"),
            ("T6–T10 HTAP/DDL/备份/迁移", "TiFlash/MPP；DDL；BR/TiCDC；TiUP；MySQL 迁移"),
        ]),
        ("PolarDB for MySQL · 已完成 · 8 篇（5+3）", "计算存储分离 · PolarFS · 只读节点 · 高可用/迁移", AMBER, [
            ("P1–P2 架构与共享存储", "读写节点/只读节点；计算存储分离；PolarFS/IO 路径"),
            ("P3 只读节点与一致性读", "redo 回放；LSN/位点；会话与全局一致性"),
            ("P4–P5 事务/DDL/高可用", "InnoDB 兼容；事务与 DDL；多可用区；备份/PITR"),
            ("P6–P8 弹性/迁移/调优", "并行查询/Serverless；MySQL 迁移；监控与调优"),
        ]),
    ]
    return knowledge_map(
        "数据库系列 · 3 个子系列",
        ["已完成 3/3 子系列 · 30/30 篇 · 16.38 万字",
         "路线：MySQL → TiDB → PolarDB；每个子系列只保留一个入口：00-索引.html"],
        groups,
        ["合计：3/3 子系列 · 30/30 篇（100%）",
         "已交付 16.38 万字 · 180 张代码截图",
         "MySQL 12 + TiDB 10 + PolarDB 8 · 149 张内容配图"],
    )


if __name__ == "__main__":
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    svg_path = Path("/tmp/database-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
