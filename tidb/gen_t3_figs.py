#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T3 内容配图（手机版，560px 逻辑宽）：Percolator 2PC、悲观事务与 TSO。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, card, footer_box, header, rect, render, rows_card, section, step,
                        svg, txt)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "03-分布式事务Percolator与TSO-figs"


def fig1():
    b, y = header("图 1 · Percolator 2PC 全景",
                  "2PC：两阶段与 primary 锚点",
                  ["TiDB 协调、PD 授时、TiKV 执行：锁与提交记录都落在 CF",
                   "第一阶段把所有 key 写成锁；第二阶段由 primary 决定提交"])

    y = section(b, y, "① 三个角色")
    y = rows_card(b, y, [
        ("TiDB（协调者）", "驱动 2PC；持有 mem buffer；选 primary、发 RPC、重试"),
        ("PD（TSO）", "分配单调递增的 start_ts / commit_ts（64 位 TSO）"),
        ("TiKV（执行者）", "prewrite 写 lock CF；commit 写 write CF+删锁；冲突检查"),
    ], color=BLUE, title_size=16.5, desc_size=15, row_h=48)

    y = section(b, y, "② 两阶段与 primary 锚点")
    y = step(b, y, "① prewrite", "每个 key 写 lock CF；长值再写 default@start_ts", BLUE)
    y = step(b, y, "② 取 commit_ts", "全部 prewrite 成功后才向 PD 申请", TEAL)
    y = step(b, y, "③ commit primary", "write@commit_ts + 删 lock；primary 成功 = 事务提交",
             PURPLE)
    y = step(b, y, "④ commit secondaries", "其余 key 写 write + 删锁；可异步，由后来者补齐",
             PURPLE)
    y = step(b, y, "⑤ 失败路径", "锁残留 / TTL 过期 → CheckTxnStatus 决定回滚或推进",
             AMBER, arrow_next=False)

    y = footer_box(b, y, [
        "primary 的锁 / 提交记录是唯一权威；secondary 只是执行结果",
        "读遇到锁：先查 primary（图 4），不是盲目等待",
        "8.5 默认关闭 async commit / 1PC；这里按标准 2PC 讲",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 乐观事务时间线",
                  "两条 key 的 2PC 时间线",
                  ["primary = t100_r1；start_ts=100，commit_ts=120；值 ≤255B 内联",
                   "primary 由 client-go 在 mem buffer 里按序遍历选出第一个"])

    y = section(b, y, "① 事务里的两条 key")
    y = card(b, y, [
        "primary：t100_r1（id=1 的行）",
        "secondary：t100_i1_Alice_1（name 索引项）",
        "读 start_ts=100；写先只进 TiDB mem buffer",
    ], color=BLUE, size=16.5, line_h=27)

    y = section(b, y, "② 两阶段时间线")
    y = step(b, y, "① begin：取 start_ts=100", "PD 分配 TSO；读快照固定在这个时间戳", BLUE)
    y = step(b, y, "② 修改进 mem buffer", "UPDATE 改行与索引：先只在 TiDB 内存里", TEAL)
    y = step(b, y, "③ prewrite 两条 key", "写 lock CF；≤255B 内联，长值写 default@100",
             AMBER)
    y = step(b, y, "④ 取 commit_ts=120", "全部 prewrite 成功后才向 PD 申请", TEAL)
    y = step(b, y, "⑤ commit primary", "write(t100_r1@120)+删 lock；事务此刻提交", PURPLE)
    y = step(b, y, "⑥ commit secondary", "write(t100_i1_Alice_1@120)+删锁；可异步", PURPLE,
             arrow_next=False)

    y = section(b, y, "③ CF 状态（示意）")
    y = card(b, y, [
        "prewrite 后：两条 key 都有 lock；长值在 default@100",
        "primary 提交后：write@120 有；secondary 可能仍是 lock",
        "全部完成：两条 write@120；lock 清空",
    ], color=TEAL, size=15.5, line_h=26)

    y = footer_box(b, y, [
        "primary 选谁不影响正确性，但影响冲突与恢复路径",
        "失败在 prewrite 中：回滚已写锁；拿不到 commit_ts 就不算提交",
        "拿到 commit_ts 后哪怕只提交了 primary，事务也算成功",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 悲观事务与 RC / RR",
                  "悲观事务：先锁后提交",
                  ["8.5 默认 tidb_txn_mode=pessimistic；isolation=REPEATABLE-READ",
                   "RC：语句级新读时间戳；RR：事务内固定 start_ts"])

    y = section(b, y, "① 悲观事务时间线")
    y = step(b, y, "① begin：start_ts=100", "RR 下读快照固定在 100；写前先拿 for_update_ts", BLUE)
    y = step(b, y, "② 写 / 锁语句", "acquire_pessimistic_lock 写 lock CF；其它事务会等",
             AMBER)
    y = step(b, y, "③ 冲突处理", "锁等待（默认 50s）或死锁检测回滚；不拖到提交", AMBER)
    y = step(b, y, "④ 提交：prewrite + commit", "按 for_update_ts 写锁/值；commit 写 write+删锁",
             TEAL)
    y = step(b, y, "⑤ 失败", "超时/死锁 → 事务回滚；提交不自动重试悲观事务", RED,
             arrow_next=False)

    y = section(b, y, "② RC 与 RR 的快照")
    y = card(b, y, [
        "RR（默认）：事务内固定 start_ts=100 的快照",
        "RC：每条语句开始取新的读时间戳（新 TSO）",
        "RC 一条事务内可能看到不同时间点的数据",
        "低精度 TSO 是可选优化，默认 OFF",
    ], color=PURPLE, size=16, line_h=26)

    y = footer_box(b, y, [
        "悲观锁只是提前在 lock CF 占位；提交后仍变成 write 记录",
        "锁等待超时默认 50s（innodb_lock_wait_timeout）",
        "乐观模式冲突到提交时才暴露；见 prewrite 冲突与重试",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 冲突与崩溃恢复",
                  "primary 锁是锚：别人怎么判断你的事务死活",
                  ["读/写遇到未提交锁 → 用 primary 的 CheckTxnStatus 判定",
                   "TTL 过期 → 回滚；primary 已提交 → 按 commit_ts 补齐 secondary"])

    y = section(b, y, "① 遇到锁后的处理流程")
    y = step(b, y, "① 遇到锁", "lock CF 有别人的锁：读等 / 写冲突；锁里记录了 primary", BLUE)
    y = step(b, y, "② 查 primary", "CheckTxnStatus：只看 primary 的锁与 write 记录", TEAL)
    y = step(b, y, "③ TTL 过期", "回滚 primary：写 rollback 记录并删锁", AMBER)
    y = step(b, y, "④ 已提交或未决", "已提交 → ResolveLock 补 secondary；未过期 → 等或推进",
             PURPLE, arrow_next=False)

    y = section(b, y, "② primary 的三种状态")
    y = card(b, y, [
        ("lock 还在 + TTL 未过期 → 事务还活着：等 / 推 min_commit_ts", TEAL),
        ("lock 过期且无 write 记录 → 回滚：写 rollback 并解锁", AMBER),
        ("已有 write 记录 → 已提交：用 commit_ts 补齐 secondary", BLUE),
    ], size=15.5, line_h=27)

    y = footer_box(b, y, [
        "TTL 默认 3s 起（client-go）；大事务按大小放大",
        "崩溃恢复不靠协调者活着：primary 状态 + TTL 就是裁决依据",
        "提交自动重试只针对乐观事务（默认 tidb_retry_limit=10）",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · TSO 与时间戳",
                  "PD 的 TSO：一个 64 位单调时钟",
                  ["高 46 位物理毫秒 + 低 18 位逻辑计数（TSO_PHYSICAL_SHIFT_BITS=18）",
                   "TiDB 事务取两次号：start_ts 与 commit_ts；commit_ts > start_ts"])

    y = section(b, y, "① 64 位 TSO 的结构")
    bar_x, bar_y, bar_w, bar_h = 24, y, 512, 46
    phys_w = round(bar_w * 46 / 64)
    b.append(f'<rect x="{bar_x}" y="{bar_y}" width="{phys_w}" height="{bar_h}" '
             f'rx="10" fill="{BLUE}" fill-opacity="0.18" stroke="{BLUE}" stroke-width="1.5"/>')
    b.append(f'<rect x="{bar_x + phys_w}" y="{bar_y}" width="{bar_w - phys_w}" height="{bar_h}" '
             f'rx="10" fill="{AMBER}" fill-opacity="0.18" stroke="{AMBER}" stroke-width="1.5"/>')
    b.append(txt(bar_x + 14, bar_y + 29, "高 46 位：物理毫秒", 15, INK, "600"))
    b.append(txt(bar_x + phys_w + 8, bar_y + 29, "低 18 位：逻辑", 13.5, INK, "600"))
    y += bar_h + 22
    b.append(txt(24, y, "同一毫秒内逻辑计数递增；计满 2^18 就推进物理毫秒", 14, SUB))
    y += 34

    y = section(b, y, "② 一次事务的两次取号")
    y = step(b, y, "① begin：取 start_ts=100", "通过 client-go oracle 向 PD 请求；可异步预取", BLUE)
    y = step(b, y, "② prewrite 阶段", "还不决定 commit_ts；锁上只记录 start_ts 等", TEAL)
    y = step(b, y, "③ commit：取 commit_ts=120", "新 TSO 必须 > start_ts；成为 write CF 的 key 后缀",
             PURPLE)
    y = step(b, y, "④ 读按 read_ts", "只看见 commit_ts ≤ read_ts 的版本；时间戳定义可见性",
             PURPLE, arrow_next=False)

    y = section(b, y, "③ 分配与依赖")
    y = card(b, y, [
        "PD 是全局授时中心；一次 RPC 可批量分配一串 TSO",
        "TSO 由 PD 持久化 / 多数派保证不回退（T5 讲内部）",
        "TSO 慢 = 事务 begin/commit 慢；批处理与异步预取能摊薄",
    ], color=BLUE, size=16, line_h=26)

    y = footer_box(b, y, [
        "TSO 单调递增 = 快照隔离的基石（用 MVCC + TSO，不靠 TrueTime）",
        "低精度 TSO 是 RC 的读优化，默认关闭（tidb_low_resolution_tso=OFF）",
        "start_ts 与 commit_ts 的分离，让读写可以互不阻塞",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 事务排障路径",
                  "先看症状，再查对应的表",
                  ["8.5 提供 TIDB_TRX / DATA_LOCK_WAITS / DEADLOCKS 等表",
                   "排查顺序：等锁 → 持有者 → 死锁/重试/GC；集群视图加 CLUSTER_"])

    y = section(b, y, "① 三类症状")
    y = rows_card(b, y, [
        ("语句卡住很久", "查 DATA_LOCK_WAITS 等锁；TIDB_TRX 看事务状态/耗时"),
        ("大面积写冲突 / 重试", "看 TIDB_TRX 状态；乐观事务可重试（默认 10 次）"),
        ("死锁报错", "查 DEADLOCKS：等待环、SQL 与 KEY"),
    ], color=AMBER, title_size=16.5, desc_size=15, row_h=50)

    y = section(b, y, "② 排查顺序")
    y = step(b, y, "① 锁等待", "DATA_LOCK_WAITS 的 KEY / TRX_ID：谁在等哪个 key", BLUE)
    y = step(b, y, "② 看持有者", "TIDB_TRX 看 STATE、执行时间、SQL；确认长事务/死锁", TEAL)
    y = step(b, y, "③ 处理", "kill 会话 / 拆 SQL / 调超时与重试；GC 影响看事务耗时", PURPLE,
             arrow_next=False)

    y = section(b, y, "③ 参数速查")
    y = card(b, y, [
        "tidb_txn_mode=pessimistic；tidb_retry_limit=10",
        "innodb_lock_wait_timeout=50（锁等待秒数）",
        "tikv_gc_life_time=10m；tidb_low_resolution_tso=OFF",
    ], color=GREY, size=16, line_h=26)

    y = footer_box(b, y, [
        "常见根因：热点 key 冲突、长事务持锁、大事务重试、锁等待超时",
        "先定位 blocker（谁持有锁），再决定 kill / 重试 / 拆 SQL",
        "集群视图（CLUSTER_*）看全局，再下钻到单个 TiDB / TiKV",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-2pc-overview", fig1), ("fig2-optimistic-timeline", fig2),
                     ("fig3-pessimistic-isolation", fig3), ("fig4-recovery", fig4),
                     ("fig5-tso", fig5), ("fig6-troubleshoot", fig6)):
        svg_path = Path(f"/tmp/t3-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
