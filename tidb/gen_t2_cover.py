"""生成 T2（TiKV 存储与 Multi-Raft）公众号封面。"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-database-series/tidb/02-TiKV存储与Multi-Raft-figs")
OUT.mkdir(parents=True, exist_ok=True)
W, H = 1880, 800
BG, TEXT, SUB, MUTED = (15, 17, 21), (240, 243, 246), (152, 160, 170), (120, 128, 138)
ACCENT, BLUE, AMBER, PURPLE = (72, 170, 200), (120, 190, 235), (200, 140, 50), (150, 120, 200)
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
d.text((132, 156), "TIDB SOURCE DEEP DIVE   ·   2/10", font=M(22), fill=ACCENT)
d.text((132, 210), "TiKV 的写入", font=F(52), fill=TEXT)
d.text((132, 296), "何时才算成功？", font=F(42), fill=ACCENT)
d.text((132, 410), "Multi-Raft · RocksDB · MVCC", font=F(24), fill=SUB)
d.text((132, 460), "committed ≠ applied  ·  3 副本多数派 = 2", font=F(20), fill=MUTED)
d.text((132, 646), "v8.5.8   ·   raftstore · pkg/txn · engine_rocks", font=M(20), fill=MUTED)

rows = [
    ("① 写入", "gRPC → Scheduler", "latch 按 key 互斥 → MVCC 修改三 CF", BLUE),
    ("② 复制", "Raftstore", "propose → 多数派日志 → commit → apply", TEAL),
    ("③ 落盘", "RocksDB（LSM）", "WAL → memtable → SST；short value ≤255B", AMBER),
    ("④ Region", "分裂与快照", "256MB 切分；落后副本用快照追", PURPLE),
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
out = OUT / f"t2-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"t2-cover-{ts}-1080.png")
print(out)
print(OUT / f"t2-cover-{ts}-1080.png")
