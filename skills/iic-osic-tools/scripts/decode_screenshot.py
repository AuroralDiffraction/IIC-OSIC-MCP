#!/usr/bin/env python3
"""
Decode a file that show_data.py displayed on the container's X display, from a
screenshot PNG saved on Claude's side (the MCP screenshot tool result path).

usage: decode_screenshot.py <screenshot.png> <out_file> [expected_md5] [width]
  width must match show_data.py (default 1200). Exit code 1 on md5 mismatch.
"""
import hashlib
import struct
import sys
from PIL import Image

png, out = sys.argv[1], sys.argv[2]
exp = sys.argv[3] if len(sys.argv) > 3 and len(sys.argv[3]) == 32 else None
W = int(sys.argv[4]) if len(sys.argv) > 4 else 1200
im = Image.open(png).convert("RGB")
raw = b"".join(im.crop((0, y, W, y + 1)).tobytes() for y in range(im.size[1]))
i = raw.find(b"CLDATA01")
if i < 0:
    sys.exit("magic not found: the payload must be on screen at the top-left, unscaled, when the screenshot is taken")
n = struct.unpack(">I", raw[i + 8:i + 12])[0]
payload = raw[i + 12:i + 12 + n]
md5 = hashlib.md5(payload).hexdigest()
open(out, "wb").write(payload)
status = "" if not exp else ("  OK" if md5 == exp else "  MISMATCH")
print(f"{n} bytes -> {out}  md5 {md5}{status}")
if exp and md5 != exp:
    sys.exit(1)
