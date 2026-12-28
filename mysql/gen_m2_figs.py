#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M2 内容配图（手机版）：B+ 树、聚簇索引与二级索引。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, card, footer_box, header, rect, render, rows_card,
                        section, step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "02-B+树与聚簇索引-figs"


def code_box(b, y, lines, size=14, line_h=23, pad=12):
    n = len(lines)
    h = pad * 2 + line_h * n
    b.append(rect(24, y, 512, h, PAPER, LINE, r=10))
    ty = y + pad + size + 2
    for ln in lines:
        b.append(txt(36, ty, ln, size, INK, family=M))
        ty += line_h
    return y + h + 14


def page_box(b, y, title, rows, color=BLUE, row_size=14.5, row_h=24):
    """一个页（根页/叶子页）的方框：标题 + 若干记录行。"""
    h = 32 + 24 + len(rows) * row_h + 8
    b.append(rect(24, y, 512, h, CARD, LINE, r=10))
    b.append(f'<rect x="24" y="{y}" width="4" height="{h}" rx="2" fill="{color}"/>')
    b.append(txt(40, y + 24, title, 16, color, "700"))
    ty = y + 30 + 22
    for r in rows:
        b.append(txt(40, ty, r, row_size, INK, family=M))
        ty += row_h
    return y + h + 10


def fig1_users_clustered():
    b, y = header("图 1 · 聚簇索引：表就是这棵树", "users 表的 6 行，长在这棵树上",
                  ["主键 id 聚簇：叶子页存整行，按 id 有序",
                   "叶子页之间用 PREV / NEXT 双向链表相连"])

    y = section(b, y, "① 示例表")
    y = code_box(b, y, [
        "CREATE TABLE users (",
        "  id BIGINT PRIMARY KEY, name VARCHAR(16), age INT",
        ");",
        "-- 6 行：1 Alice 30 / 2 Bob 25 / 3 Carol 28",
        "--       4 Dave 33 / 5 Eve 22 / 6 Frank 40",
    ], size=13.5, line_h=22)

    y = section(b, y, "② B+ 树：根页指向两个叶子页")
    y = page_box(b, y, "根页 3 · PAGE_LEVEL=1（内部页）", [
        "路由：id ≤ 3  →  子页 4",
        "      id ≥ 4  →  子页 5",
    ], color=PURPLE, row_size=14.5)
    b.append(txt(40, y + 2, "从根页按主键定位子页；再到叶子页内二分目录 + 组内线性", 13.5, SUB))
    y += 26

    y = page_box(b, y, "叶子页 4 · PAGE_LEVEL=0（id 1–3）", [
        "id=1  name='Alice'  age=30",
        "id=2  name='Bob'    age=25",
        "id=3  name='Carol'  age=28",
    ], color=BLUE, row_size=14.5, row_h=25)
    b.append(txt(280, y + 4, "PREV ← 同一层双向链表 → NEXT", 13.5, TEAL, anchor="middle"))
    y += 26

    y = page_box(b, y, "叶子页 5 · PAGE_LEVEL=0（id 4–6）", [
        "id=4  name='Dave'   age=33",
        "id=5  name='Eve'    age=22",
        "id=6  name='Frank'  age=40",
    ], color=BLUE, row_size=14.5, row_h=25)

    y = footer_box(b, y, [
        "一张表没有独立的「数据文件」：行就存在聚簇索引叶子页里",
        "叶子记录：id 8B + DB_TRX_ID 6B + DB_ROLL_PTR 7B + name + age",
        "自增主键总是追加到最右叶子页：顺序写、少分裂",
    ])
    return svg(y + 20, b)


def fig2_secondary_backtable():
    b, y = header("图 2 · 二级索引与回表", "按 name 查：先走 idx_name，再回聚簇索引",
                  ["idx_name 叶子记录 = name + 主键 id，按 name 排序",
                   "覆盖索引不回表；否则拿 id 再查一次聚簇索引"])

    y = section(b, y, "① 二级索引 idx_name 的叶子页（按 name 排序）")
    y = page_box(b, y, "idx_name 叶子页", [
        "('Alice', 1)   ('Bob', 2)    ('Carol', 3)",
        "('Dave', 4)    ('Eve', 5)    ('Frank', 6)",
    ], color=TEAL, row_size=14, row_h=25)
    b.append(txt(40, y + 2, "查 name='Carol' → 定位 ('Carol', 3) → 取出主键 id=3", 14, INK, "600"))
    y += 28

    y = section(b, y, "② 回表：拿主键 id=3 查聚簇索引")
    y = rows_card(b, y, [
        ("覆盖索引", "只查 name、id：索引里就有 → 直接返回（Using index）"),
        ("需要回表", "SELECT * ... → 拿 id=3 去聚簇索引叶子找整行 (3,'Carol',28)"),
    ], color=AMBER, title_size=17, desc_size=15.5, row_h=52)

    y = page_box(b, y, "聚簇索引叶子页（按 id 排序）", [
        "id=2  name='Bob'    age=25",
        "id=3  name='Carol'  age=28   ← 命中",
        "id=4  name='Dave'   age=33",
    ], color=BLUE, row_size=14.5, row_h=25)

    y = footer_box(b, y, [
        "二级索引叶子：索引列 + 主键；叶子之间也按索引顺序用 NEXT 串链",
        "UNIQUE 二级索引的叶子同样带主键（回表需要）",
        "回表次数 = 命中行数：N 条二级索引记录 → N 次聚簇索引查找",
    ])
    return svg(y + 20, b)


def fig3_btree_overview():
    b, y = header("图 3 · B+ 树与聚簇索引", "两棵树，一次回表",
                  ["聚簇叶子存整行；二级叶子存索引列 + 主键", "→ 回表查聚簇索引"])

    y = section(b, y, "① 聚簇索引 vs 二级索引")
    y = card(b, y, ["聚簇叶子：整行（主键 + trx_id + roll_ptr）",
                    "二级叶子：索引列 + 主键（UNIQUE 也带）",
                    "回表：二级索引 → 主键 → 聚簇索引",
                    "聚簇由主键决定；无主键用隐藏 DB_ROW_ID"], color=BLUE)

    y = section(b, y, "② B+ 树：根 → 叶子，同层用 PREV/NEXT 串起来")
    y = card(b, y, ["Root（PAGE_LEVEL=2）→ 内部页 → 叶子页（L=0）",
                    "非叶子页：键 + 4B 子页号（REC_STATUS_NODE_PTR）",
                    "叶子页之间是双向链表 → 范围扫描顺着走"], color=PURPLE)

    y = section(b, y, "③ 一次查找：树下降 + 目录二分 + 组内线性")
    y = step(b, y, "btr_cur_search", "从根页下降", TEAL)
    y = step(b, y, "page_cur_search", "目录 slot 二分", TEAL)
    y = step(b, y, "next_record", "组内线性 4~8 条", TEAL)
    y = step(b, y, "叶子页", "PAGE_LEVEL=0", TEAL, arrow_next=False)

    y = section(b, y, "④ 最左前缀：索引 (a,b,c) 的字典序")
    y = card(b, y, ["WHERE a=1 AND b=2 → 命中前缀 ✓",
                    "WHERE a=1 → 前缀范围 ✓",
                    "WHERE b=2 → 缺最左，不走 ✗",
                    "a=1 AND b>2 AND c=3 → b 范围后 c 失效"], color=AMBER)

    y = section(b, y, "⑤ 源码关键符号")
    y = card(b, y, ["DICT_CLUSTERED=1 · DICT_UNIQUE=2",
                    "n_fields（含追加主键）· n_uniq（唯一键长度）",
                    "PAGE_CUR_GE → L · btr_cur_search_to_nth_level",
                    "row_sel_get_clust_rec · btr_page_split_and_insert"], color=TEAL)

    y = section(b, y, "⑥ 主键决定插入方式")
    y = card(b, y, ["自增主键：追加最右叶子 → 顺序写、少分裂",
                    "UUID v4：打散到各页 → 页分裂多、写放大",
                    "主键会被每个二级索引复制 → 主键要短"], color=RED)

    return svg(y + 16, b)


def fig4_prefix_order():
    b, y = header("图 4 · 联合索引 (a,b,c) 的字典序", "最左前缀来自排序，不是规则",
                  ["叶子按 a → b → c 排，页间用 NEXT 串起来", "条件要能圈出有序空间里的连续区间"])

    y = section(b, y, "① 排序键的优先级")
    y = rows_card(b, y, [
        ("第一排序键 a", "a 不同直接决定先后，不会看 b、c"),
        ("第二排序键 b", "只有 a 相同，才继续比较 b"),
        ("第三排序键 c", "a、b 都相同，才轮到 c"),
    ], color=BLUE)

    y = section(b, y, "② 条件能圈出连续区间吗")
    y = rows_card(b, y, [
        ("a = 1", "圈出 a 固定的整段区间 ✓"),
        ("a = 1 AND b = 2", "继续缩到 b 固定的子区间 ✓"),
        ("a = 1 AND b > 2", "b 进入范围，c 不能再缩小 ✗"),
        ("b = 2", "缺少 a，满足 b 的记录分散 ✗"),
    ], color=AMBER)

    y = footer_box(b, y, ["等值列在前、范围列在后，让区间尽量短",
                          "范围条件之后的列不能继续用于缩小扫描",
                          "覆盖索引只看 SELECT 列表，与最左前缀是两回事"])
    return svg(y + 16, b)


def fig5_secondary_lookup():
    b, y = header("图 5 · 二级索引查询与回表", "先查二级树，再决定回不回表",
                  ["输入：索引列条件 + SELECT 列表", "输出：索引项或整行"])

    y = section(b, y, "① 二级索引下降")
    y = step(b, y, "二级索引根页", "dict_index_t.page 出发，按叶子键比较", BLUE)
    y = step(b, y, "每层页内定位", "目录二分 slot → next_record 组内线性", TEAL)
    y = step(b, y, "叶子记录", "索引列 + 追加的主键值", TEAL, arrow_next=False)

    y = section(b, y, "② 分支：要不要回表")
    y = card(b, y, ["覆盖索引：SELECT 列都在索引里",
                    "→ 直接返回，不回表（Using index）",
                    "不覆盖：取出主键值",
                    "→ 进入聚簇索引再查一次"], title="覆盖判定", color=AMBER)

    y = section(b, y, "③ 回表：再走一次树")
    y = step(b, y, "table->first_index()", "取聚簇索引，从根页开始", PURPLE)
    y = step(b, y, "用主键定位", "PAGE_CUR_LE 找到记录并核对主键", PURPLE)
    y = step(b, y, "返回整行", "完成；无命中则返回空", PURPLE, arrow_next=False)

    y = footer_box(b, y, ["多行命中：每条记录独立回表一次",
                          "范围扫描：沿叶子 NEXT 链继续下一页",
                          "二级索引无命中：不进入回表"])
    return svg(y + 16, b)


if __name__ == "__main__":
    for name, fn in (("fig1-users-clustered", fig1_users_clustered),
                     ("fig2-secondary-backtable", fig2_secondary_backtable),
                     ("fig3-btree-overview", fig3_btree_overview),
                     ("fig4-prefix-order", fig4_prefix_order),
                     ("fig5-secondary-lookup", fig5_secondary_lookup)):
        svg_path = Path(f"/tmp/m2-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
