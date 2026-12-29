"""生成 PolarDB 子系列索引封面。"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-database-series/polardb/00-索引-figs")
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
d.text((132, 156), "POLARDB SOURCE DEEP DIVE   ·   8/8 完结", font=F(22), fill=ACCENT)
d.text((132, 210), "PolarDB", font=M(54), fill=TEXT)
d.text((132, 296), "8 篇索引", font=F(44), fill=ACCENT)
d.text((132, 410), "共享存储 · 物理复制 · 只读一致性", font=F(21), fill=SUB)
d.text((132, 460), "8 篇 · 约 4.64 万字 · 官方文档 2026-12-28", font=F(18), fill=MUTED)
d.text((132, 646), "PolarDB for MySQL 8.0   ·   index   ·   8/8 complete", font=M(20), fill=MUTED)

rows = [
    ("① 架构与存储", "P1–P2", "计算存储分离 · PolarFS/PolarStore/ParallelRaft", BLUE),
    ("② 只读与事务", "P3–P4", "LSN/一致性 · 锁/PolarTrans/热点行", TEAL),
    ("③ 高可用与弹性", "P5–P6", "多 AZ/备份/PITR · ePQ/PCU/Limitless", AMBER),
    ("④ 迁移与运维", "P7–P8", "MySQL 迁移/DTS · 慢 SQL/诊断/资源", PURPLE),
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
out = OUT / f"polardbindex-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"polardbindex-cover-{ts}-1080.png")
print(out)
print(OUT / f"polardbindex-cover-{ts}-1080.png")
