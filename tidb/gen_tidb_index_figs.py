#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 TiDB 索引页配图（手机版）：10 篇知识地图。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import AMBER, BLUE, PURPLE, RED, TEAL, knowledge_map, render  # noqa: E402

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "00-索引-figs"


def fig1():
    groups = [
        ("架构与存储", "三块积木 · Region/Multi-Raft", BLUE, [
            ("① 整体架构", "SQL/TiKV/PD；表 → KV；Coprocessor"),
            ("② TiKV 与 Multi-Raft", "Region · Raft · RocksDB · MVCC"),
        ]),
        ("事务与调度", "2PC/TSO · PD 高可用", TEAL, [
            ("③ Percolator 2PC 与 TSO", "primary · start_ts/commit_ts"),
            ("⑤ PD 调度与高可用", "TSO · 心跳 · 调度 · Placement"),
        ]),
        ("优化与运维", "代价/执行 · 慢 SQL 排查", AMBER, [
            ("④ 优化器与执行引擎", "统计 · 代价 · Chunk · 下推"),
            ("⑨ 运维监控与调优", "慢日志 · 指标 · GC/内存 · 排障"),
        ]),
        ("HTAP 与数据变更", "TiFlash · DDL · 备份/CDC", PURPLE, [
            ("⑥ TiFlash 与 MPP", "Learner · DeltaMerge · Exchange"),
            ("⑦ DDL 与 Online Schema", "owner · 状态机 · 回填"),
            ("⑧ 备份恢复与 CDC", "BR · PITR · TiCDC · safepoint"),
        ]),
        ("兼容与迁移", "MySQL 边界 · 迁移工具", RED, [
            ("⑩ MySQL 兼容与迁移", "RR=SI · DM · Dumpling+Lightning"),
        ]),
    ]
    return knowledge_map(
        "TiDB 子系列 10 篇",
        ["架构/存储 → 事务/调度 → 优化/运维", "→ HTAP/DDL/备份 → MySQL 兼容与迁移"],
        groups,
        ["源码版本：v8.5.8（TiDB/TiKV/PD/TiFlash/TiFlow）",
         "10 篇 · 约 5.94 万字 · 60 张代码截图 · 60 张内容配图"],
    )


if __name__ == "__main__":
    svg_path = Path("/tmp/tidb-index-mobile.svg")
    svg_path.write_text(fig1(), encoding="utf-8")
    render(svg_path, FIG_DIR / "fig1-map.png", FIG_DIR / "web" / "fig1-map.jpg")
