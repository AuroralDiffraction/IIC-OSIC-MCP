#!/usr/bin/env python3
"""Render PDF pages to PNG for proofreading. Usage: render_pages.py main.pdf [dpi] [outdir]"""
import sys, os
import pymupdf

pdf = sys.argv[1]
dpi = int(sys.argv[2]) if len(sys.argv) > 2 else 70
out = sys.argv[3] if len(sys.argv) > 3 else "pages"
os.makedirs(out, exist_ok=True)
doc = pymupdf.open(pdf)
for i, page in enumerate(doc):
    page.get_pixmap(dpi=dpi).save(os.path.join(out, f"p{i+1}.png"))
print(f"{len(doc)} pages -> {out}/ at {dpi} dpi")
