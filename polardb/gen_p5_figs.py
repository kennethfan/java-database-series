#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P5 内容配图（手机版，560px 逻辑宽）：高可用模式、切换、半同步与备份恢复。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "05-高可用与备份恢复-figs"


def fig1():
    b, y = header("图 1 · 高可用模式", "故障域不同，RTO/RPO 不同",
                  ["单 AZ：3 副本；双 AZ：存储热备 / +计算热备（6 副本）",
                   "三 AZ：Primary+Standby+Logger；X-Paxos，RTO<60s"])

    y = section(b, y, "① 部署模式")
    y = rows_card(b, y, [
        ("单可用区", "3 副本；成本低；AZ 故障恢复较长"),
        ("双 AZ（存储热备）", "主/备各 3 副本（6）；计算在主 AZ"),
        ("双 AZ（+计算热备）", "备 AZ 同规格计算；切换后服务不降级"),
        ("三 AZ（+Logger）", "Primary+Standby+Logger；X-Paxos；RTO<60s"),
    ], color=BLUE, title_size=16, desc_size=14, row_h=44)

    y = footer_box(b, y, [
        "主备切换：热备 5~10s；未热备 20~30s；极端≤3min",
        "存储热备=6 副本；三 AZ 强同步；成本更高",
        "单 AZ 适合小型/测试；核心看业务 RTO/RPO",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 备份体系", "快照 + 离线 + 日志",
                  ["一级：ROW 快照；默认开，3~14 天",
                   "二级：压缩离线；默认关，30~7300 天；日志：Redo 传 OSS"])

    y = section(b, y, "① 三层备份")
    y = card(b, y, [
        "一级：ROW 重定向快照；默认开/3~14 天；恢复快",
        "二级：压缩转存离线；默认关/30~7300 天；同/跨地域",
        "日志：Redo 实时传 OSS；默认开/3~7300 天；支持 PITR",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 其他类型")
    y = card(b, y, [
        "ESSD 数据备份：快照；默认开/3~730 天；建议≤2 周",
        "PITR = 完整快照 + 之后 Redo；回放 20~70s/GB",
        "功能免费；备份存储超免费额度收费；Redo 35~50MB/s 会堆积",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "一级备份本质是分布式存储快照（ROW），不是全量拷贝",
        "二级默认关闭；需要跨地域/长期保留要显式开启",
        "日志备份默认开启同地域，无法关闭",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 故障切换", "自动选举，应用要能重连",
                  ["Active-Active；按 Failover 优先级选举；失败试下一个",
                   "热备 5~10s；未热备 20~30s 闪断；极端≤3min"])

    y = section(b, y, "① 一次 Failover")
    y = step(b, y, "① 故障检测",
             "主节点/可用区不可用；触发 Failover", BLUE)
    y = step(b, y, "② 选举新主",
             "可选举 RO 按优先级；失败试下一个", TEAL)
    y = step(b, y, "③ 提升/降级",
             "RO 提升为新主；原主恢复后为 RO", TEAL)
    y = step(b, y, "④ 路由切换",
             "主地址/代理指向新主；RO 继续回放", AMBER)
    y = step(b, y, "⑤ 应用重连",
             "connectTimeout/socketTimeout；重试", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "热备节点可把切换从 20~30s 缩短到 5~10s",
        "切换后原 RO 成主、原主成 RO；TPS/MPS 在新主",
        "未配超时会话可能长时间挂起；官方建议 1~2s/10~15s(内网)",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · 半同步", "Redo 流同步，500ms 上限",
                  ["传统 MySQL：提交时生成 binlog 再等从库确认",
                   "PolarDB：执行中 Redo 已同步；提交等确认 ≤500ms"])

    y = section(b, y, "① 一次写提交")
    y = step(b, y, "① 事务执行",
             "产生 Redo；实时同步到备 AZ", BLUE)
    y = step(b, y, "② 提交等待",
             "等备 AZ 确认收到对应 Redo", TEAL)
    y = step(b, y, "③ 确认成功",
             "≤500ms → RPO=0；性能约降 10%", TEAL)
    y = step(b, y, "④ 超时",
             "自动提交已超时事务；退化异步", AMBER)
    y = step(b, y, "⑤ 自适应",
             "频繁超时切异步；恢复后再切回", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "默认最长等待 500ms；innodb_polar_wait_slave_reply_max_time",
        "异步跨 AZ 切换有损：RPO<100ms（多数）/最差<60s",
        "无退化半同步 RPO=0；异步/半同步 RTO<30s",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · PITR 与恢复", "快照 + Redo 回放到 T",
                  ["完整数据备份（快照）作为基础；目标时间 T",
                   "回放 T0→T 的 Redo；约 20~70 秒/GB"])

    y = section(b, y, "① 一次 PITR")
    y = step(b, y, "① 选择备份集",
             "完整数据快照 T0", BLUE)
    y = step(b, y, "② 恢复快照",
             "多线程；新集群约 10 分钟内（热备双倍）", TEAL)
    y = step(b, y, "③ 回放 Redo",
             "T0→T；20~70s/GB", TEAL)
    y = step(b, y, "④ 得到 T 时刻数据",
             "一致恢复；库表恢复/集群恢复/克隆", AMBER)
    y = step(b, y, "⑤ 校验/切换",
             "先克隆/新集群验证；业务确认后切换", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "集群/库表恢复在当前集群；克隆用于演练/验证",
        "秒级备份：5.7.1.0.42+/8.0.1.1.49+；5.6/8.0.2 不支持",
        "备份/恢复免费；存储超额度收费",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 应急与演练", "切换、恢复、演练看什么",
                  ["先分清节点故障/可用区故障/误操作",
                   "演练优先克隆新集群；应用配好重连超时"])

    y = section(b, y, "① 应急路径")
    y = step(b, y, "① 节点故障",
             "热备 5~10s；未热备 20~30s；极端≤3min", BLUE)
    y = step(b, y, "② AZ 故障",
             "存储热备/计算热备/三 AZ；看 RTO/RPO", TEAL)
    y = step(b, y, "③ 误操作",
             "PITR：快照+Redo；回放 20~70s/GB", AMBER)
    y = step(b, y, "④ 恢复/切换后",
             "角色、连接、只读节点、备份任务、监控", PURPLE,
             arrow_next=False)
    y += 14

    y = section(b, y, "② 关键数字")
    y = card(b, y, [
        "一级 3~14 天；二级 30~7300 天",
        "日志备份 3~7300 天；Redo 35~50MB/s 风险",
        "半同步 500ms；性能约降 10%",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "容灾演练：节点维度有热备/RO 时 RPO=0",
        "可用区维度演练 RPO<60，有数据丢失风险",
        "连接超时：connectTimeout 1~2s；socketTimeout 10~15s 内网",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-ha-models", fig1), ("fig2-backup-system", fig2),
                     ("fig3-failover", fig3), ("fig4-semisync", fig4),
                     ("fig5-pitr-restore", fig5), ("fig6-ops", fig6)):
        svg_path = Path(f"/tmp/p5-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
