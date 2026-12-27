# -*- coding: utf-8 -*-
"""Render every PDF page to a 1-bit PNG (150 dpi) under book/pages/v{id}/NNNN.png."""
import os
import sys
import time
from io import BytesIO

import pymupdf
from PIL import Image

from common import PAGES_DIR, pdf_path

DPI = 150
THRESHOLD = 165
CHUNK = 260


def render_chunk(args):
    vid, start, end = args  # 1-based inclusive page numbers
    out_dir = os.path.join(PAGES_DIR, f"v{vid}")
    os.makedirs(out_dir, exist_ok=True)
    doc = pymupdf.open(pdf_path(vid))
    t0 = time.time()
    done = skipped = 0
    for pno in range(start, end + 1):
        out = os.path.join(out_dir, f"{pno:04d}.png")
        if os.path.exists(out) and os.path.getsize(out) > 500:
            skipped += 1
            continue
        page = doc[pno - 1]
        tmp = out + ".tmp"
        if pno == 1:
            # 卷首封面保留彩色（原书为绿色封面），其余页为 1-bit 黑白
            pix = page.get_pixmap(dpi=110)
            with open(tmp, "wb") as f:
                f.write(pix.tobytes("png"))
        else:
            pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False)
            img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            bw = img.point(lambda x: 255 if x > THRESHOLD else 0, mode="1")
            bw.save(tmp, "PNG", optimize=True)
        os.replace(tmp, out)
        done += 1
    doc.close()
    return (vid, start, end, done, skipped, round(time.time() - t0, 1))


def main():
    tasks = []
    for vid, n in [(1, 2017), (2, 1693), (3, 1640), (4, 1316), (5, 1846)]:
        for s in range(1, n + 1, CHUNK):
            tasks.append((vid, s, min(n, s + CHUNK - 1)))
    from multiprocessing import Pool
    t0 = time.time()
    total = 0
    with Pool(12) as pool:
        for r in pool.imap_unordered(render_chunk, tasks):
            total += r[3]
            print(f"chunk v{r[0]} {r[1]}-{r[2]}: rendered={r[3]} skipped={r[4]} in {r[5]}s", flush=True)
    print(f"ALL DONE rendered={total} total_time={time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()