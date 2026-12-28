#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T7 内容配图（手机版，560px 逻辑宽）：DDL job、状态机、回填与 schema 版本。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-DDL与在线Schema变更-figs"


def layer_box(b, y, tag, title, desc, color, h=52, lw=74):
    b.append(rect(M, y, lw - 4, h, PAPER, LINE, r=8))
    b.append(txt(M + 10, y + h / 2 + 5, tag, 13, color, "600", family=M))
    b.append(rect(M + lw, y, 512 - lw, h, CARD, LINE, r=8))
    b.append(f'<rect x="{M+lw}" y="{y}" width="4" height="{h}" rx="2" fill="{color}"/>')
    b.append(txt(M + lw + 16, y + 21, title, 16, INK, "700"))
    b.append(txt(M + lw + 16, y + 41, desc, 13.5, SUB))
    return y + h


def fig1():
    b, y = header("图 1 · DDL 的一生", "从 SQL 到完成的 DDL job",
                  ["DDL 是异步 job：任何 TiDB 可提交，只有 owner 执行",
                   "提交 → 调度 → 状态机 → schema 版本同步 → 历史表"])

    y = section(b, y, "① 一条 DDL 的旅程")
    y = layer_box(b, y, "①", "SQL 提交流程",
                  "DDL Executor：构造 job（类型/参数/目标 schema）", BLUE)
    b.append(arrow(280, y, 280, y + 20, color=BLUE, sw=2))
    y += 20
    y = layer_box(b, y, "②", "JobSubmitter",
                  "批量写 mysql.tidb_ddl_job；etcd / 本地通知 owner", TEAL)
    b.append(arrow(280, y, 280, y + 20, color=TEAL, sw=2))
    y += 20
    y = layer_box(b, y, "③", "Owner scheduler",
                  "读 job 表；按 schemas / tables 检查冲突；选 worker", TEAL)
    b.append(arrow(280, y, 280, y + 20, color=TEAL, sw=2))
    y += 20
    y = layer_box(b, y, "④", "Worker 状态机",
                  "按 job.Type 执行回调；改 meta 并更新 schema 版本", PURPLE)
    b.append(arrow(280, y, 280, y + 20, color=PURPLE, sw=2))
    y += 20
    y = layer_box(b, y, "⑤", "WaitVersionSynced",
                  "等所有活跃 TiDB 的本地 schema 版本追上", AMBER)
    b.append(arrow(280, y, 280, y + 20, color=AMBER, sw=2))
    y += 20
    y = layer_box(b, y, "⑥", "完成 / 历史",
                  "job 标 done / synced；写入 tidb_ddl_history", AMBER)
    y += 18

    y = footer_box(b, y, [
        "单 owner：DDL 元数据推进串行，逻辑简单但要选主与续约",
        "状态机每步只做一件事，失败可回滚，owner 挂了可接管",
        "提交会话等 job，其他会话的读写继续：不是整表锁",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · ADD INDEX 状态机", "四种状态，不锁整张表",
                  ["索引从不可见到 public：delete-only → write-only → write-reorg → public",
                   "每步切换前等 schema 版本同步；读始终不使用未 public 的索引"])

    y = section(b, y, "① 状态与读写语义")
    y = rows_card(b, y, [
        ("delete-only", "写：只处理删除；读：不使用新索引"),
        ("write-only", "写：DML 维护新索引；读：仍不走新索引"),
        ("write-reorg", "写：继续维护；后台回填历史数据"),
        ("public", "读写都可用；优化器可见"),
    ], color=BLUE, title_size=16, desc_size=15, row_h=44)

    y = section(b, y, "② 切换的保障")
    y = card(b, y, [
        "每次切换 updateSchemaVersion + WaitVersionSynced",
        "读不会看到未回填完的索引；写按状态维护",
        "失败可回滚（add index 的回滚等价于 drop index）",
        "回填后满足条件会做新索引 ANALYZE，再转 public",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "写与读解耦：写按状态维护，读等 public 才使用",
        "切换的代价是版本同步与回填资源，不是全表锁",
        "delete-only 是起点：保证边界上删除/旧项处理不漏",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 回填", "历史数据怎么补进索引",
                  ["先按主键/Region 切范围，再切成批；每批一个事务或一个 ingest 任务",
                   "默认 fast reorg + dist task；失败从 checkpoint 继续"])

    y = section(b, y, "① 回填路径")
    y = step(b, y, "① 选择回填方式",
             "fast reorg + ingest 可用 → ingest；否则 txn-merge / txn", BLUE)
    y = step(b, y, "② 切范围",
             "按 Region / 主键范围切 reorg range；dist task 可分配到多节点", TEAL)
    y = step(b, y, "③ ingest 路径",
             "Lightning 生成 SST → 导入 TiKV（本地或云存储）", AMBER)
    y = step(b, y, "④ txn 路径",
             "reorg workers（默认 4）/ batch（默认 256）按事务回填", AMBER)
    y = step(b, y, "⑤ 记录检查点",
             "tidb_ddl_reorg / BackfillState；owner 切换后可恢复", PURPLE)
    y = step(b, y, "⑥ 收尾",
             "BackfillState → ReadyToMerge → public", TEAL, arrow_next=False)

    y = footer_box(b, y, [
        "默认 fast reorg ON；dist task ON（节点数默认不限）",
        "ingest 不可用会回退 txn-merge；不是所有环境都走 ingest",
        "回填期间写继续维护新索引；不阻塞普通读写",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · schema 版本与 lease", "所有 TiDB 一起换挡",
                  ["owner 把 schema 版本写到 etcd，等所有活跃节点追上",
                   "各节点 domain 刷新 schema；lease 默认 45s，过期必须重载"])

    y = section(b, y, "① 版本同步")
    y = step(b, y, "① 状态切换",
             "worker 更新表 meta，生成新的 SchemaDiff / 版本 V+1", BLUE)
    y = step(b, y, "② 写全局版本",
             "etcd 全局版本 + 各节点版本（DDLAllSchemaVersions）", TEAL)
    y = step(b, y, "③ 各节点刷新",
             "domain 在 lease 内刷新 schema（按 lease/2 检查）", TEAL)
    y = step(b, y, "④ owner 等待",
             "WaitVersionSynced 等所有活跃 TiDB 到 V+1", AMBER)
    y = step(b, y, "⑤ 本地租约",
             "schemaValidator 记录版本与 latestSchemaExpire（默认 45s）", PURPLE)
    y = step(b, y, "⑥ 卡住 / 隔离",
             "节点活着但不刷新 → owner 等待；失联节点被排除", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "schema 版本是同步屏障：版本没对齐，下一步不推进",
        "默认开启 metadata lock（tidb_enable_metadata_lock=true）",
        "owner TTL 60s；DDL job 状态与 schema 都在持久化存储里",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · owner 故障切换", "owner 挂了，DDL 会怎样？",
                  ["owner 通过 etcd session（默认 60s TTL）竞选与续约",
                   "失联 → 租约过期 → 新 owner → 重载 schema → 从 job 状态继续"])

    y = section(b, y, "① 故障与接管")
    y = step(b, y, "① 只有 owner 跑 DDL",
             "scheduler / worker 只在 owner 进程；其他节点只提交/读 schema", BLUE)
    y = step(b, y, "② 租约续期",
             "owner 持 etcd 会话；正常续约维持身份", TEAL)
    y = step(b, y, "③ owner 宕机",
             "会话 TTL 到期（默认 60s）后才能重新竞选", AMBER)
    y = step(b, y, "④ 新 owner 接管",
             "重载 schema；从 mysql.tidb_ddl_job 读 pending/running job", PURPLE)
    y = step(b, y, "⑤ 继续 / 回滚",
             "按 SchemaState / ReorgMeta / checkpoint 继续；状态机幂等", PURPLE)
    y = step(b, y, "⑥ 客户端",
             "DDL 语句等待/超时/重试；取消也由状态机在安全点处理", TEAL,
             arrow_next=False)

    y = footer_box(b, y, [
        "owner 挂了通常只是 DDL 变慢/超时，不会丢已提交 job",
        "schema 版本与 job 表持久化；新 owner 不会重跑已完成的状态",
        "排查 owner 先看 etcd / PD 与 owner lease，不要盲目重启全部 TiDB",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · DDL 排障", "DDL 卡住了，先看哪里",
                  ["先看 job 在什么状态，再看 owner、回填、schema 版本同步",
                   "常用：ADMIN SHOW DDL JOBS / JOB QUERIES；默认值放最后"])

    y = section(b, y, "① 按链路排查")
    y = step(b, y, "① 看 job",
             "ADMIN SHOW DDL JOBS：看 STATE / SCHEMA_STATE", BLUE)
    y = step(b, y, "② 看 owner",
             "谁是 owner；TiDB / etcd 是否正常；是否频繁换主", TEAL)
    y = step(b, y, "③ 看回填",
             "ingest 还是 txn-merge；dist task；worker/batch；磁盘 / S3", AMBER)
    y = step(b, y, "④ 看版本同步",
             "TiDB 节点活着但不刷新 schema → WaitVersionSynced 卡住", PURPLE,
             arrow_next=False)

    y = section(b, y, "② 常见原因")
    y = card(b, y, [
        "owner 挂了 / 租约异常；长事务 / MDL 等待；回填太慢；磁盘满",
        "fast reorg 回退 txn-merge；ingest 目录 / S3 不可用",
    ], color=AMBER, size=15, line_h=26)

    y = footer_box(b, y, [
        "schema lease 45s；owner TTL 60s；worker 4 / batch 256",
        "fast reorg ON；dist task ON；metadata lock 默认开",
        "CANCEL 只是标记，安全点才真正取消",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-ddl-lifecycle", fig1), ("fig2-add-index-states", fig2),
                     ("fig3-backfill", fig3), ("fig4-schema-version", fig4),
                     ("fig5-owner-failover", fig5), ("fig6-ddl-troubleshoot", fig6)):
        svg_path = Path(f"/tmp/t7-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
