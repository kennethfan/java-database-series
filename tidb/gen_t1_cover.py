"""生成 T1（TiDB 整体架构）公众号封面。
构图：左侧标题，右侧「三层分工 + 映射」四张卡。
"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-database-series/tidb/01-整体架构-figs")
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1880, 800
BG, TEXT, SUB, MUTED = (15, 17, 21), (240, 243, 246), (152, 160, 170), (120, 128, 138)
ACCENT, RED, AMBER, BLUE, PURPLE = (72, 170, 200), (200, 70, 70), (200, 140, 50), (120, 190, 235), (150, 120, 200)
TEAL = (72, 200, 170)
CARD, CARD_BD, GRID = (26, 31, 40), (46, 53, 65), (22, 25, 31)

F_CAND = ["/System/Library/Fonts/STHeiti Medium.ttc",
          "/System/Library/Fonts/Hiragino Sans GB.ttc",
          "/System/Library/Fonts/PingFang.ttc"]
M_CAND = ["/System/Library/Fonts/Menlo.ttc",
          "/System/Library/Fonts/SFMono-Regular.otf"]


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
d.text((132, 156), "TIDB SOURCE DEEP DIVE   ·   1/10", font=M(22), fill=ACCENT)

d.text((132, 210), "TiDB 三层架构", font=F(52), fill=TEXT)
d.text((132, 296), "一张表存在哪？", font=F(42), fill=ACCENT)

d.text((132, 410), "SQL 在 TiDB · 事务在 TiKV · 时钟在 PD", font=F(24), fill=SUB)
d.text((132, 460), "t{tableID}_r{handle} · Region · Raft · TSO", font=M(19), fill=MUTED)
d.text((132, 646), "v8.5.8   ·   tablecodec · raftstore · pkg/tso", font=M(20), fill=MUTED)

# 右侧四张卡
rows = [
    ("① TiDB", "SQL 层", "无状态：解析 / 优化 / 执行 / 事务协调", BLUE),
    ("② TiKV", "存储层", "Region + Raft 多副本 + RocksDB + MVCC", TEAL),
    ("③ PD", "调度层", "元数据 + TSO（物理 46 + 逻辑 18）+ 均衡", AMBER),
    ("④ 映射", "表 → KV", "t + tableID + _r/_i + handle，Region 切区间", PURPLE),
]
y = 108
for name, tag, desc, color in rows:
    d.rounded_rectangle([860, y, 1740, y + 128], radius=14, fill=CARD, outline=CARD_BD, width=2)
    d.rectangle([862, y + 18, 867, y + 110], fill=color)
    d.text((900, y + 16), name, font=(F(28) if has_cjk(name) else M(30)), fill=color)
    d.text((900, y + 60), tag, font=(F(20) if has_cjk(tag) else M(20)), fill=SUB)
    d.text((1180, y + 60), desc, font=F(19), fill=TEXT)
    y += 148

ts = int(time.time())
out = OUT / f"t1-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"t1-cover-{ts}-1080.png")
print(out)
print(OUT / f"t1-cover-{ts}-1080.png")
