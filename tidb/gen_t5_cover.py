"""生成 T5（PD 调度、TSO 与高可用）公众号封面。"""
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path("/Users/kenneth/agent/article/java-database-series/tidb/05-PD调度与高可用-figs")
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
d.text((132, 156), "TIDB SOURCE DEEP DIVE   ·   5/10", font=M(22), fill=ACCENT)
d.text((132, 210), "集群的大脑", font=F(52), fill=TEXT)
d.text((132, 296), "PD 到底管什么？", font=F(42), fill=ACCENT)
d.text((132, 410), "元数据 · TSO · 调度 · 高可用", font=F(24), fill=SUB)
d.text((132, 460), "PD 挂了，数据不丢；什么会受影响？", font=F(20), fill=MUTED)
d.text((132, 646), "v8.5.8   ·   pd server/tso · schedule/operator · etcd", font=M(19), fill=MUTED)

rows = [
    ("① 元数据", "Metadata", "Store / Region / Leader；RegionTree 在内存", BLUE),
    ("② 时钟", "TSO", "46 位物理 + 18 位逻辑；窗口保存 etcd 5s", TEAL),
    ("③ 调度", "Scheduler", "体检 → Operator → 心跳下发 → 确认", AMBER),
    ("④ 高可用", "3 PD", "etcd 多数派 2/3；leader 挂了自动切主", PURPLE),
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
out = OUT / f"t5-cover-{ts}.png"
img.save(out)
img.resize((1080, round(1080 * H / W)), Image.LANCZOS).save(OUT / f"t5-cover-{ts}-1080.png")
print(out)
print(OUT / f"t5-cover-{ts}-1080.png")
