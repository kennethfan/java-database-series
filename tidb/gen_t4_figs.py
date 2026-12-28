#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T4 内容配图（手机版，560px 逻辑宽）：优化器、统计信息与 Chunk 执行。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "04-优化器与执行引擎-figs"


def layer_box(b, y, tag, title, desc, color, h=52, lw=74):
    """带左侧标签的横条。"""
    b.append(rect(M, y, lw - 4, h, PAPER, LINE, r=8))
    b.append(txt(M + 10, y + h / 2 + 5, tag, 13, color, "600", family=M))
    b.append(rect(M + lw, y, 512 - lw, h, CARD, LINE, r=8))
    b.append(f'<rect x="{M+lw}" y="{y}" width="4" height="{h}" rx="2" fill="{color}"/>')
    b.append(txt(M + lw + 16, y + 21, title, 16, INK, "700"))
    b.append(txt(M + lw + 16, y + 41, desc, 13.5, SUB))
    return y + h


def fig1():
    b, y = header("图 1 · SQL 到执行计划", "一条 SQL 的六个阶段",
                  ["Parser → PlanBuilder → 逻辑优化 → 代价优化 → 执行器 / Chunk",
                   "能下推的算子变成 TiKV Coprocessor DAG"])

    y = section(b, y, "① 从文本到执行")
    y = layer_box(b, y, "①", "Parser：SQL → AST", "把文本解析成语法树（AST）", BLUE)
    b.append(arrow(280, y, 280, y + 22, color=BLUE, sw=2))
    y += 22
    y = layer_box(b, y, "②", "PlanBuilder：绑定与建逻辑计划",
                  "AST → LogicalPlan（Scan / Selection / Join / Agg）", TEAL)
    b.append(arrow(280, y, 280, y + 22, color=TEAL, sw=2))
    y += 22
    y = layer_box(b, y, "③", "逻辑优化：规则重写",
                  "谓词下推、列裁剪、外连接消除、Join 重排、TopN 下推", TEAL)
    b.append(arrow(280, y, 280, y + 22, color=TEAL, sw=2))
    y += 22
    y = layer_box(b, y, "④", "物理优化：按代价选计划",
                  "枚举 Scan / Join / Agg 实现；行数 × 单位代价", PURPLE)
    b.append(arrow(280, y, 280, y + 22, color=PURPLE, sw=2))
    y += 22
    y = layer_box(b, y, "⑤", "执行器：Chunk 批量 + 向量化",
                  "Open / Next(Chunk) / Close；默认每批最多 1024 行", AMBER)
    b.append(arrow(280, y, 280, y + 22, color=AMBER, sw=2))
    y += 22
    y = layer_box(b, y, "⑥", "下推：Cop task → TiKV DAG",
                  "Scan / Selection / Projection / 部分 Agg / TopN", AMBER)

    y = footer_box(b, y, [
        "优化器决定怎么算；执行器决定算多快（Chunk + 向量化）",
        "统计信息估错行数，访问路径与 Join 顺序就可能跟着错",
        "8.5 默认 v1 路径（cascades 默认 OFF）；Cascades 可选",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 统计信息与行数估算", "直方图 + TopN：行数从哪来",
                  ["直方图记录上下界、累计行数、NDV 与 Repeat",
                   "等值查 TopN；范围在桶内插值；多列用 v2 采样"])

    y = section(b, y, "① users.age 的直方图（示意）")
    base_y = y + 150
    max_h = 92
    bars = [(35, "10–20"), (55, "20–30"), (40, "30–40")]
    for i, (cnt, lab) in enumerate(bars):
        bx = 48 + i * 160
        bh = round(cnt / 55 * max_h)
        b.append(f'<rect x="{bx}" y="{base_y - bh}" width="96" height="{bh}" rx="6" '
                 f'fill="{TEAL}" fill-opacity="0.22" stroke="{TEAL}" stroke-width="1.5"/>')
        b.append(txt(bx + 48, base_y - bh - 8, f"{cnt} 行", 14, INK, "600", anchor="middle"))
        b.append(txt(bx + 48, base_y + 18, lab, 13.5, SUB, anchor="middle"))
    b.append(f'<line x1="40" y1="{base_y}" x2="524" y2="{base_y}" stroke="{LINE}" stroke-width="1.5"/>')
    y = base_y + 44
    b.append(txt(24, y, "NDV 每桶 10；Count 是累计行数；Repeat 记上界重复", 13.5, SUB))
    y += 30

    y = section(b, y, "② 怎么估算")
    y = rows_card(b, y, [
        ("age = 25", "落在 [20,30)：桶内 55 行 / NDV 10 ≈ 5~6 行"),
        ("age BETWEEN 20 AND 35", "跨桶插值：55 + 半个桶（40×5/10）≈ 75 行"),
        ("name = 'Alice'（TopN）", "TopN 直接给精确频次，如 120 行"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=52)

    y = section(b, y, "③ 数据与更新")
    y = card(b, y, [
        "ANALYZE v2 默认：256 桶、TopN 100、CM Sketch 2048×5",
        "自动 ANALYZE：修改行/总行数 ≥ 0.5 触发；并发 3",
        "v2 多列条件用样本估计；v1 独立相乘，相关性差",
    ], color=PURPLE, size=15, line_h=26)

    y = footer_box(b, y, [
        "Histogram 的 NDV 不包含 TopN；TopN 记录精确频次",
        "Correlation 影响范围与等值估算；列和索引分别收集",
        "统计过期 → 行数估错 → 索引 / Join 选择错",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 代价模型", "候选计划：谁更便宜？",
                  ["同一个 WHERE 的三条路径：行数 × 行宽 × 单位代价",
                   "TableReader 再加网络代价，并除以 DistSQL 并发（默认 15）"])

    y = section(b, y, "① 同一个查询的三条路径（示意）")
    y = rows_card(b, y, [
        ("TableFullScan", "扫全表 130 行 × 行宽；不回表；扫描代价大"),
        ("IndexRangeScan（age 索引）", "索引过滤出约 75 行；取 name 需回表 75 次"),
        ("IndexLookUp（覆盖索引免回表）", "index 侧 + (table 侧 + double-read)/并发"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=52)

    y = section(b, y, "② 代价相加")
    y = card(b, y, [
        "scan：行数 × 行宽 × 扫描因子",
        "net：跨节点传输的数据量",
        "cpu：过滤、投影、聚合、排序",
        "mem / disk：哈希表、排序缓冲、落盘",
        "TableReader = (child + net) / 并发（默认 15）",
    ], color=TEAL, size=15, line_h=25)

    y = section(b, y, "③ 为什么索引不一定好")
    y = card(b, y, [
        "选择性低（返回行占比高）：回表 + 随机读更贵",
        "覆盖索引免回表；但索引列宽 / 行多仍可能输给全表扫",
        "统计估错会反转结论：estRows 偏小 → 高估索引收益",
    ], color=AMBER, size=15, line_h=26)

    y = footer_box(b, y, [
        "代价是抽象单位，不是毫秒；真实耗时看 EXPLAIN ANALYZE",
        "优化先修统计信息，再用 hint / binding 兜底",
        "Join 侧同理：build 侧大小、Hash / Index / Merge 都靠代价比较",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · Chunk 与执行器", "用 Chunk 按批拉数据",
                  ["火山模型：每个算子 Open / Next / Close；Next 返回 Chunk",
                   "一列连续存储；向量化表达式整列计算；默认最多 1024 行"])

    y = section(b, y, "① 算子链（一条 GROUP BY 查询）")
    y = layer_box(b, y, "①", "TableReader（cop[tikv]）",
                  "按 Region 拉 Chunk；每批最多 1024 行", BLUE)
    b.append(arrow(280, y, 280, y + 22, color=BLUE, sw=2))
    y += 22
    y = layer_box(b, y, "②", "Selection / Projection",
                  "向量化过滤；sel 标记选中行；只投影需要的列", TEAL)
    b.append(arrow(280, y, 280, y + 22, color=TEAL, sw=2))
    y += 22
    y = layer_box(b, y, "③", "HashAggregation",
                  "按分组键建哈希表聚合；内存超限可落盘", PURPLE)
    b.append(arrow(280, y, 280, y + 22, color=PURPLE, sw=2))
    y += 22
    y = layer_box(b, y, "④", "TopN / Limit",
                  "堆维护 TopN；Limit 可提前停止", AMBER)
    y += 18

    y = section(b, y, "② Chunk 长什么样（列式）")
    y = card(b, y, [
        "id   = [1, 2, 3]",
        "age  = [20, 21, 22]",
        "name = [Alice, Bob, Carol]",
        "一列一块连续内存；一列一个 Column；同行跨列不连续",
    ], color=BLUE, size=15.5, line_h=25)

    y = section(b, y, "③ 为什么快")
    y = card(b, y, [
        "批量：摊薄每次 Next 调用的开销",
        "列式：只读用到的列，配合向量化表达式整列计算",
        "池化：Chunk 内存复用，减少 GC 压力",
    ], color=TEAL, size=15.5, line_h=26)

    y = footer_box(b, y, [
        "Executor：Open → Next(*Chunk) → Close；Chunk 可能只有部分行有效",
        "内存配额默认 1GB（tidb_mem_quota_query）；超限可落盘 / 报错",
        "Coprocessor 端同样按批执行，返回的也是 Chunk 列表",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 下推与 Coprocessor", "下推：把计算送到数据旁",
                  ["下推：Scan、Selection、Projection、部分 Agg、TopN",
                   "留在 root：HashJoin、Window、相关子查询、复杂 UDF"])

    y = section(b, y, "① 计算发生在哪")
    y = rows_card(b, y, [
        ("TiDB root", "HashJoin / MergeJoin / Window / 复杂子查询；汇总结果"),
        ("TiKV cop[tikv]", "Scan、Selection、Projection、部分 Agg、TopN、Limit"),
        ("TiFlash mpp[tiflash]", "列存 + MPP 并行；优化器按代价选路（T6 细讲）"),
    ], color=BLUE, title_size=16, desc_size=14.5, row_h=50)

    y = section(b, y, "② 举例：按城市统计 20~35 岁用户")
    y = card(b, y, [
        "SELECT city, COUNT(*) FROM users",
        "WHERE age BETWEEN 20 AND 35 GROUP BY city",
        "ORDER BY COUNT(*) DESC LIMIT 10",
    ], color=PURPLE, size=14.5, line_h=24)
    y += 10
    y = card(b, y, [
        "cop：Scan + Filter + 部分 HashAgg（按 city 预聚合）",
        "root：HashAgg（合并局部结果）+ TopN + Limit",
        "网络只传 (city, 局部 count)，不传原始行",
    ], color=TEAL, size=15.5, line_h=26)

    y = section(b, y, "③ 下推的边界")
    y = card(b, y, [
        "能下推：Scan、Selection、Projection、部分 Agg、TopN",
        "通常不下推：HashJoin、Window、相关子查询、复杂 UDF",
        "不是越多越好：省网络 vs 表达式能力 / 代价权衡",
    ], color=AMBER, size=15, line_h=26)

    y = footer_box(b, y, [
        "EXPLAIN 的 task 列：cop[tikv] 表示在 TiKV，root 在 TiDB",
        "TiKV 的能力以 tidb_query_executors 为准",
        "TiFlash MPP 的 join 下推与重分区见 T6",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 慢 SQL 排查", "慢 SQL 排查：先看哪里",
                  ["EXPLAIN ANALYZE：estRows 与 actRows 的差距是第一线索",
                   "顺序：统计信息 → 访问路径 → Join / 算子 → 下推 → 内存 / 缓存"])

    y = section(b, y, "① 三步定位")
    y = step(b, y, "① 看估算 vs 实际",
             "EXPLAIN ANALYZE：estRows 与 actRows 差距大 → 先查统计", BLUE)
    y = step(b, y, "② 看访问路径",
             "全表扫 / 索引 / 回表；函数包列与隐式转换会让索引失效", TEAL)
    y = step(b, y, "③ 看算子与下推",
             "Join 顺序、Sort 落盘、HashAgg 内存、root 还是 cop", PURPLE,
             arrow_next=False)

    y = section(b, y, "② 常见症状 → 处理")
    y = card(b, y, [
        "统计健康度低 → ANALYZE；紧急用 hint / binding 兜底",
        "索引不走 → 去函数包列、校正类型/字符集、看选择性",
        "HashAgg / Join 内存大 → 调内存或拆 SQL；看落盘",
        "Plan Cache 未命中 → SQL 参数化；看缓存大小（默认 100）",
    ], color=AMBER, size=15, line_h=26)

    y = section(b, y, "③ 默认参数速查")
    y = card(b, y, [
        "chunk 1024；DistSQL 并发 15；执行器并发 5",
        "内存配额 1GB；analyze_version=2；auto_ratio=0.5",
        "prepared plan cache ON（100 条）；Cascades OFF",
    ], color=GREY, size=15.5, line_h=26)

    y = footer_box(b, y, [
        "优化器相信统计信息：统计错了，计划就错了",
        "hint / binding 是兜底；先修统计信息，再固定计划",
        "8.5 默认走 v1 优化器，Cascades 需显式开启",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-sql-pipeline", fig1), ("fig2-stats-histogram", fig2),
                     ("fig3-cost-choice", fig3), ("fig4-chunk-exec", fig4),
                     ("fig5-pushdown", fig5), ("fig6-slow-sql", fig6)):
        svg_path = Path(f"/tmp/t4-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
