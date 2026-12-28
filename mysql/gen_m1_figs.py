#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 M1 内容配图（手机版）：InnoDB 存储层次与 16KB 页结构。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, card, footer_box, header, rect, render, section, step,
                        svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-InnoDB页结构-figs"


def band(b, y, left, title, desc, color, h=52):
    """页内字节分段：左侧偏移标签 + 右侧说明。"""
    lw = 110
    b.append(rect(M, y, lw - 4, h, PAPER, LINE, r=8))
    b.append(txt(M + 6, y + h / 2 + 5, left, 12.5, color, "600", family=M))
    b.append(rect(M + lw, y, 512 - lw, h, CARD, LINE, r=8))
    b.append(f'<rect x="{M+lw}" y="{y}" width="4" height="{h}" rx="2" fill="{color}"/>')
    b.append(txt(M + lw + 16, y + 21, title, 16, INK, "700"))
    b.append(txt(M + lw + 16, y + 41, desc, 13.5, SUB))
    return y + h + 8


def fig1():
    b, y = header("图 1 · InnoDB 存储层次", "一张表怎么层层装进页",
                  ["表（索引）→ 表空间 → 段 → 区 → 页 → 行",
                   "页是 IO、Buffer Pool 与 B+ 树节点的最小单位"])

    y = section(b, y, "① 从表到行：六层")
    y = step(b, y, "表 / 索引", "一张表 = 一棵聚簇索引 B+ 树；每个二级索引也是一棵", BLUE)
    y = step(b, y, "表空间 .ibd", "默认每表一个文件；所有索引页都在同一表空间", BLUE)
    y = step(b, y, "段 segment", "每个索引分叶子段、非叶子段（inode 记录段头）", TEAL)
    y = step(b, y, "区 extent", "16KB 页时：1 区 = 64 页 = 1MB（FSP_EXTENT_SIZE）", TEAL)
    y = step(b, y, "页 page", "16KB；叶子页存行，内部页存键 + 子页号", AMBER)
    y = step(b, y, "行 record", "COMPACT：主键 + trx_id 6B + roll_ptr 7B + 列值", AMBER,
             arrow_next=False)

    y = section(b, y, "② 表空间里不只有索引页")
    y = card(b, y, [
        "前几页：FSP_HDR / IBUF_BITMAP / INODE / XDES",
        "FIL_PAGE_INDEX = 17855 才是 B+ 树页",
        "还有 undo / blob / 系统页；页号 × 16KB = 文件偏移",
    ], color=PURPLE, size=17, line_h=27)

    y = footer_box(b, y, [
        "区是空间分配单位，一个区只属于一个段",
        "页大小固定 16KB（默认）；所有层级都靠页号与偏移定位",
        "行在聚簇索引叶子页里按主键有序；二级索引叶子另存 索引列+主键",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · InnoDB 页结构", "一页 16KB 里有什么",
                  ["File Header → Page Header → 记录", "→ Page Directory → Trailer"])

    y = section(b, y, "① 一张索引页的七段")
    y = card(b, y, ["File Header：38B",
                    "Page Header：56B",
                    "Infimum / Supremum：两条哨兵",
                    "User Records：next_record 链（key 顺序）",
                    "Free Space：PAGE_HEAP_TOP 起",
                    "Page Directory：2B / slot",
                    "File Trailer：8B"], color=BLUE)
    b.append(txt(M, y - 2, "偏移 0 / 38 / 94 / 99；目录从页尾向前；最后 8B 是 Trailer", 15, SUB))
    y += 26

    y = section(b, y, "② COMPACT 记录头：rec 之前的 5 字节")
    y = step(b, y, "info(4b) + n_owned(4b)", "deleted / min_rec / version / instant", BLUE)
    y = step(b, y, "heap_no(13b) + status(3b)", "0 普通 · 1 节点 · 2 inf · 3 sup", TEAL)
    y = step(b, y, "next_record(16b)", "页内偏移，指向下一条记录", AMBER, arrow_next=False)
    b.append(txt(M, y - 2, "rec - offs 读取；REC_NEXT = rec - 2；heap_no 插入顺序、next 链 key 顺序",
                 14, SUB))
    y += 26

    y = section(b, y, "③ Page Directory：页尾的稀疏目录")
    y = card(b, y, ["slot 2 字节：记录相对页起点的偏移",
                    "从页尾向前生长（PAGE_DIR = 8）",
                    "slot 指向组内最后一条；n_owned = 组大小",
                    "每组 4~8 条（MIN=4、MAX=8）",
                    "查找：二分 slot → 组内线性"], color=TEAL)

    y = section(b, y, "④ 记住这些数字")
    y = card(b, y, ["16384  默认页大小",
                    "38  File Header · 56  Page Header",
                    "94  PAGE_DATA 起点",
                    "5  COMPACT 记录头 · 4~8  每组记录数",
                    "8  File Trailer · 17855  FIL_PAGE_INDEX"], color=AMBER)

    y = section(b, y, "⑤ 页与页：同层双向链表 + B+ 树层级")
    y = card(b, y, ["Page n-1 ↔ Page n ↔ Page n+1",
                    "同一 PAGE_LEVEL：PREV / NEXT 双链",
                    "PAGE_LEVEL=0：叶子页，存行",
                    ">0：非叶子页，存 键 + 子页号",
                    "根页分裂 → 树高 + 1"], color=PURPLE)

    return svg(y + 16, b)


def fig3():
    b, y = header("图 3 · 页物理布局（示意）", "一页 16KB 的字节地图",
                  ["偏移 0 → 16383：固定段在前，记录向上长，目录从页尾向前",
                   "示意图，不按字节比例；括号里是真实字节范围"])

    y = section(b, y, "① 从低地址到高地址")
    y = band(b, y, "0–37", "File Header（38B）",
             "页号 / 页类型 / PREV / NEXT / LSN / space_id", BLUE)
    y = band(b, y, "38–93", "Page Header（56B）",
             "PAGE_N_HEAP / PAGE_LEVEL / INDEX_ID + 2×FSEG 头", BLUE)
    y = band(b, y, "94–106", "Infimum 记录（13B）",
             "5B 记录头 + 8B 数据（infimum\\0）", GREY)
    y = band(b, y, "107–119", "Supremum 记录（13B）",
             "5B 记录头 + 8B 数据（supremum）", GREY)
    y = band(b, y, "120–…", "User Records",
             "5B 头 + 变长/NULL 位图 + 行数据；next_record 串链", TEAL, h=56)
    y = band(b, y, "…–…", "Free Space",
             "PAGE_HEAP_TOP 到目录起点；新记录在这里分配", AMBER)
    y = band(b, y, "…–16375", "Page Directory（向后生长）",
             "2B / slot，指向组内最后一条；二分 → 组内线性", TEAL)
    y = band(b, y, "16376–16383", "File Trailer（8B）",
             "旧 LSN 低 32 位 + checksum（与页头呼应）", PURPLE)

    y = footer_box(b, y, [
        "rec 指向数据起点；5B 记录头与变长/NULL 元信息在它之前",
        "Page Directory 从页尾向前生长：PAGE_DIR = 8（Trailer 之前）",
        "一页 16384 字节 < 65536：记录间偏移用 2 字节",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 主键查询的端到端流程", "从根页到叶子，逐层下降",
                  ["输入：主键 key + dict_index_t 根页号", "输出：叶子页上的行记录 / 未命中"])

    y = section(b, y, "① 每一层都做同一件事")
    y = step(b, y, "根页 page_no", "dict_index_t.page；缺页先从磁盘读入", BLUE)
    y = step(b, y, "页内二分", "page_cur_search_with_match 二分 slot", TEAL)
    y = step(b, y, "组内线性", "next_record 链最多比较 4~8 条", TEAL)
    y = step(b, y, "读 PAGE_LEVEL", "0 = 叶子，>0 = 节点指针页", PURPLE, arrow_next=False)

    y = section(b, y, "② 分支：继续下降还是返回")
    y = card(b, y, ["LEVEL > 0：取记录尾部子页号",
                    "→ 读子页，回到「页内二分」",
                    "LEVEL = 0：叶子页，拿到整行",
                    "→ 输出；落在哨兵两侧则未命中"], title="分支判断", color=AMBER)

    y = section(b, y, "③ 代价与边界")
    y = footer_box(b, y, ["每层都可能缺页，一次 IO 读一整页 16KB",
                          "Buffer Pool 命中只省 IO，页内比较仍要做",
                          "页内查找 = 目录二分 + 组内线性"])

    return svg(y + 16, b)


def fig5():
    b, y = header("图 5 · 插入记录与页分裂决策", "页内先写入，空间不够才分裂",
                  ["先分配空间、挂链、维护目录", "两个容量边界：组大小与页空间"])

    y = section(b, y, "① 页内写入：三个动作")
    y = step(b, y, "在 PAGE_HEAP_TOP 分配", "写 5B 记录头 + 变长列表 + NULL 位图", BLUE)
    y = step(b, y, "挂 next_record 链", "按 key 顺序改前驱的 next 指针", BLUE)
    y = step(b, y, "更新页头与目录", "HEAP_TOP / N_RECS / n_owned", BLUE, arrow_next=False)

    y = section(b, y, "② 两个容量边界")
    y = card(b, y, ["组 ≤ 8 且页空间够：写入完成",
                    "组 > 8：page_dir_split_slot 拆组",
                    "页空间不够：进入页分裂分支"], title="判断顺序", color=AMBER)

    y = section(b, y, "③ 分裂：失败回退路径")
    y = step(b, y, "btr_page_split_and_insert", "页拆成两半，中间键提升父页", RED)
    y = step(b, y, "父页也满？", "是 → 继续向上递归分裂", RED)
    y = step(b, y, "根页分裂", "btr_root_raise_and_insert，树高 +1", RED, arrow_next=False)

    y = footer_box(b, y, ["分裂代价：多页分配、父页修改、兄弟链表维护",
                          "删除只打 REC_INFO_DELETED_FLAG，空间可复用",
                          "随机插入更容易触发分裂，带来写放大"])

    return svg(y + 16, b)


def fig6():
    b, y = header("图 6 · 行记录的物理布局", "COMPACT 行记录：从记录头到列值",
                  ["示例行：(id=1, name='Alice', age=30)，聚簇索引叶子记录",
                   "低地址 → 高地址（示意，不按字节比例）"])

    y = section(b, y, "① rec 之前的元信息")
    y = band(b, y, "5B", "记录头",
             "info+n_owned 1B · heap_no+status 2B · next_record 2B", BLUE)
    y = band(b, y, "变长", "变长字段长度列表（按列逆序）",
             "本例只有 name 变长：VARCHAR(16) → 1B", TEAL)
    y = band(b, y, "NULL", "NULL 位图",
             "只列可空列：name、age 各 1 bit，按逆序 → 1B", AMBER)

    b.append(txt(M + 4, y + 14, "↓ rec 指向这里：下面是记录数据", 14.5, INK, "700"))
    y += 30

    y = section(b, y, "② 记录数据（rec 起，聚簇索引示例）")
    y = card(b, y, [
        "id · 8B（BIGINT 主键）",
        "DB_TRX_ID · 6B（最后修改事务 ID）",
        "DB_ROLL_PTR · 7B（指向 undo 版本链）",
        "name · 'Alice'（变长，实际 5B）",
        "age · 30（INT，4B）",
    ], color=BLUE, size=18, line_h=28)

    y = footer_box(b, y, [
        "聚簇索引的数据段：主键 → 事务 ID → 回滚指针 → 其余列",
        "二级索引记录的数据段 = 索引列 + 主键，回表靠主键（M2）",
        "REDUNDANT 头 6B 且无 NULL 位图；8.0 默认 DYNAMIC",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-storage-hierarchy", fig1),
                     ("fig2-page-overview", fig2),
                     ("fig3-page-layout", fig3),
                     ("fig4-lookup-flow", fig4),
                     ("fig5-insert-split", fig5),
                     ("fig6-record-layout", fig6)):
        svg_path = Path(f"/tmp/m1-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
