#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T8 内容配图（手机版，560px 逻辑宽）：BR 备份恢复、PITR、GC 安全点与 TiCDC。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "08-备份恢复与CDC-figs"


def fig1():
    b, y = header("图 1 · 快照备份与恢复", "SST 搬运：备份与恢复",
                  ["BR 取 backupTS 的 MVCC 快照；TiKV 扫 Region 生成 SST 写到存储",
                   "BackupMeta 记 schema / SST / 校验和；restore 先建表再 ingest SST"])

    y = section(b, y, "① 备份")
    y = step(b, y, "① 取 backupTS",
             "BR 向 PD 取 TSO；检查 GC safepoint 并注册 service safepoint", BLUE)
    y = step(b, y, "② 建范围与 meta",
             "BuildBackupRangeAndSchema；MetaWriter 写 BackupMeta / DDL", BLUE)
    y = step(b, y, "③ 发 Backup RPC",
             "BR 向 TiKV 发 BackupRequest：Region + backupTS + 存储后端", TEAL)
    y = step(b, y, "④ TiKV 扫 SST",
             "按 CF 扫 MVCC 快照；SST 直写对象存储 / 本地", TEAL)
    y = step(b, y, "⑤ 汇总与校验",
             "数据文件 / checksum 写入 meta；checkpoint 支持续传", PURPLE)

    y = step(b, y, "⑥ restore",
             "读 meta → 建 schema → 下载/ingest SST → 校验/统计", AMBER, arrow_next=False)

    y = footer_box(b, y, [
        "快照不锁写：读 backupTS 的 MVCC 快照，靠 GC safepoint 保活",
        "默认：backup 并发 4/TiKV 节点；restore 并发 128；checksum 开",
        "BackupMeta 可分片（128 MiB）；增量快照用 lastbackupts",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 日志备份", "TiKV 写文件，BR 算检查点",
                  ["backup-stream 观察 Region 变更，把行/DDL 写入临时文件并上传",
                   "BR CheckpointAdvancer 查各 TiKV 的 last flush TS，推进全局 checkpoint"])

    y = section(b, y, "① 一条日志的旅程")
    y = step(b, y, "① 创建日志任务",
             "br log start：写任务信息、注册 GC safepoint；TiKV 开始观察", BLUE)
    y = step(b, y, "② 收集变更",
             "backup-stream observer 捕获 Region 变更；写入临时文件", TEAL)
    y = step(b, y, "③ flush 上传",
             "max_flush_interval 3min；5s tick；80% 触发；上传 SST/meta", TEAL)
    y = step(b, y, "④ 收集 flush TS",
             "Advancer 向 TiKV 查 GetLastFlushTSOfRegion", AMBER)
    y = step(b, y, "⑤ 全局 checkpoint",
             "合并得到全局 checkpoint；写日志备份 metadata", AMBER)
    y = step(b, y, "⑥ 恢复入口",
             "restore point 按范围读取日志，重放到目标 TS", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "日志备份是持续变更流，不是 binlog 事务流",
        "checkpoint 决定能恢复到哪一刻；flush 越勤 RPO 越小、开销越大",
        "startTS 必须晚于全量备份基线，且不被 GC 越过",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · PITR 时间线", "全量 + 日志，回到任意时刻",
                  ["全量备份是基线；日志备份从 startTS 起持续保存变化",
                   "restore point = 恢复全量到 backupTS + 重放日志到 restored-ts"])

    y = section(b, y, "① 时间轴")
    y = step(b, y, "① T1：全量备份",
             "BR snapshot：backupTS=T1 的数据 + schema + meta", BLUE)
    y = step(b, y, "② T2：开启日志备份",
             "br log start --start-ts；TiKV 开始把变更写入日志", TEAL)
    y = step(b, y, "③ T1..T*：持续变化",
             "TiKV flush 文件并上传；BR advancer 推进全局 checkpoint", TEAL)
    y = step(b, y, "④ T*：误删/故障",
             "目标恢复时刻 restored-ts 必须在日志覆盖范围内", AMBER)
    y = step(b, y, "⑤ 恢复全量",
             "br restore point 先恢复 T1 的 BR 全量", PURPLE)
    y = step(b, y, "⑥ 重放日志",
             "重放 (T1, T*] 的变更；GC safepoint 不能越过日志起点", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "RPO 取决于日志 flush/checkpoint；RTO 取决于全量与重放量",
        "日志备份不等于增量快照：它是持续变化流",
        "定期做 PITR 演练；确认 restored-ts 可达、日志未过期",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · GC safepoint", "备份与 CDC 的保命线",
                  ["PD 维护全局 GC safepoint；BR / TiCDC 注册 service safepoint（ID + TTL）",
                   "GC 只能推进到所有 safepoint 的最小值；TTL 过期任务会失败"])

    y = section(b, y, "① 谁在保")
    y = card(b, y, [
        "全局 GC safepoint：TiDB/TiKV 清理旧 MVCC 的边界",
        "Service safepoint：BR、日志备份、TiCDC 各自注册，带 TTL",
        "TTL 续期：任务存活期间定期 UpdateServiceGCSafePoint",
    ], color=BLUE, size=15, line_h=27)
    y += 16

    y = section(b, y, "② 谁用到")
    y = step(b, y, "BR 快照",
             "backupTS 之前的版本不能 GC；默认 TTL 5min / checkpoint 72min", TEAL)
    y = step(b, y, "BR 日志",
             "startTS 起的变化要保留；start TTL 30min / pause 24h", TEAL)
    y = step(b, y, "TiCDC",
             "每个 upstream 取 min(checkpointTs) - 1；owner 持续更新", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "任务停了但 TTL 未过期，GC 仍被挡住；TTL 过期后 GC 会追上",
        "GC 越过安全点 → 备份/CDC 失败，需要重新全量/调整恢复点",
        "磁盘上涨先查是否有被遗忘的 safepoint",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · TiCDC 数据流", "不靠 binlog 的变更流",
                  ["TiKV CDC observer 从 Raft apply 的写批次提行变更 + resolved_ts",
                   "TiCDC puller → sorter → sink → checkpoint；owner 调度表与 GC 安全点"])

    y = section(b, y, "① 变更怎么流")
    y = step(b, y, "① TiKV CDC observer",
             "on_batch：从 CmdBatch 提 Put/Delete/Commit 事件", BLUE)
    y = step(b, y, "② gRPC 到 TiCDC",
             "puller 订阅 Region；接收 KV 事件与 Resolved 事件", BLUE)
    y = step(b, y, "③ sorter 排序",
             "按表 / commitTs 排序；DDL 走 DDL puller / ddlManager", TEAL)
    y = step(b, y, "④ sink",
             "MySQL / Kafka / 对象存储；DDL sink 执行表结构变更", TEAL)
    y = step(b, y, "⑤ checkpoint",
             "每表 checkpointTs 推进；owner 聚合 changefeed checkpoint", AMBER)
    y = step(b, y, "⑥ 调度 / 安全点",
             "capture 选主、分表；GC = min checkpointTs - 1", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "无 binlog / 触发器：变更来自 TiKV 内部 CDC",
        "默认 at-least-once，故障可能重放；需要一致用 redo（1s / 64MB）",
        "DDL 等表 checkpoint 追上 commitTs 后才执行",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 备份/CDC 排障", "先看安全点和延迟",
                  ["BR：GC safepoint、存储权限、checkpoint；PITR 看日志覆盖",
                   "TiCDC：checkpoint lag、resolvedTs、sink 延迟、redo / GC"])

    y = section(b, y, "① 按链路排查")
    y = step(b, y, "① BR 快照",
             "CheckGCSafePoint；backupTS 是否太老；S3 权限 / 带宽", BLUE)
    y = step(b, y, "② BR 日志 / PITR",
             "log 状态；startTS / restored-ts；flush / checkpoint；GC", TEAL)
    y = step(b, y, "③ TiCDC",
             "checkpoint lag；长事务 / resolve lock；sink 慢；表调度", AMBER)
    y = step(b, y, "④ GC / 磁盘",
             "哪些 safepoint 在挡 GC；任务是否已停但 TTL 未过期", PURPLE,
             arrow_next=False)
    y += 18

    y = section(b, y, "② 关键默认")
    y = card(b, y, [
        "BR：backup 4 / restore 128 / checksum 开 / TTL 5min(72min)",
        "日志：max flush 3min / start TTL 30min / pause 24h",
        "TiCDC：GC = min checkpointTs - 1；redo 1s / 64MB",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "任务状态和 safepoint 要分开看：进程活着不等于安全点正常",
        "恢复失败先看恢复点是否被 GC 越过、日志是否连续",
        "PITR 要演练；CDC 要确认下游幂等与 redo 需求",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-snapshot-backup-restore", fig1), ("fig2-log-backup", fig2),
                     ("fig3-pitr-timeline", fig3), ("fig4-gc-safepoint", fig4),
                     ("fig5-cdc-pipeline", fig5), ("fig6-cdc-troubleshoot", fig6)):
        svg_path = Path(f"/tmp/t8-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
