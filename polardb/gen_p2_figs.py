#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P2 内容配图（手机版，560px 逻辑宽）：PolarFS/PolarStore IO 栈、ParallelRaft 与读写路径。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-共享存储PolarFS与IO路径-figs"


def layer_box(b, y, tag, title, desc, color, h=52, lw=74):
    b.append(rect(M, y, lw - 4, h, PAPER, LINE, r=8))
    b.append(txt(M + 10, y + h / 2 + 5, tag, 13, color, "600", family=M))
    b.append(rect(M + lw, y, 512 - lw, h, CARD, LINE, r=8))
    b.append(f'<rect x="{M+lw}" y="{y}" width="4" height="{h}" rx="2" fill="{color}"/>')
    b.append(txt(M + lw + 16, y + 21, title, 16, INK, "700"))
    b.append(txt(M + lw + 16, y + 41, desc, 13.5, SUB))
    return y + h


def fig1():
    b, y = header("图 1 · 共享存储 IO 栈", "fil_io 往下，走到了哪",
                  ["计算节点：Buffer Pool / fil_io / os_file（MySQL 基线）",
                   "共享存储：libpfs → PolarSwitch → Chunk Server；RDMA/NVMe"])

    y = section(b, y, "① 从 InnoDB 到 Chunk")
    y = layer_box(b, y, "①", "InnoDB 页 / Redo",
                  "Buffer Pool、page cleaner、log_writer", BLUE)
    b.append(arrow(280, y, 280, y + 20, color=BLUE, sw=2))
    y += 20
    y = layer_box(b, y, "②", "文件 / OS 层",
                  "fil_io → os_file_read/write（MySQL 基线）", TEAL)
    b.append(arrow(280, y, 280, y + 20, color=TEAL, sw=2))
    y += 20
    y = layer_box(b, y, "③", "libpfs / PolarSwitch",
                  "挂载共享存储；按 Chunk 分发 IO", TEAL)
    b.append(arrow(280, y, 280, y + 20, color=TEAL, sw=2))
    y += 20
    y = layer_box(b, y, "④", "Chunk Server",
                  "NVMe；3 副本 + ParallelRaft", AMBER)
    b.append(arrow(280, y, 280, y + 20, color=AMBER, sw=2))
    y += 20
    y = layer_box(b, y, "⑤", "PolarCtl",
                  "维护/更新集群元信息", PURPLE)
    y += 18

    y = footer_box(b, y, [
        "上层语义不变，底层换成分布式块存储",
        "计算节点只发一次 IO；3 副本由 Chunk Server 复制",
        "RDMA + Bypass Kernel 降低网络/软件栈开销",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · ParallelRaft", "无冲突乱序，冲突阻塞",
                  ["块设备访问有 Range；用 Range 冲突判断能否乱序",
                   "无冲突提案可 Ready/commit；冲突提案 Block；三副本"])

    y = section(b, y, "① 提案与提交")
    y = step(b, y, "① 并发写提案",
             "多个提案进入；Chunk Server 三副本复制", BLUE)
    y = step(b, y, "② 判断 Range 冲突",
             "与前序未完成访问有 Range 冲突 → Block", TEAL)
    y = step(b, y, "③ 无冲突 → Ready",
             "互不冲突的提案进入 Ready 并 commit", TEAL)
    y = step(b, y, "④ 反馈 Scheduler",
             "commit 后反馈；被 Block 的提案可能转 Ready", AMBER)
    y = step(b, y, "⑤ 效果",
             "放宽顺序确认/提交以换吞吐；一致性仍由副本保证", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "标准 Raft：顺序确认/提交；ParallelRaft 按访问 Range 判定冲突",
        "冲突阻塞、无冲突乱序；不是取消一致性",
        "面向块设备 IO 的复制，不是 SQL 事务语义",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · Bypass Kernel 与模拟 AIO", "没有内核 AIO，怎么跑高并发",
                  ["共享存储文件系统无传统 AIO → simulated AIO",
                   "原版按地址合并小 IO 会浪费多节点；PolarDB 重做 IO 合并/拆解与队列"])

    y = section(b, y, "① Bypass Kernel")
    y = card(b, y, [
        "RDMA + NVMe 用户态访问；减少系统调用/上下文切换",
        "绑定 CPU；非阻塞 IO；状态机代替线程调度",
        "PolarStore 在存储侧；libpfs / PolarSwitch 在计算侧",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 模拟 AIO 改造")
    y = card(b, y, [
        "原版：按目标地址合并小 IO 成大 IO → 只打到少数节点",
        "分布式：网络延迟大、inflight IO 多；无序槽位开销大",
        "PolarDB：合理合并/拆解，利用多节点；状态有序 IO 队列",
    ], color=AMBER, size=15, line_h=26)

    y = footer_box(b, y, [
        "不是没有 AIO，是改造成适配分布式存储的模拟 AIO",
        "大 IO 合并不是越大越好；并行度与队列顺序同样重要",
        "上层页/redo 语义不变",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 读路径", "Buffer Pool 缺页，页从哪来",
                  ["buf_read_page_low → fil_io → libpfs/PolarSwitch",
                   "Chunk Server 读 NVMe/副本 → RDMA 返回 → 装入 Buffer Pool"])

    y = section(b, y, "① 一次页读")
    y = step(b, y, "① Buffer Pool 未命中",
             "查询需要页；分配 buffer page", BLUE)
    y = step(b, y, "② fil_io(READ)",
             "按 tablespace 选 shard；进入 OS/AIO 层", BLUE)
    y = step(b, y, "③ libpfs + PolarSwitch",
             "按 Chunk 路由到 Chunk Server", TEAL)
    y = step(b, y, "④ Chunk Server 读",
             "NVMe / 副本；RDMA 返回", TEAL)
    y = step(b, y, "⑤ 页装入 Buffer Pool",
             "后续命中直接读内存", AMBER)
    y = step(b, y, "⑥ 可见性",
             "只读节点还要看 redo 回放位点（P3）", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "读页同样走共享存储，不是只读节点本地盘",
        "Chunk 分布 / 网络 / 存储负载影响读延迟",
        "PolarDB 在 libpfs 下接共享存储；MySQL 基线在 os_file 层",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 写路径", "Redo 先落盘，脏页再回写",
                  ["事务提交：log_write_buffer 写 redo → 共享存储",
                   "page cleaner：确认对应 LSN 已刷盘后才写数据页"])

    y = section(b, y, "① 一次写页/redo")
    y = step(b, y, "① 改页 + 生成 redo",
             "Buffer Pool 页变脏；redo 记录 LSN", BLUE)
    y = step(b, y, "② redo 写共享存储",
             "log_writer → log_write_buffer → libpfs", BLUE)
    y = step(b, y, "③ Chunk 复制",
             "3 副本 + ParallelRaft；RDMA 确认", TEAL)
    y = step(b, y, "④ 脏页回写",
             "buf_flush_write_block_low：log_write_up_to 先保 WAL", TEAL)
    y = step(b, y, "⑤ 页写共享存储",
             "fil_io → os_file_write → libpfs → Chunk", AMBER)
    y = step(b, y, "⑥ 后台刷盘",
             "提交等 redo；页后台刷回；不锁业务写", PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "WAL 规则在共享存储下仍成立：先 redo 后页",
        "计算节点只发一次写；副本复制在 Chunk Server 完成",
        "性能瓶颈看 redo/fsync、存储带宽与副本复制",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · IO 排障", "页读慢、写慢、抖动看哪",
                  ["页读：Buffer Pool、共享存储读延迟、Chunk 分布、RDMA",
                   "写：redo/fsync、ParallelRaft、NVMe、模拟 AIO 队列"])

    y = section(b, y, "① 排查顺序")
    y = step(b, y, "① 页读慢",
             "Buffer Pool 命中/冷启动；存储读延迟；Chunk 热点", BLUE)
    y = step(b, y, "② 写/提交慢",
             "redo fsync；Chunk 复制；NVMe 带宽；副本不均", TEAL)
    y = step(b, y, "③ 高并发抖动",
             "模拟 AIO 合并/队列；PolarSwitch 分发；RDMA 队列", AMBER)
    y = step(b, y, "④ 存储/网络",
             "IOPS、带宽、NVMe、Chunk 迁移、RDMA 错误", PURPLE,
             arrow_next=False)
    y += 16

    y = section(b, y, "② 关键事实")
    y = card(b, y, [
        "3 副本 + ParallelRaft；RDMA + NVMe",
        "libpfs → PolarSwitch → Chunk Server",
        "无内核 AIO → 改造版 simulated AIO",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "先分清页读 / redo 写 / 脏页刷；三者路径不同",
        "计算节点只发一次 IO；副本复制在存储侧",
        "备份/快照占存储带宽；错峰并观察",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-io-stack", fig1), ("fig2-parallelraft", fig2),
                     ("fig3-bypass-aio", fig3), ("fig4-read-path", fig4),
                     ("fig5-write-path", fig5), ("fig6-ops", fig6)):
        svg_path = Path(f"/tmp/p2-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
