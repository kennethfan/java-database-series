#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T2 内容配图（手机版，560px 逻辑宽）：TiKV 存储、Multi-Raft 与读写路径。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card,
                        section, step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-TiKV存储与Multi-Raft-figs"


def layer_box(b, y, tag, title, desc, color, h=54, lw=74):
    """带左侧标签的横条：请求链路一层。"""
    b.append(rect(M, y, lw - 4, h, PAPER, LINE, r=8))
    b.append(txt(M + 10, y + h / 2 + 5, tag, 13, color, "600", family=M))
    b.append(rect(M + lw, y, 512 - lw, h, CARD, LINE, r=8))
    b.append(f'<rect x="{M+lw}" y="{y}" width="4" height="{h}" rx="2" fill="{color}"/>')
    b.append(txt(M + lw + 16, y + 21, title, 16, INK, "700"))
    b.append(txt(M + lw + 16, y + 41, desc, 13.5, SUB))
    return y + h


def fig1():
    b, y = header("图 1 · TiKV 节点内部", "一个 TiKV 节点里的四层",
                  ["gRPC 请求 → 事务调度 / MVCC → Raftstore → 引擎",
                   "Raftstore 管复制与一致性；引擎管落盘"])

    y = section(b, y, "① 从请求到落盘")
    y = layer_box(b, y, "入口", "gRPC 服务（src/server/service/kv.rs）",
                  "kv_get / kv_prewrite / kv_commit / kv_scan", BLUE)
    b.append(arrow(280, y, 280, y + 26, color=BLUE, sw=2))
    y += 26

    y = layer_box(b, y, "事务层", "Storage：Scheduler + MVCC",
                  "latch 按 key 互斥 → MvccTxn 修改 default/lock/write", TEAL)
    b.append(arrow(280, y, 280, y + 36, color=TEAL, sw=2))
    b.append(txt(294, y + 14, "写：async_write", 12.5, TEAL))
    b.append(txt(294, y + 30, "读：async_snapshot", 12.5, TEAL))
    y += 36

    y = layer_box(b, y, "Raft", "Store FSM → Peer FSM → Apply FSM",
                  "每 Region 一组 Raft；propose → 复制 → commit → apply", PURPLE)
    b.append(arrow(280, y, 280, y + 32, color=PURPLE, sw=2))
    b.append(txt(294, y + 20, "apply：写 RocksDB", 12.5, PURPLE))
    y += 32

    y = layer_box(b, y, "引擎", "RocksDB + Raft 日志",
                  "数据：default/lock/write；日志：raft CF / Raft Engine", AMBER)

    y += 16
    y = footer_box(b, y, [
        "写：Raft 多数派接受日志（committed）+ Leader apply 后返回成功",
        "读：先确认够新的 Leader（lease / ReadIndex），再等 applied 追上",
        "PD 不在数据路径上：给路由与调度，TiKV 用心跳汇报 Region/Store",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · Multi-Raft", "3 个节点，3 个 Region，各自一组 Raft",
                  ["每个 Region 3 副本：1 Leader + 2 Follower",
                   "Leader 分散在不同节点；各自独立选举、复制、apply"])

    y = section(b, y, "① 三个 Region 的 Leader 分布（示意）")
    y = rows_card(b, y, [
        ("Region 1 [t100, t100_r1)", "Leader TiKV-A · Follower TiKV-B / TiKV-C"),
        ("Region 2 [t100_r1, t100_r3)", "Leader TiKV-B · Follower TiKV-A / TiKV-C"),
        ("Region 3 [t100_r3, t101)", "Leader TiKV-C · Follower TiKV-A / TiKV-B"),
    ], color=BLUE, title_size=17, desc_size=15, row_h=48)

    y = section(b, y, "② 同一个节点上有多个 Peer")
    y = card(b, y, [
        "TiKV-A：R1 Leader、R2 Follower、R3 Follower",
        "TiKV-B：R1 Follower、R2 Leader、R3 Follower",
        "TiKV-C：R1 Follower、R2 Follower、R3 Leader",
    ], color=TEAL, size=16.5, line_h=26)

    y = section(b, y, "③ 多数派与各自的状态机")
    y = step(b, y, "3 副本 = 1 Leader + 2 Follower",
             "Leader 自己 1 份 + 任一 Follower 1 份 = 2 份即多数派", TEAL)
    y = step(b, y, "写：多数派日志落盘",
             "Leader 提交并 apply 后返回；Follower 稍后 apply", AMBER)
    y = step(b, y, "挂 1 个没事",
             "2/3 仍可提交；Leader 挂了由 Raft 重选", TEAL, arrow_next=False)

    y = section(b, y, "④ PD 做什么")
    y = card(b, y, [
        "记录 Region 范围、副本位置、Leader",
        "心跳上报 + 调度：均衡 Leader、迁移副本、触发 split/merge",
    ], color=PURPLE, size=16.5, line_h=26)

    y = footer_box(b, y, [
        "Region 是复制与调度的最小单元；一个节点承载很多 Region 的 Peer",
        "同一个 Region 的 3 个 Peer 构成一个 Raft 组，日志与状态机独立",
        "3 副本最大容忍 1 个副本故障；2 副本无法容忍单副本故障",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · RocksDB 的 LSM", "一次 apply 怎么写进 LSM 树",
                  ["WriteBatch → WAL → memtable → SST；后台 compaction",
                   "读：memtable → immutable memtable → 各层 SST"])

    y = section(b, y, "① 写路径")
    y = layer_box(b, y, "①", "WriteBatch（apply 侧累积）",
                  "Put/Delete 打包，可跨 default/lock/write CF", BLUE)
    b.append(arrow(280, y, 280, y + 22, color=BLUE, sw=2))
    y += 22
    y = layer_box(b, y, "②", "WAL（预写日志）",
                  "先顺序写 WAL；崩溃恢复靠它；sync 由配置决定", AMBER)
    b.append(arrow(280, y, 280, y + 22, color=AMBER, sw=2))
    y += 22
    y = layer_box(b, y, "③", "MemTable（内存有序）",
                  "写入可写 memtable；写满 → immutable memtable", TEAL)
    b.append(arrow(280, y, 280, y + 22, color=TEAL, sw=2))
    y += 22
    y = layer_box(b, y, "④", "Flush → SST（L0）",
                  "immutable memtable 刷成 SST；可带 bloom filter", TEAL)
    b.append(arrow(280, y, 280, y + 22, color=TEAL, sw=2))
    y += 22
    y = layer_box(b, y, "⑤", "Compaction（L0→L1→…）",
                  "合并/去重/清 tombstone；写放大与空间回收在这里", GREY)

    y += 20
    y = section(b, y, "② 读路径与回收")
    y = card(b, y, [
        "MemTable → Immutable MemTable → L0 → … → Ln",
        "先查 bloom filter；命中再读 block cache 或磁盘",
        "删除写 tombstone，空间等 compaction 回收",
    ], color=PURPLE, size=17, line_h=27)

    y = footer_box(b, y, [
        "TiKV 数据 CF：default / lock / write，各自 memtable 与 SST",
        "Raft 日志走 raft CF / Raft Engine，与业务数据引擎分离",
        "LSM 换顺序写：写吞吐高；代价是写放大与读放大",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 一次写入的路径", "从 gRPC 到返回成功：先 Raft，再 apply",
                  ["示例：prewrite t100_r1；3 副本多数派 = 2",
                   "committed 只代表日志达到多数派；Leader apply 后才回调成功"])

    y = section(b, y, "① 六个动作")
    y = step(b, y, "① gRPC → Scheduler",
             "kv_prewrite → run_cmd：准入控制 + 按 key 申请 latch", BLUE)
    y = step(b, y, "② MVCC 生成修改",
             "prewrite：lock CF 写锁；值 >255B 时 default CF 写值", TEAL)
    y = step(b, y, "③ 打包发往 Leader",
             "RaftKv::async_write → RaftCmdRequest → Peer::propose", PURPLE)
    y = step(b, y, "④ Raft 复制日志",
             "Leader 追加并持久化；Follower 追加；2/3 落盘 → committed", PURPLE)
    y = step(b, y, "⑤ apply 到 RocksDB",
             "Apply FSM：WriteBatch → default/lock；回调成功", TEAL)
    y = step(b, y, "⑥ 返回 TiDB",
             "Leader 已 apply；Follower 稍后 apply 同一日志", BLUE, arrow_next=False)

    y = section(b, y, "② 三个副本此刻的进度")
    y = card(b, y, [
        ("TiKV-A（Leader）：日志 ✓ · apply ✓ → 回调成功", BLUE),
        ("TiKV-B（Follower）：日志 ✓ · apply 可能稍后", TEAL),
        ("TiKV-C（Follower）：日志可能未到（多数派只要求 2 份）", GREY),
    ], size=15.5, line_h=26)

    y = footer_box(b, y, [
        "写成功 = 多数派日志持久化 + Leader apply 完成",
        "Leader 多数派前挂：日志可能被截断；响应丢失：事务恢复见 T3",
        "MVCC 写：lock CF 是锁，write CF 是提交记录，值在 default/short",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 一次读取的路径", "读 t100_r1：先确认读得新，再找版本",
                  ["示例：read_ts=150；只看见 commit_ts ≤ 150 的版本",
                   "物理 snapshot 定文件视图，start_ts 定 MVCC 可见性"])

    y = section(b, y, "① 六个动作")
    y = step(b, y, "① kv_get → Storage.get",
             "gRPC → 读池；构造引擎 snapshot，限定 Region 范围", BLUE)
    y = step(b, y, "② 确认读得新",
             "Leader：lease 有效则本地读；Follower 走 ReadIndex", PURPLE)
    y = step(b, y, "③ 等 applied 追上",
             "本地 applied_index ≥ read_index 才读状态机", PURPLE)
    y = step(b, y, "④ lock CF 检查",
             "有未提交锁：等待 / 读已提交 / 报冲突；规则见 T3", AMBER)
    y = step(b, y, "⑤ write CF 找版本",
             "seek(key, read_ts)：找 commit_ts ≤ read_ts 的最新提交", TEAL)
    y = step(b, y, "⑥ 取值",
             "short_value（≤255B）直接用；否则 default CF 按 start_ts 取", TEAL,
             arrow_next=False)

    y = section(b, y, "② 用 t100_r1 走一遍（示意）")
    y = card(b, y, [
        "write CF：t100_r1@120 → start_ts=100（short_value）",
        "有 short_value → 直接返回；否则 default CF 取值",
        "default CF：t100_r1@100 → 行值；lock CF：无锁",
    ], color=BLUE, size=15.5, line_h=26)

    y = footer_box(b, y, [
        "read_ts 是事务的 start_ts；看不见 commit_ts > read_ts 的版本",
        "lease read 省一次多数派往返，但依赖租约与时钟；ReadIndex 更稳",
        "读不写 RocksDB、不推进 commit_index，却要查多个 CF",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · Region 的分裂与快照", "什么时候分裂，什么时候发快照",
                  ["分裂：超过 256MB 或键数阈值（默认约 256 万）",
                   "快照：新 Peer / 日志落后太多 → 传 SST 文件再 apply"])

    y = section(b, y, "① 分裂：只切范围，不搬数据")
    y = rows_card(b, y, [
        ("split check", "定期扫描 Region 大小/键数；超阈值算出 split key"),
        ("AskBatchSplit", "向 PD 申请新 Region / Peer ID"),
        ("Raft + apply", "admin 命令经 Raft 提交；apply 拆成多段 key 区间"),
        ("心跳上报", "PD 更新路由；新 Region 各自选主、复制"),
    ], color=BLUE, title_size=16.5, desc_size=15, row_h=46)
    b.append(txt(M, y + 2, "分裂只改元数据：数据本就在原 key 区间，无需重写",
                 13.5, SUB))
    y += 28

    y = section(b, y, "② 快照：新副本 / 落后副本追上")
    y = step(b, y, "① 生成快照",
             "按 Region 范围导出各 CF 的 SST；带 Region 元数据", PURPLE)
    y = step(b, y, "② 流式传输",
             "gRPC 发送文件；接收端落盘并校验", PURPLE)
    y = step(b, y, "③ apply 快照",
             "优先 SST ingest；否则逐条写；完成后继续追后续日志", TEAL, arrow_next=False)

    y = footer_box(b, y, [
        "split 是元数据切分；snapshot 需要搬运数据，成本高得多",
        "日志被 GC 且副本落后太多时，只能发快照",
        "频繁快照 → 磁盘/网络压力；常见于节点频繁上下线或日志 GC 过快",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-tikv-layers", fig1), ("fig2-multraft", fig2),
                     ("fig3-lsm", fig3), ("fig4-write-path", fig4),
                     ("fig5-read-path", fig5), ("fig6-region-lifecycle", fig6)):
        svg_path = Path(f"/tmp/t2-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
