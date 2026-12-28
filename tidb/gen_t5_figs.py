#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T5 内容配图（手机版，560px 逻辑宽）：PD 的角色、TSO、调度与高可用。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, card, footer_box, header, rect, render, rows_card, section, step,
                        svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-PD调度与高可用-figs"


def fig1():
    b, y = header("图 1 · PD 是什么", "PD 的四个身份",
                  ["元数据 · 全局时钟 TSO · 调度 · 成员管理（内嵌 etcd）",
                   "数据读写不经过 PD：PD 只给路由、TSO 与调度"])

    y = section(b, y, "① 四个职责")
    y = rows_card(b, y, [
        ("元数据", "Store / Region / Leader 分布 + RegionTree 内存结构"),
        ("全局时钟", "TSO：start_ts / commit_ts；时间窗口持久化到 etcd"),
        ("调度器", "balance leader / region、热点、副本 → Operator"),
        ("成员管理", "内嵌 etcd 选主；PD leader 写元数据并做调度"),
    ], color=BLUE, title_size=16.5, desc_size=14.5, row_h=48)

    y = section(b, y, "② 控制面 vs 数据面")
    y = card(b, y, [
        "控制面：路由、TSO、调度指令都从 PD 来",
        "数据面：TiDB ↔ TiKV 直接读写；数据不经过 PD",
        "etcd 存元数据；Region 统计与调度状态主要在 leader 内存",
    ], color=TEAL, size=16, line_h=26)

    y = footer_box(b, y, [
        "PD 是控制面的大脑，但不是数据的搬运工",
        "etcd 管一致性与选主；PD 管 Region 与调度",
        "PD 挂了数据不丢；受影响的是新事务、DDL、调度与扩容",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · TSO 的分配与持久化", "一次 TSO 申请怎么走",
                  ["PD leader 在内存里推进 physical / logical（46 + 18 位）",
                   "窗口不足时先保存更大的时间到 etcd，再返回 TSO"])

    y = section(b, y, "① 从请求到返回")
    y = step(b, y, "① 客户端请求 TSO", "TiDB / TiKV 通过 PD client 请求；并发请求在 dispatcher 合并",
             BLUE)
    y = step(b, y, "② leader 校验", "只有 PD leader 分配；检查 leadership 与内存 TSO 已初始化",
             BLUE)
    y = step(b, y, "③ 内存推进", "physical=当前毫秒；logical += count；超 2^18 推进毫秒",
             TEAL)
    y = step(b, y, "④ 窗口保存", "窗口不足：把 physical + saveInterval 写入 etcd（默认 5s）",
             AMBER)
    y = step(b, y, "⑤ 返回 TSO", "响应带 physical / logical；客户端拼成 64 位 TSO", PURPLE)
    y = step(b, y, "⑥ leader 切换时", "新 leader 加载 etcd 保存的时间并同步，保证不回退",
             PURPLE, arrow_next=False)

    y = section(b, y, "② 默认与边界")
    y = card(b, y, [
        "maxLogical = 1<<18；UpdateTimestampGuard = 1ms",
        "update-physical-interval 50ms；save-interval 5s",
        "leader lease 5s；TSO 发号在 leader",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "时间戳不每次写 etcd：持久化的是未来窗口，内存里推进",
        "逻辑递增 + 落盘窗口：崩溃 / 切主后 TSO 不回退",
        "TSO 延迟是事务延迟的一部分；PD 与业务尽量同机房",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 心跳与调度闭环", "心跳 → RegionTree → 调度",
                  ["Store 心跳默认 10s；Region 心跳默认 60s",
                   "PD 靠心跳感知状态；调度指令也随心跳响应下发"])

    y = section(b, y, "① 一次闭环")
    y = step(b, y, "① TiKV 发心跳", "Store：容量/负载；Region：epoch、peers、leader、大小",
             BLUE)
    y = step(b, y, "② processRegionHeartbeat", "校验 epoch → 继承旧信息 → 更新 RegionTree / 统计",
             TEAL)
    y = step(b, y, "③ 持久化与缓存", "元数据变更写 etcd；Leader/统计变化可只更新内存",
             TEAL)
    y = step(b, y, "④ 巡检 / 调度器", "PatrolRegions 跑 checkers；balance 调度器扫 store 生成候选",
             AMBER)
    y = step(b, y, "⑤ 生成 Operator", "副本不足 / leader 不均 / 热点 → 生成步骤", AMBER)
    y = step(b, y, "⑥ 下发并确认", "Operator 步骤随心跳响应下发；TiKV 执行后心跳确认",
             PURPLE, arrow_next=False)

    y = footer_box(b, y, [
        "RegionTree 支持按 key 查找与 overlap 检查；一次心跳只动一个 Region",
        "epoch 不匹配的过时请求会被拒绝；旧路由不会覆盖新状态",
        "PD leader 处理心跳；切换时用 Region syncer / 新心跳重建视图",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · Operator", "一个 Operator 长什么样",
                  ["Operator = 一组步骤；每步都有前置条件与超时",
                   "例子：leader 不均衡，把 Region 的 Leader 从 A 迁到 B"])

    y = section(b, y, "① leader 不均衡（示意）")
    y = rows_card(b, y, [
        ("TiKV-A", "Leader 120 个（相对热）"),
        ("TiKV-B", "Leader 40 个（相对冷）"),
    ], color=BLUE, title_size=16.5, desc_size=15, row_h=46)

    y = section(b, y, "② Operator 步骤")
    y = step(b, y, "step 1：TransferLeader", "PD 生成 step：把 region 的 leader 转到 B", TEAL)
    y = step(b, y, "step 2：随心跳下发", "心跳响应带 TransferLeader 命令；TiKV 执行", AMBER)
    y = step(b, y, "step 3：心跳确认", "region 的 leader/epoch 更新；Operator 结束",
             PURPLE, arrow_next=False)

    y = section(b, y, "③ 多步例子（加副本）")
    y = card(b, y, [
        "AddPeer → 等 learner 追上 → PromoteLearner → 可能 TransferLeader",
        "任一步超时/失败 → Operator 超时取消或重试",
        "调度受限制：store limit 15/min、schedule limit（leader 4 等）",
    ], color=AMBER, size=14.5, line_h=26)

    y = footer_box(b, y, [
        "Operator 是调度事务：PD 只发指令，TiKV 真正执行",
        "Region epoch、store limit、并发 operator 上限共同防抖",
        "PD 重启后从心跳重建状态；内存中的 operator 不会保留",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · PD 高可用", "PD 挂了会怎样？",
                  ["3 节点 PD：etcd 多数派 2/3；挂 1 个仍可选举",
                   "多数派丢失：元数据不可写，TSO / 调度 / DDL 停止"])

    y = section(b, y, "① 3 个 PD 成员（内嵌 etcd）")
    y = rows_card(b, y, [
        ("PD-1", "leader（通常也是 etcd leader）：TSO + 调度 + 元数据写"),
        ("PD-2", "follower：watch / 备用"),
        ("PD-3", "follower：watch / 备用"),
    ], color=PURPLE, title_size=16, desc_size=14.5, row_h=46)

    y = section(b, y, "② leader 故障切换")
    y = step(b, y, "① leader 失联", "租约到期（默认 5s）；客户端请求报错并重试", BLUE)
    y = step(b, y, "② 选新 leader", "剩余多数派选 etcd leader，再竞选 PD leader", TEAL)
    y = step(b, y, "③ 恢复状态", "加载 etcd 中的 TSO 窗口；Region syncer / 心跳同步视图", TEAL)
    y = step(b, y, "④ 继续服务", "TSO 不回退；调度与 DDL 恢复", AMBER, arrow_next=False)

    y = section(b, y, "③ 受影响面")
    y = card(b, y, [
        "3 节点丢 1 个：多数派还在 → 自动切主；数据无损",
        "3 节点丢 2 个：多数派没了 → 无新 TSO、无元数据写、无调度",
        "TiKV 已提交数据仍在；新事务失败；DDL / 扩容暂停",
    ], color=AMBER, size=15, line_h=26)

    y = footer_box(b, y, [
        "PD 是可用性依赖，不是数据存储：业务数据在 TiKV",
        "生产用 3 或 5 个成员；PD 跨机房会放大 TSO 延迟",
        "多数派丢失先恢复 etcd 多数派，不要盲目重启所有 PD",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · PD 排障", "PD 问题先看哪里",
                  ["先分：leader 切换 / TSO 延迟 / 调度不动 / Store 与 Region 异常",
                   "按链路顺序排查，默认参数速查放最后"])

    y = section(b, y, "① 按链路排查")
    y = step(b, y, "① PD / etcd 健康", "成员数、leader、etcd 磁盘 fsync、leader 切换次数", BLUE)
    y = step(b, y, "② TSO", "取号延迟与错误、时钟告警、逻辑是否溢出", TEAL)
    y = step(b, y, "③ 调度", "operator 数量、pending peer、store limit、halt-scheduling", AMBER)
    y = step(b, y, "④ 集群状态", "balance leader / region、热点、Store 状态、Region 数",
             PURPLE, arrow_next=False)

    y = section(b, y, "② 默认参数速查")
    y = card(b, y, [
        "PD 端口 2379 / 2380；leader lease 5s",
        "TSO save 5s；update physical 50ms",
        "Store 心跳 10s；Region 心跳 1m；store-down 30m",
        "limit：leader 4 / region 2048 / replica 64 / merge 8",
        "store limit 15/min；snapshot 64；merge size 54MB",
    ], color=GREY, size=15, line_h=25)

    y = footer_box(b, y, [
        "多数派和 etcd 延迟是 PD 的第一性指标",
        "调度不动先查 limit / 暂停 / label；tiup ctl pd 可查",
        "TSO 慢先看 PD 位置与负载，再看客户端批处理",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-pd-role", fig1), ("fig2-tso-sequence", fig2),
                     ("fig3-heartbeat-loop", fig3), ("fig4-operator", fig4),
                     ("fig5-pd-ha", fig5), ("fig6-pd-troubleshoot", fig6)):
        svg_path = Path(f"/tmp/t5-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
