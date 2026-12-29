#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P6 内容配图（手机版，560px 逻辑宽）：弹性、ePQ、Serverless 与 Limitless。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "06-弹性扩展与并行查询-figs"


def fig1():
    b, y = header("图 1 · 弹性四件事", "并发读 / 单查询 / 资源 / 写扩展",
                  ["加只读：并发读，不拷数据；单条查询默认不并行",
                   "ePQ：单查询并行；Serverless：PCU 秒弹；Limitless：多 RW"])

    y = section(b, y, "① 各自的定位")
    y = rows_card(b, y, [
        ("加只读节点", "并发读；不拷数据；新增约 5 分钟"),
        ("ePQ", "单查询并行；8.0.1 单机 / 8.0.2 多机"),
        ("Serverless", "PCU 秒级扩缩；1 PCU≈1核2G；0~1000 核"),
        ("Limitless", "多 RW；库表多主/分区表多主；写扩展"),
    ], color=BLUE, title_size=16, desc_size=14, row_h=44)

    y = footer_box(b, y, [
        "加只读≠单查询加速；ePQ≠写扩展；Serverless≠免费",
        "共享存储让扩读不拷数据；但存储/备份仍计费",
        "多主是另一产品形态，不是多挂几个只读",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · ePQ", "Leader 汇总，Worker 并行",
                  ["8.0.1 单机并行；8.0.2 多机并行（2.2.6+ 企业版）",
                   "扫描/连接/聚合/排序下推 Worker；Gather 返回"])

    y = section(b, y, "① 一次并行查询")
    y = step(b, y, "① 查询到 RO",
             "代理路由；主节点默认不并行", BLUE)
    y = step(b, y, "② 优化器判断",
             "版本/表/索引/隔离级别；记录/代价阈值", BLUE)
    y = step(b, y, "③ Leader 计划",
             "并行度=每节点 worker；总线程=并行度×节点", TEAL)
    y = step(b, y, "④ Worker 执行",
             "8.0.2 跨节点自适应调度；数据亲和/资源", TEAL)
    y = step(b, y, "⑤ Gather 汇总",
             "Leader 收中间结果并返回；部分算子留 Leader", AMBER)
    y = step(b, y, "⑥ 回退",
             "负载高/不满足条件 → 串行；EXPLAIN 验证", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "官方 TPC-H 测试：单机 17×/56×；多机 59×/159×",
        "并行度从 CPU/4 起；8.0.1 ≤CPU/2；max_parallel_workers 2×CPU",
        "Hint PARALLEL 强制；SET_VAR 按 RO/代价；NO_PARALLEL 关闭",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · Serverless", "PCU 秒弹，按负载给资源",
                  ["1 PCU ≈ 1 核 2GB；最小步长 0.5 PCU",
                   "5 秒探测 + 1 秒扩容；纵向/横向；自动启停默认关"])

    y = section(b, y, "① 扩缩方式")
    y = card(b, y, [
        "纵向：CPU/内存触发；RO 小于主一半也触发",
        "横向：RO 到上限仍不够 → 加 RO",
        "收缩：CPU<50%+内存；横向需 15~30min",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 形态与限制")
    y = card(b, y, [
        "Serverless 集群：RW/RO/代理/存储按量；0~1000 核",
        "固定规格 + Serverless：5.7/8.0；Proxy 2.4.30+；x86",
        "限制：Serverless 集群不支持 5.6/ARM/X-Engine/多主/自定义地址",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "最大连接 10 万；Serverless 集群最大 IOPS 8.4 万",
        "自动启停：无连接暂停；存储仍计费；连接即启动",
        "支持全局一致性（高性能模式）；版本/限制按官方",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · ePQ 决策", "什么时候并行，什么时候串行",
                  ["满足版本/表/索引/隔离级别 + 阈值/代价 + 资源",
                   "不满足/负载高 → 回退串行；Hint 可强制或关闭"])

    y = section(b, y, "① 判断链")
    y = step(b, y, "① 地址/版本",
             "8.0.1/8.0.2；5.6/5.7 不支持", BLUE)
    y = step(b, y, "② 并行条件",
             "InnoDB；非全文/Index Merge；非 SERIALIZABLE 等", BLUE)
    y = step(b, y, "③ 阈值/代价",
             "records_threshold 默认 1 万行；cost_threshold", TEAL)
    y = step(b, y, "④ 资源策略",
             "parallel_degree_policy；max_parallel_workers；实时负载", AMBER)
    y = step(b, y, "⑤ 并行/回退",
             "Worker 执行/Gather；资源高→串行；EXPLAIN 看 Parallel Scan", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "地址配置只对新连接生效；Hint 优先级更高",
        "无 ORDER BY 的 LIMIT 顺序可能变；浮点精度差异",
        "中间结果可能超 max_allowed_packet；FOR SHARE 锁更多行",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · Serverless 扩缩流程", "先纵向，顶到上限再横向",
                  ["每秒监测；CPU>80% / 内存阈值 / RO<主一半",
                   "最小 0.5 PCU；步长随当前 PCU 增大"])

    y = section(b, y, "① 一次扩缩")
    y = step(b, y, "① 负载上升",
             "CPU>80%（默认）/内存>阈值/RO 规格不足", BLUE)
    y = step(b, y, "② 纵向扩展",
             "加 PCU，最小 0.5；逐步接近负载", TEAL)
    y = step(b, y, "③ 横向扩展",
             "RO 到上限仍触发 → 增加只读节点", TEAL)
    y = step(b, y, "④ 负载下降",
             "CPU<50% + 内存低于收缩阈值 → 缩 PCU", AMBER)
    y = step(b, y, "⑤ 横向收缩",
             "RO CPU<15% 且其余<60%，持续 15~30min；每次 1 个", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "静默期 15~30 分钟；设 RO 上下限为 0 可立即缩完",
        "自动启停默认关闭；暂停期间存储仍计费",
        "新增/缩减节点业务无感；删节点连接会闪断（需重连）",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 选型与排障", "加节点、ePQ、Serverless 怎么选",
                  ["并发读不足 → 加 RO；单查询慢 → ePQ/IMCI",
                   "波动/低频 → Serverless；写瓶颈 → 升配/Limitless"])

    y = section(b, y, "① 该用哪个")
    y = step(b, y, "① 并发读不够",
             "加只读；不拷数据；代理分流；老连接不迁移", BLUE)
    y = step(b, y, "② 单查询慢",
             "开 ePQ；8.0.2 多机；EXPLAIN 看 Parallel Scan", TEAL)
    y = step(b, y, "③ 负载波动",
             "Serverless；PCU 上下限；版本/功能限制", AMBER)
    y = step(b, y, "④ 写不够",
             "升配/热点行/Blink Tree；仍不够 → Limitless", PURPLE,
             arrow_next=False)
    y += 14

    y = section(b, y, "② 关键数字")
    y = card(b, y, [
        "并行度 CPU/4；8.0.1 ≤CPU/2；总线程=并行度×节点",
        "PCU 1≈1核2G；0.5 步长；5s 探测 + 1s 扩容",
        "Serverless 0~1000 核；10 万连接；8.4 万 IOPS",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "ePQ 有阈值/限制；高负载回退串行；配置对新连接生效",
        "Serverless 集群不支持 5.6/ARM/X-Engine/多主/自定义地址",
        "Limitless 是多 RW；不是多挂几个只读",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-elastic-map", fig1), ("fig2-epq", fig2),
                     ("fig3-serverless", fig3), ("fig4-epq-flow", fig4),
                     ("fig5-serverless-flow", fig5), ("fig6-ops", fig6)):
        svg_path = Path(f"/tmp/p6-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
