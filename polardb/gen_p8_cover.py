"""生成 P8（运维监控与性能调优）公众号封面。"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-database-series/polardb/08-运维监控与性能调优-figs")
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1880, 800
BG, TEXT, SUB, MUTED = (15, 17, 21), (240, 243, 246), (152, 160, 170), (120, 128, 138)
ACCENT, BLUE, AMBER, PURPLE, TEAL = (72, 170, 200), (120, 190, 235), (200, 140, 50), (150, 120, 200), (72, 200, 170)
CARD, CARD_BD, GRID = (26, 31, 40), (46, 53, 65), (22, 25, 31)
F_CAND = ["/System/Library/Fonts/STHeiti Medium.ttc",
          "/System/Library/Fonts/Hiragino Sans GB.ttc",
          "/System/Library/Fonts/PingFang.ttc"]
M_CAND = ["/System/Library/Fonts/Menlo.ttc", "/System/Library/Fonts/SFMono-Regular.otf"]


def F(s):
    for p in F_CAND:
        try:
            return ImageFont.truetype(p, s)
        except Exception:
            continue
    return ImageFont.load_default()


def M(s):
    for p in M_CAND:
        try:
            return ImageFont.truetype(p, s)
        except Exception:
            continue
    return ImageFont.load_default()


def has_cjk(t):
    return any(ord(c) > 0x2000 for c in t)


img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)
for x in range(0, W, 48):
    d.line([(x, 0), (x, H)], fill=GRID)
for y in range(0, H, 48):
    d.line([(0, y), (W, y)], fill=GRID)
d.rectangle([74, 150, 79, 660], fill=ACCENT)
d.text((132, 156), "POLARDB SOURCE DEEP DIVE   ·   8/8", font=M(22), fill=ACCENT)
d.text((132, 210), "运维监控", font=F(52), fill=TEXT)
d.text((132, 296), "与性能调优", font=F(44), fill=ACCENT)
d.text((132, 410), "监控 · 慢 SQL · 计划 · 资源隔离 · 成本", font=F(20), fill=SUB)
d.text((132, 460), "先看见 → 再定位 → 后治理", font=F(20), fill=MUTED)
d.text((132, 646), "PolarDB for MySQL 8.0   ·   官方文档 2026-12-28", font=F(18), fill=MUTED)

rows = [
    ("① 监控", "Metrics", "集群/代理/节点；QPS/TPS/CPU/Redo", BLUE),
    ("② 慢 SQL", "DAS", ">1s；性能洞察；会话/锁/空间", TEAL),
    ("③ 治理", "Plan", "Outline/Plan Cache；CCL/Resource Control", AMBER),
    ("④ 成本", "Cost", "Serverless/ePQ/IMCI；存储/备份/日志", PURPLE),
]
y = 108
for name, tag, desc, color in rows:
    d.rounded_rectangle([860, y, 1740, y + 128], radius=14, fill=CARD, outline=CARD_BD, width=2)
    d.rectangle([862, y + 18, 867, y + 110], fill=color)
    d.text((900, y + 16), name, font=(F(28) if has_cjk(name) else M(30)), fill=color)
    d.text((900, y + 60), tag, font=(F(20) if has_cjk(tag) else M(20)), fill=SUB)
    d.text((1120, y + 60), desc, font=F(19), fill=TEXT)
    y += 148

ts = int(time.time())
out = OUT / f"p8-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"p8-cover-{ts}-1080.png")
print(out)
print(OUT / f"p8-cover-{ts}-1080.png")
