#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 P7 内容配图（手机版，560px 逻辑宽）：迁移路线、兼容、账号、DTS 与割接。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mobile_fig import (AMBER, BLUE, CARD, GREY, INK, LINE, PAPER, PURPLE, RED, SUB,  # noqa: E402
                        TEAL, arrow, card, footer_box, header, rect, render, rows_card, section,
                        step, svg, txt, M)

BASE = Path(__file__).resolve().parent
FIG_DIR = BASE / "07-MySQL迁移与兼容性-figs"


def fig1():
    b, y = header("图 1 · 迁移路线", "先选对路线，再谈兼容",
                  ["RDS：一键克隆（静态）/一键升级（增量）/ DTS",
                   "自建/跨云：DTS；PolarDB：大版本升级/系列升级"])

    y = section(b, y, "① 四条路")
    y = rows_card(b, y, [
        ("RDS → PolarDB", "一键克隆静态；一键升级增量；DTS 灵活"),
        ("自建 MySQL → PolarDB", "DTS 5.1–8.0；专线/VPN/SAG；可增量"),
        ("PolarDB → PolarDB", "DTS；大版本升级：路径受限、保留地址"),
        ("其它 → PolarDB", "Amazon Aurora MySQL 等：DTS/迁移"),
    ], color=BLUE, title_size=16, desc_size=14, row_h=44)

    y = footer_box(b, y, [
        "克隆不带增量；升级支持增量；DTS 要权限/Binlog",
        "跨版本只能目标更高；IDC 接入要网络放通",
        "线上优先在线迁移；静态克隆只适合可停/测试",
    ])
    return svg(y + 20, b)


def fig2():
    b, y = header("图 2 · 兼容检查", "100% 兼容，不等于零差异",
                  ["协议/SQL/关键字/数据兼容 ≠ 驱动/参数/字符集/计划",
                   "5.7→8.0：客户端驱动要 8.0+；旧驱动有已知问题"])

    y = section(b, y, "① 客户端")
    y = card(b, y, [
        "Java 8.0+；Go 1.4.0+；Python 8.0.5+；PHP mysqlnd 7.4+",
        "旧 Connector/J 5.1.42、旧 Python 驱动有已知问题",
        "升级驱动后再压测",
    ], color=BLUE, size=15, line_h=26)
    y += 14

    y = section(b, y, "② 参数/结构")
    y = card(b, y, [
        "charset/collation/sql_mode/time_zone；loose_ 前缀",
        "implicit_primary_key 默认 ON：无主键表加隐式主键",
        "binlog_row_image=FULL；loose_polar_log_bin=ON（升级增量）",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "无主键/唯一约束表是 DTS 风险点；先盘点",
        "触发器/gh-ost/pt-osc/RENAME TABLE 有限制",
        "升级后 SQL 计划可能变化，要做性能回归",
    ])
    return svg(y + 20, b)


def fig3():
    b, y = header("图 3 · 账号与权限", "三种账号，各管什么",
                  ["高权限：每集群一个、仅控制台、可建库/账号/授权",
                   "普通：仅授权库；全局只读：默认全数据只读"])

    y = section(b, y, "① 账号模型")
    y = rows_card(b, y, [
        ("高权限账号", "每集群 1 个；控制台；建库/建账号/授权/断连"),
        ("普通账号", "多个；控制台/SQL；仅被授权库；不能建库/账号"),
        ("全局只读账号", "多个；默认全数据只读；不能管理库/账号"),
    ], color=BLUE, title_size=16, desc_size=14, row_h=44)
    y += 14

    y = section(b, y, "② 迁移时")
    y = card(b, y, [
        "源 DTS：REPLICATION CLIENT/SLAVE、SHOW VIEW、SELECT",
        "目标 DTS 账号：同步对象 ALL；生产用最小权限",
        "RDS 一键克隆/升级带源账号/库/白名单/参数；DTS 自建要手工建",
    ], color=TEAL, size=15, line_h=26)

    y = footer_box(b, y, [
        "高权限密码不进应用；系统表也只能高权限查",
        "账号/白名单/SSL/连接地址与迁移一起验收",
        "SHOW GRANTS 核对权限；普通/只读账号做验证",
    ])
    return svg(y + 20, b)


def fig4():
    b, y = header("图 4 · DTS 迁移", "全量 + 增量，低峰执行",
                  ["结构+全量免费、增量收费；源/目标账号权限",
                   "Binlog 开、保留≥7 天；表有主键/唯一；目标容量够"])

    y = section(b, y, "① 一次 DTS 迁移")
    y = step(b, y, "① 评估/准备",
             "版本/主键/Binlog/驱动/账号；低峰 CPU<30%", BLUE)
    y = step(b, y, "② 配置任务",
             "源/目标/同步对象；结构+全量+增量", BLUE)
    y = step(b, y, "③ 结构+全量",
             "禁 DDL/gh-ost/pt-osc；目标表碎片", TEAL)
    y = step(b, y, "④ 增量追平",
             "监控延迟/位点；触发器不兼容；rename 用整库", TEAL)
    y = step(b, y, "⑤ 数据校验",
             "行数/CHECKSUM/业务对账；关键 SQL 计划", AMBER)
    y = step(b, y, "⑥ 切前清理",
             "结束/释放 DTS 或回收写权限（7 天自动重试）", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "DTS 会定时在源库 CREATE DATABASE test 推进位点",
        "全量并发 INSERT：目标表空间比源大；需评估容量",
        "FLOAT/DOUBLE 按 ROUND 读取；验证精度",
    ])
    return svg(y + 20, b)


def fig5():
    b, y = header("图 5 · 割接与回滚", "先停任务，再切流量",
                  ["冻结写入/DDL → 追平增量 → 结束 DTS/回收写权限",
                   "切应用/白名单/SSL → 验证 → 保留源库与回滚预案"])

    y = section(b, y, "① 割接步骤")
    y = step(b, y, "① 预检查",
             "版本/驱动/参数/字符集/账号/主键/Binlog", BLUE)
    y = step(b, y, "② 追平",
             "DTS 延迟≈0；校验行数/CHECKSUM/对账", TEAL)
    y = step(b, y, "③ 冻结",
             "短时禁写/禁 DDL；按业务窗口", TEAL)
    y = step(b, y, "④ 清理任务",
             "结束/释放 DTS 或 revoke 目标写权限", AMBER)
    y = step(b, y, "⑤ 切流",
             "应用连接/白名单/SSL/只读与代理配置", AMBER)
    y = step(b, y, "⑥ 回滚预案",
             "源库保留/反向同步/备份；升级失败 10 分钟回滚", PURPLE,
             arrow_next=False)

    y = footer_box(b, y, [
        "切前别删源；切后验证写入/查询/报表/CDC",
        "DTS 失败任务 7 天内会自动重试，必须清理",
        "大版本升级保留地址、<10 分钟、失败 10 分钟回滚",
    ])
    return svg(y + 20, b)


def fig6():
    b, y = header("图 6 · 迁移排障", "驱动、主键、DDL、清理",
                  ["跑不动：驱动/权限/Binlog/主键/容量",
                   "跑不稳：DDL/gh-ost/触发器/rename/精度"])

    y = section(b, y, "① 排障顺序")
    y = step(b, y, "① 连不上/报错",
             "驱动版本；账号权限/白名单/SSL；sql_mode", BLUE)
    y = step(b, y, "② 任务失败",
             "Binlog 保留/row_image；主键/唯一；容量；DTS 重试", TEAL)
    y = step(b, y, "③ 数据不一致",
             "触发器；rename；并发 INSERT 碎片；精度；校验", AMBER)
    y = step(b, y, "④ 切后变慢",
             "SQL 计划变化；统计信息；索引；ANALYZE", PURPLE,
             arrow_next=False)
    y += 14

    y = section(b, y, "② 关键数字")
    y = card(b, y, [
        "Binlog 保留 ≥7 天；全量后可改 24h+",
        "大版本升级：<10 分钟；失败 10 分钟回滚",
        "5.7→8.0：Java 8.0+/Go 1.4.0+/Python 8.0.5+",
    ], color=GREY, size=15, line_h=26)

    y = footer_box(b, y, [
        "切前结束/释放 DTS 或回收写权限",
        "RDS 克隆静态全量；升级/DTS 才带增量",
        "隐式主键默认 ON；无主键表先处理",
    ])
    return svg(y + 20, b)


if __name__ == "__main__":
    for name, fn in (("fig1-migration-paths", fig1), ("fig2-compat-matrix", fig2),
                     ("fig3-account-params", fig3), ("fig4-dts-flow", fig4),
                     ("fig5-cutover", fig5), ("fig6-ops", fig6)):
        svg_path = Path(f"/tmp/p7-{name}.svg")
        svg_path.write_text(fn(), encoding="utf-8")
        render(svg_path, FIG_DIR / f"{name}.png", FIG_DIR / "web" / f"{name}.jpg")
