#!/usr/bin/env python3
"""Render docs/assets/banner.png (README header) from the UART example layout.

usage: python docs/assets/make_banner.py   (needs Pillow and the Inter / DejaVu fonts)
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
LAYOUT = ROOT / "docs" / "examples" / "uart" / "uart_layout.jpg"
OUT = Path(__file__).with_name("banner.png")
S = 2                                  # supersampling
W, H = 1600 * S, 800 * S


def font(names, size):
    for n in names:
        for d in ("/usr/share/fonts/opentype/inter", "/usr/share/fonts/truetype/dejavu",
                  "/usr/share/fonts/truetype/google-fonts/ofl/firasans", "C:/Windows/Fonts"):
            p = Path(d) / n
            if p.exists():
                return ImageFont.truetype(str(p), size * S)
    return ImageFont.load_default(size * S)


F_TITLE = font(["InterDisplay-Black.otf", "DejaVuSans-Bold.ttf"], 104)
F_TAG = font(["InterDisplay-Medium.otf", "DejaVuSans.ttf"], 38)
F_PILL = font(["Inter-SemiBold.otf", "DejaVuSans-Bold.ttf"], 22)
F_MONO = font(["DejaVuSansMono.ttf"], 20)
F_SMALL = font(["Inter-Medium.otf", "DejaVuSans.ttf"], 20)

BG0, BG1 = (9, 12, 28), (18, 24, 52)
CYAN, MAGENTA, VIOLET, GOLD = (64, 224, 255), (236, 72, 210), (139, 92, 246), (250, 204, 21)
TEXT, MUTED = (240, 244, 255), (150, 162, 200)

img = Image.new("RGB", (W, H), BG0)
d = ImageDraw.Draw(img)
for y in range(H):                                       # vertical gradient
    t = y / H
    d.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(BG0, BG1)))
for x in range(0, W, 40 * S):                            # faint manufacturing grid
    d.line([(x, 0), (x, H)], fill=(26, 34, 66), width=1)
for y in range(0, H, 40 * S):
    d.line([(0, y), (W, y)], fill=(26, 34, 66), width=1)

# ---- right: the real UART layout as a glowing die with pins
die = 470 * S
cx, cy = 1210 * S, 400 * S
lay = Image.open(LAYOUT).convert("RGB")
w, h = lay.size
lay = lay.crop((int(w * 0.04), int(h * 0.06), int(w * 0.96), int(h * 0.94))).resize((die, die), Image.LANCZOS)

glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
g = ImageDraw.Draw(glow)
for r, col, a in ((60, VIOLET, 90), (30, MAGENTA, 70), (12, CYAN, 90)):
    pad = r * S
    g.rounded_rectangle([cx - die // 2 - pad, cy - die // 2 - pad, cx + die // 2 + pad, cy + die // 2 + pad],
                        radius=40 * S, fill=col + (a,))
glow = glow.filter(ImageFilter.GaussianBlur(45 * S))
img.paste(glow, (0, 0), glow)

d = ImageDraw.Draw(img)
pin_len, pin_w, n = 26 * S, 9 * S, 11
frame = 18 * S
x0, y0, x1, y1 = cx - die // 2 - frame, cy - die // 2 - frame, cx + die // 2 + frame, cy + die // 2 + frame
for i in range(n):                                       # package pins on all sides
    p = x0 + frame + (i + 0.5) * die / n
    q = y0 + frame + (i + 0.5) * die / n
    d.rectangle([p - pin_w, y0 - pin_len, p + pin_w, y0], fill=(196, 202, 220))
    d.rectangle([p - pin_w, y1, p + pin_w, y1 + pin_len], fill=(196, 202, 220))
    d.rectangle([x0 - pin_len, q - pin_w, x0, q + pin_w], fill=(196, 202, 220))
    d.rectangle([x1, q - pin_w, x1 + pin_len, q + pin_w], fill=(196, 202, 220))
d.rounded_rectangle([x0, y0, x1, y1], radius=22 * S, fill=(30, 36, 60), outline=(90, 104, 150), width=3 * S)
mask = Image.new("L", (die, die), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, die, die], radius=10 * S, fill=255)
img.paste(lay, (cx - die // 2, cy - die // 2), mask)
d.text((x1 - 6 * S, y1 + pin_len + 14 * S), "UART · sky130A · 213 × 224 µm · signed off by an AI agent",
       font=F_SMALL, fill=MUTED, anchor="ra")

# ---- left: title, tagline, flow, PDKs
lx = 90 * S
d.text((lx, 118 * S), "MCP SERVER  ·  AGENT SKILLS  ·  OPEN PDKs", font=F_MONO, fill=CYAN)
d.text((lx - 4 * S, 150 * S), "IIC-OSIC-MCP", font=F_TITLE, fill=TEXT)
d.text((lx, 282 * S), "AI agents that design chips", font=F_TAG, fill=TEXT)
d.text((lx, 330 * S), "with open-source EDA, end to end.", font=F_TAG, fill=MUTED)


def pills(y, items, colors):
    x = lx
    for k, (t, c) in enumerate(zip(items, colors)):
        tw = d.textlength(t, font=F_PILL)
        bw, bh = tw + 34 * S, 46 * S
        d.rounded_rectangle([x, y, x + bw, y + bh], radius=bh // 2, fill=tuple(int(v * 0.22) for v in c) ,
                            outline=c, width=2 * S)
        d.text((x + bw / 2, y + bh / 2), t, font=F_PILL, fill=TEXT, anchor="mm")
        x += bw
        if k < len(items) - 1:
            d.text((x + 15 * S, y + bh / 2), "→", font=F_PILL, fill=MUTED, anchor="mm")
            x += 30 * S
    return y + 46 * S


y = pills(420 * S, ["spec", "RTL / schematic", "simulate"], [CYAN, CYAN, CYAN])
y = pills(y + 18 * S, ["place & route", "DRC · LVS · PEX", "GDS"], [MAGENTA, MAGENTA, GOLD])

d.text((lx, 580 * S), "sky130A   gf180mcuD   ihp-sg13g2   ihp-sg13cmos5l   ics55   asap7",
       font=F_MONO, fill=GOLD)
d.text((lx, 616 * S), "xschem · ngspice · Xyce · magic · KLayout · netgen", font=F_MONO, fill=MUTED)
d.text((lx, 646 * S), "Yosys · Verilator · cocotb · LibreLane · OpenROAD", font=F_MONO, fill=MUTED)
d.text((lx, 700 * S), "powered by IIC-OSIC-TOOLS", font=F_SMALL, fill=(110, 122, 160))

img = img.resize((W // S, H // S), Image.LANCZOS)
img.save(OUT, optimize=True)
print(OUT, img.size, OUT.stat().st_size // 1024, "kB")
