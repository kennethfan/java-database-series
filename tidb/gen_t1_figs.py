#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 T1 内容配图（手机版，560px 逻辑宽）：TiDB 整体架构与 KV 映射。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, FAINT, GREY, INK, LINE, PAPER, PURPLE, RED,  # noqa: E402
                        SUB, TEAL, arrow, card, footer_box, header, rect, render,
                        rows_card, section, step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "01-整体架构-figs"


def role_box(b, x, y, w, h, title, lines, color=BLUE, title_size=17.5, line_size=14.5):
    """带左侧色条的角色方框：标题 + 若干行说明。"""
    b.append(rect(x, y, w, h, CARD, LINE, r=12))
    b.append(f'<rect x="{x}" y="{y}" width="5" height="{h}" rx="2.5" fill="{color}"/>')
    b.append(txt(x + 16, y + 26, title, title_size, color, "700"))
    ty = y + 52
    for i, ln in enumerate(lines):
        b.append(txt(x + 16, ty, ln, line_size, INK if i == 0 else SUB))
        ty += 25


def dlink(b, x1, x2, y, color=PURPLE):
    """虚线双向连接（PD 与 TiDB / TiKV）。"""
    b.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{color}" '
             f'stroke-width="2" stroke-dasharray="4,3"/>')
    b.append(f'<polygon points="{x2},{y} {x2-6},{y-5} {x2-6},{y+5}" fill="{color}"/>')
    b.append(f'<polygon points="{x1},{y} {x1+6},{y-5} {x1+6},{y+5}" fill="{color}"/>')


def code_box(b, y, lines, size=14, line_h=23, pad=12):
    """浅色等宽代码框；lines 支持 str 或 (text, color)。"""
    n = len(lines)
    h = pad * 2 + line_h * n
    b.append(rect(M, y, 512, h, PAPER, LINE, r=10))
    ty = y + pad + size + 2
    for ln in lines:
        text, color = ln if isinstance(ln, tuple) else (ln, INK)
        b.append(txt(M + 12, ty, text, size, color, family=M))
        ty += line_h
    return y + h + 14


def fig1():
    b, y = header("图 1 · 整体架构", "TiDB 集群：三层 + 列存扩展",
                  ["应用只连 TiDB；数据在 TiKV；PD 管路由与时钟",
                   "TiFlash 以 Raft Learner 异步同步，提供列存分析"])

    # 客户端
    cy = 150
    b.append(rect(M, cy, 512, 44, PAPER, BLUE, r=12))
    b.append(txt(280, cy + 28, "客户端 / 应用  ·  MySQL 协议 :4000", 15.5, BLUE, "700",
                 anchor="middle"))
    b.append(arrow(159, cy + 44, 159, cy + 80, color=BLUE, sw=2))

    # 左列：TiDB → TiKV → TiFlash
    role_box(b, M, 230, 270, 96, "TiDB 节点 × N（无状态）",
             ["SQL 解析 / 优化 / 执行 / 事务协调", "不存表数据，可水平扩展"], BLUE)
    b.append(arrow(159, 326, 159, 364, color=TEAL, sw=2))
    b.append(txt(176, 342, "读写请求", 13.5, TEAL))
    b.append(txt(176, 358, "Coprocessor DAG", 13, TEAL))

    role_box(b, M, 364, 270, 112, "TiKV 节点 × 3+（行存）",
             ["Region 副本 · Raft 多数派", "RocksDB · MVCC · 有状态"], TEAL)
    b.append(arrow(159, 476, 159, 514, color=PURPLE, sw=2))
    b.append(txt(176, 501, "Raft Learner 异步复制", 13.5, PURPLE))

    role_box(b, M, 514, 270, 82, "TiFlash 节点（列存）",
             ["列存副本 + MPP 分析", "异步 apply，不参与多数派"], PURPLE)

    # 右列：PD
    px, py, pw, ph = 322, 240, 214, 252
    b.append(rect(px, py, pw, ph, CARD, LINE, r=12))
    b.append(f'<rect x="{px}" y="{py}" width="5" height="{ph}" rx="2.5" fill="{AMBER}"/>')
    b.append(txt(px + 16, py + 28, "PD 集群 × 3/5", 17.5, AMBER, "700"))
    lines = [
        "etcd：成员 / 选主",
        "元数据：Region 路由",
        "TSO：全局时间戳",
        "调度：副本 / Leader",
    ]
    ty = py + 56
    for ln in lines:
        b.append(txt(px + 16, ty, ln, 14, INK))
        ty += 25
    b.append(f'<line x1="{px+16}" y1="{ty-8}" x2="{px+pw-16}" y2="{ty-8}" '
             f'stroke="{LINE}" stroke-width="1"/>')
    ty += 14
    b.append(txt(px + 16, ty, "给 TiDB：TSO / 路由", 14, SUB))
    ty += 24
    b.append(txt(px + 16, ty, "给 TiKV：心跳 / 调度", 14, SUB))
    ty += 24
    b.append(txt(px + 16, ty, "不在数据路径上", 13.5, AMBER, "600"))

    # PD 虚线连接：TiDB / TiKV
    dlink(b, 294, 322, 284)
    dlink(b, 294, 322, 420)

    y = 620
    y = footer_box(b, y, [
        "客户端只连 TiDB；读写发往 TiKV 的 Region Leader",
        "PD 不在数据路径上：给 TiDB 时钟/路由，给 TiKV 调度",
        "Region 默认 3 副本；TiFlash 通过 Learner 异步同步",
    ])
    return svg(y + 20, b)


def fig2():
    """一张 users 表如何变成 TiKV 里的 key-value。"""
    b, y = header("图 2 · 表如何映射成 KV", "一张 users 表，在 KV 里长什么样",
                  ["tableID=100；主键聚簇；二级索引 idx_name",
                   "所有 key 按字节序排好，Region 按区间切分"])

    y = section(b, y, "① SQL 表（示例）")
    y = code_box(b, y, [
        "CREATE TABLE users (",
        "  id   BIGINT PRIMARY KEY,",
        "  name VARCHAR(16),",
        "  age  INT,",
        "  KEY idx_name (name)",
        ");  -- tableID=100, idx_name：indexID=1",
    ], size=14, line_h=23)

    y = section(b, y, "② 每一行 → 一个行 key + 一份行 value")
    y = code_box(b, y, [
        "(1, 'Alice', 30)  →  t100_r1  →  rowcodec 列值",
        "(2, 'Bob',   25)  →  t100_r2",
        "(3, 'Carol', 28)  →  t100_r3",
    ], size=13.5, line_h=23)
    y = rows_card(b, y, [
        ("表", "tableID=100；同一张表的所有 key 共享前缀 t100"),
        ("行记录（主键聚簇）", "key=t100_r{id}；value=rowcodec 编码的列值"),
        ("二级索引 idx_name", "key=t100_i1{name}{handle}；value 很小"),
    ], color=BLUE, title_size=17.5, desc_size=15.5, row_h=48)

    y = section(b, y, "③ 同一张表的 key 按字节序排列")
    y = code_box(b, y, [
        ("t100_i1_Alice_1   ← idx_name 索引项（_i 在前）", TEAL),
        ("t100_i1_Bob_2     ← 索引项", TEAL),
        ("t100_i1_Carol_3   ← 索引项", TEAL),
        ("t100_r1           ← id=1 的行记录（_r 在后）", BLUE),
        ("t100_r2           ← id=2 的行记录", BLUE),
        ("t100_r3           ← id=3 的行记录", BLUE),
    ], size=13.5, line_h=22)

    y = footer_box(b, y, [
        "示意简写：实际 key = t + 8B tableID + _r/_i + 编码值/handle",
        "TiKV 不认识表结构，只看到有序 KV；解析靠 TiDB 的 tablecodec",
        "同一表的行与索引都在 t100 前缀下，_i 排在 _r 前面",
    ])
    return svg(y + 20, b)


def fig3():
    """有序 key 如何切成 Region，以及每个 Region 的 3 副本。"""
    b, y = header("图 3 · Region 切分与副本", "有序 Key → Region → 3 副本",
                  ["每个 Region 是一段连续 key 区间 + 一个 Raft 组",
                   "超过阈值就分裂（8.5 默认 256MB），由 PD 调度"])

    y = section(b, y, "① 还是 users 表：按 key 区间切成 3 个 Region")
    y = code_box(b, y, [
        "Region 1  [t100,    t100_r1)  →  t100_i1* 三个索引项",
        "Region 2  [t100_r1, t100_r3)  →  t100_r1、t100_r2",
        "Region 3  [t100_r3, t101)     →  t100_r3",
    ], size=13.5, line_h=24)
    b.append(txt(M, y + 2, "示意切分：实际由 256MB / key 数阈值 + PD 调度决定", 13.5, SUB))
    y += 28

    y = section(b, y, "② 每个 Region 是一个 Raft 组（默认 3 副本）")
    y = step(b, y, "Region 2 的副本", "TiKV-A（Leader） · TiKV-B / C（Follower）", TEAL)
    y = step(b, y, "写路径", "Leader 写 Raft 日志 → 多数派确认 → 提交", TEAL)
    y = step(b, y, "apply", "每个副本 apply 同一条日志，写自己的 RocksDB", TEAL,
             arrow_next=False)

    y = section(b, y, "③ PD 记录什么")
    y = card(b, y, [
        "Region 范围、每个副本的位置、谁是 Leader",
        "收到心跳后，决定补副本、迁 Leader、触发分裂",
        "调度由 TiKV 执行，不改变 SQL 层的逻辑",
    ], color=AMBER, size=18, line_h=28)

    y = footer_box(b, y, [
        "表越大 Region 越多：Region 是复制与调度的最小粒度",
        "3 副本可挂 1 个；PD 补副本、迁 Leader、触发分裂",
        "客户端缓存路由后读写直达 Region Leader",
    ])
    return svg(y + 20, b)


def fig4():
    """TiKV 物理存储：MVCC 三种记录 + Raft + RocksDB。"""
    b, y = header("图 4 · TiKV 内部存储", "一条行记录怎么落进 RocksDB",
                  ["TiKV key = z + 编码后的用户 key [+ 8B 时间戳]",
                   "MVCC 三 CF（default / lock / write）+ Raft 日志复制"])

    y = section(b, y, "① 用户 key t100_r1 在 TiKV 里拆成三种记录")
    b.append(txt(M, y + 2, "用户 key：t100_r1（value = rowcodec 编码的 'Alice' 行）", 15.5, INK))
    y += 28
    y = card(b, y, [
        ("default CF · 数据", BLUE),
        ("z + enc(key) + start_ts  →  rowcodec 行值", SUB),
        ("lock CF · 锁", AMBER),
        ("z + enc(key)  →  锁信息（primary、start_ts、ttl）", SUB),
        ("write CF · 提交记录", TEAL),
        ("z + enc(key) + commit_ts  →  write 记录", SUB),
    ], line_h=26, size=17.5)
    b.append(txt(M, y + 2, "z 是数据前缀（local key 以 0x01 开头）；ts 是 64 位 TSO", 13.5, SUB))
    y += 28

    y = section(b, y, "② 一次写入：先过 Raft，再 apply 到 RocksDB")
    y = step(b, y, "① Raft 复制", "prewrite / commit 都先写 Raft 日志、复制多数派", TEAL)
    y = step(b, y, "② prewrite 生效", "default CF 写行值 + lock CF 写锁", BLUE)
    y = step(b, y, "③ commit 生效", "write CF 写提交记录 + 删除 lock", TEAL)
    y = step(b, y, "④ 落盘", "RocksDB：WAL → memtable → SST，后台 compaction", BLUE,
             arrow_next=False)

    y = footer_box(b, y, [
        "读：write CF 找 ≤ read_ts 的最新提交，再查 default / lock",
        "RocksDB 是 LSM：写 memtable/WAL，后台 compaction 成 SST",
        "TiKV 只认 KV 字节；Schema 与表/索引语义在 TiDB 侧",
    ])
    return svg(y + 20, b)


def fig5():
    """一次查询的路径。"""
    b, y = header("图 5 · 一次查询的路径", "一条 SELECT 怎么走完",
                  ["点查走 PointGet；范围扫描 / 聚合走 Coprocessor",
                   "缓存 TSO 与 Region 路由，减少对 PD 的往返"])

    y = section(b, y, "① 五个步骤")
    y = step(b, y, "① 客户端 → TiDB:4000", "MySQL 协议；parser 得到 AST", BLUE)
    y = step(b, y, "② 编译与优化", "executor.Compile → planner.Optimize", BLUE)
    y = step(b, y, "③ 取 TSO + 路由", "PD 给 start_ts 与 Region/Leader", AMBER)
    y = step(b, y, "④ 发到 Region Leader", "gRPC 到 TiKV：点查或 Coprocessor", TEAL)
    y = step(b, y, "⑤ 返回并汇总", "TiKV 读 RocksDB，TiDB 汇总结果", TEAL, arrow_next=False)

    y = section(b, y, "② 两条分支")
    y = card(b, y, [
        "点查：PointGetPlan → kv.Get → Region Leader 快照读",
        "范围/聚合：DAG 下推 TiKV，TiDB 只汇总少量结果",
        "TiFlash 分支：BatchCop 走批量协处理器",
    ], color=TEAL)

    y = footer_box(b, y, [
        "TiDB 4000/10080 · TiKV 20160/20180 · PD 2379/2380",
        "Region 默认 3 副本；8.5 默认分裂阈值 256MB",
        "表键前缀 t；行 _r；索引 _i；TSO 低 18 位逻辑",
    ])
    return svg(y + 20, b)


def fig6():
    """故障域与可用性。"""
    b, y = header("图 6 · 故障域与可用性", "谁挂了会怎样",
                  ["不同组件的角色不同，影响面也不同",
                   "生产默认：TiKV 3 副本，PD 3/5 成员"])

    y = section(b, y, "① 逐项对照")
    y = card(b, y, [
        ("TiDB 节点挂", BLUE),
        ("连接断开、未提交事务失败；重连其他 TiDB", SUB),
        ("TiKV 单副本挂", TEAL),
        ("多数派仍在，写入继续；PD 会补副本", SUB),
        ("Region Leader 挂", AMBER),
        ("短时不可读写，Raft 重选 Leader 后恢复", SUB),
        ("PD Leader 挂", PURPLE),
        ("选主期间新 TSO / 元数据写等待", SUB),
        ("PD 多数派挂", RED),
        ("新事务无法取 TSO，调度停止，DDL 受影响", SUB),
        ("TiFlash 挂", PURPLE),
        ("不影响 TiKV 提交；只影响走 TiFlash 的查询", SUB),
    ], line_h=25, size=16.5)

    y = section(b, y, "② 关键判断")
    y = step(b, y, "多数派 = floor(N/2) + 1", "3 副本可挂 1 个；2 副本挂 1 个就不够", AMBER)
    y = step(b, y, "单副本 ≠ 高可用", "1 TiKV 只是测试拓扑；节点挂 = 数据不可用", RED,
             arrow_next=False)

    y = footer_box(b, y, [
        "细节见 T2（Raft 选主）、T5（PD 高可用与 TSO）、T9（运维排查）",
        "T3：TSO 被事务使用；T6：TiFlash 回退与一致性等待",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-architecture", fig1), ("fig2-table-to-kv", fig2),
                     ("fig3-regions", fig3), ("fig4-tikv-storage", fig4),
                     ("fig5-query-path", fig5), ("fig6-failure-modes", fig6)):
        svg_path = Path(f"/tmp/t1-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
