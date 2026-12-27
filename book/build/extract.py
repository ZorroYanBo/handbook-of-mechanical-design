# -*- coding: utf-8 -*-
"""Extract structured metadata for one volume:
   - bookmarks (篇/章 from PDF outline)
   - printed section-level TOC (parsed from the 目录 pages)
   - page labels + cleaned OCR text (for search)
   - table / figure captions
   - in-text cross references with bounding boxes
"""
import json
import os
import re
import sys
import time

import pymupdf

from common import (OUT_DIR, VOLUMES, LABEL_RE, CAP_RE, REF_RE, pdf_path, norm, clean_text,
                    page_label, cluster_lines)

_WS = re.compile(r"[ \t\u00a0\u3000]+")


# ------------------------------------------------------------------ TOC pages
def join_words(words):
    """Join word tokens on one visual line, inserting a space only on real gaps."""
    out = []
    prev_x1 = None
    for w in words:
        if prev_x1 is not None and w[0] - prev_x1 > 2.6:
            out.append(" ")
        out.append(w[4])
        prev_x1 = w[2]
    return "".join(out)


def visual_lines(page, ytol=6.0):
    words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
    res = []
    for yc, ws in cluster_lines(words, ytol=ytol):
        x0 = min(w[0] for w in ws)
        x1 = max(w[2] for w in ws)
        y0 = min(w[1] for w in ws)
        y1 = max(w[3] for w in ws)
        res.append({"y0": y0, "y1": y1, "x0": x0, "x1": x1, "text": join_words(ws)})
    res.sort(key=lambda r: (r["y0"], r["x0"]))
    return res


PAGE_TAIL_RE = re.compile(r"([\s.…．·\-–—]*?)(\d{1,2})\s*-\s*(\d{1,4})\s*$")
DOTS_BEFORE_RE = re.compile(r"[.…·．]{2,}\s*$")


def split_page_tail(nline, label_map):
    """Return (title_part, page_tuple_or_None). Strips the dot-leader + page number tail."""
    m = re.search(r"(\d{1,2})\s*-\s*(\d{1,4})\s*$", nline)
    if m:
        head = nline[:m.start()]
        if head.rstrip() != head or DOTS_BEFORE_RE.search(head):
            cand = (int(m.group(1)), int(m.group(2)))
            return head.rstrip(" .…·\t"), cand
    return nline, None


def _parse_toc_column(lines):
    """Parse one printed-TOC column (top to bottom) into flat entry dicts."""
    out = []
    cur = None

    def new_entry(lv, num, rest):
        rest2, pg = split_page_tail(rest, None)
        e = {"lv": lv, "num": num, "title": rest2.strip(" .…·"), "label": pg, "page": None}
        out.append(e)
        return e

    for raw in lines:
        indent = len(raw) - len(raw.lstrip("\u3000"))
        s = norm(raw).strip()
        if not s or s.upper() in ("CONTENTS", "目录", "目 录"):
            continue
        mp = re.match(r"^第\s*(\d+)\s*篇(?:\s+|$)(.*)$", s)
        mc = re.match(r"^第\s*(\d+)\s*章[\s]*(.*)$", s)
        if mp:
            cur = new_entry(1, int(mp.group(1)), mp.group(2).strip())
            continue
        if mc:
            cur = new_entry(2, int(mc.group(1)), mc.group(2).strip())
            continue
        mn = re.match(r"^(\d{1,2}(?:\.\d{1,2}){0,2})(?:\s+|$)(.*)$", s)
        if mn and indent <= 2 and mn.group(1).count(".") == indent:
            cur = new_entry(3 + indent, mn.group(1), mn.group(2).strip())
            continue
        if cur is None:
            continue
        # continuation of the wrapped title above
        rest, pg = split_page_tail(s, None)
        frag = re.sub(r"^[.…·\s]+", "", rest.strip(" .…·"))
        if re.match(r"^参考文献", frag) and pg is not None:
            cur = {"lv": 2, "num": None, "title": "参考文献", "label": pg, "page": None}
            out.append(cur)
            cur = None
            continue
        if frag:
            t = cur["title"]
            if t and re.search(r"[A-Za-z0-9]$", t) and re.match(r"^[A-Za-z0-9]", frag):
                cur["title"] = t + " " + frag
            else:
                cur["title"] = t + frag
        if pg is not None and cur["label"] is None:
            cur["label"] = pg
    return out


def parse_toc_pages(doc, toc_pages, label_map):
    """Parse printed TOC pages into a correctly ordered flat list of entries.

    The printed TOC flows in two columns and a part may start in the middle of a
    page (full-width part band), so column order is not reading order.  Every
    entry carries its printed page label (e.g. 13-4 = part 13, page 4), which we
    use as the authoritative sort key: (part, page, encounter order).
    """
    raw = []
    seq = 0
    for pno in toc_pages:  # 1-based pdf pages
        page = doc[pno - 1]
        mid = page.rect.width / 2.0
        words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
        cols = [[w for w in words if (w[0] + w[2]) / 2 < mid],
                [w for w in words if (w[0] + w[2]) / 2 >= mid]]
        for col in cols:
            if not col:
                continue
            lines = [join_words(ws) for yc, ws in cluster_lines(col, ytol=6.0)]
            for e in _parse_toc_column(lines):
                e["_seq"] = seq
                seq += 1
                raw.append(e)

    cur_part, cur_pk = None, 0
    for e in raw:
        pg = e["label"]
        if pg is not None:
            e["page"] = label_map.get(pg)
            e["_part"], e["_pk"] = pg[0], pg[1]
            cur_part, cur_pk = pg[0], pg[1]
        else:
            e["_part"], e["_pk"] = cur_part, cur_pk
            e["_inferred_key"] = True
    raw.sort(key=lambda e: (e["_part"] if e["_part"] is not None else 99, e["_pk"], e["_seq"]))
    for e in raw:
        e.pop("_seq", None)
    return raw


def build_tree(entries):
    """Turn flat TOC entries into nested nodes, computing end pages."""
    roots = []
    stack = []
    for e in entries:
        node = {"lv": e["lv"], "num": e.get("num"), "title": e["title"], "page": e["page"],
                "label": (f"{e['label'][0]}-{e['label'][1]}" if e["label"] else None), "children": []}
        while stack and stack[-1]["lv"] >= e["lv"]:
            stack.pop()
        if stack:
            stack[-1]["children"].append(node)
        else:
            roots.append(node)
        stack.append(node)
    return roots


def fill_end_pages(nodes, limit):
    """Depth-first assign 'end' (last pdf page of node) using next sibling / parent end."""
    flat = []

    def walk(ns):
        for n in ns:
            flat.append(n)
            walk(n["children"])
    walk(nodes)
    for i, n in enumerate(flat):
        # find next node with lv <= n.lv
        end = limit
        for j in range(i + 1, len(flat)):
            if flat[j]["lv"] <= n["lv"]:
                if flat[j]["page"]:
                    end = flat[j]["page"] - 1
                break
        n["end"] = end
    # clamp children end <= parent end
    def clamp(ns, parent_end):
        for n in ns:
            if n.get("end", limit) > parent_end or n["end"] is None:
                n["end"] = parent_end
            clamp(n["children"], n["end"])
    clamp(nodes, limit)
    return nodes


# ------------------------------------------------------------------ captions & refs
def page_part(lbl):
    return lbl[0] if lbl else None


def extract_captions_and_refs(doc, labels, page_w_default=541.0):
    """labels: list of (part,page) tuples or None, index = pdf page-1."""
    captions = []
    refs = []
    for pno in range(len(doc)):
        lbl = labels[pno]
        if not lbl:
            continue
        part_no = lbl[0]
        page = doc[pno]
        W, H = page.rect.width, page.rect.height
        lines = visual_lines(page, ytol=6.0)
        cap_line_ids = set()
        for li, L in enumerate(lines):
            s = norm(L["text"]).strip()
            if not s or len(s) > 70:
                continue
            m = CAP_RE.match(s)
            if not m:
                continue
            kind, a, b, c = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
            if a != part_no:
                continue
            rest = s[m.end():].strip()
            if len(rest) > 46:
                continue
            if re.search(r"[。；;]", rest):
                continue
            if re.match(r"^(中|中所|表中|图|所列|列出|给出|所示|～|~|-|—|及|和|、|的|是|为|可|见)", rest):
                continue
            # caption
            cap_line_ids.add(li)
            title = ""
            if rest and rest not in ("mm", "cm", "m", "续表"):
                title = rest
            else:
                prev = lines[li - 1] if li > 0 else None
                nxt = lines[li + 1] if li + 1 < len(lines) else None
                def ok_title(T, this):
                    if T is None:
                        return False
                    ts = norm(T["text"]).strip()
                    if not (2 <= len(ts) <= 42):
                        return False
                    if CAP_RE.match(ts) or ts.startswith("注") or ts in ("续表",):
                        return False
                    if re.search(r"[。；;]$", ts) or re.search(r"[。；;，,]", ts):
                        return False
                    cx = (T["x0"] + T["x1"]) / 2
                    if abs(cx - W / 2) > 60:
                        return False
                    gap = (this["y0"] - T["y1"]) if T["y0"] < this["y0"] else (T["y0"] - this["y1"])
                    return -4 <= gap <= 30
                if ok_title(prev, L):
                    title = norm(prev["text"]).strip()
                elif ok_title(nxt, L):
                    title = norm(nxt["text"]).strip()
            captions.append({"k": kind, "num": f"{a}-{b}-{c}", "title": title, "v": None,
                             "page": pno + 1, "label": f"{lbl[0]}-{lbl[1]}"})
        # references: word-level
        wdict = {}
        for w in page.get_text("words"):
            key = (w[5], w[6])
            wdict.setdefault(key, []).append((w[7], w[0], w[1], w[2], w[3], w[4]))
        for key, ws in wdict.items():
            ws.sort()
            joined = ""
            spans = []
            for (_, x0, y0, x1, y1, txt) in ws:
                nt = norm(txt).replace(" ", "").replace("\u3000", "")
                if not nt:
                    continue
                spans.append((len(joined), len(joined) + len(nt), x0, y0, x1, y1))
                joined += nt
            for m in REF_RE.finditer(joined):
                st, en = m.start(), m.end()
                # skip caption lines
                bx0 = min(s[2] for s in spans if s[1] > st and s[0] < en)
                by0 = min(s[3] for s in spans if s[1] > st and s[0] < en)
                bx1 = max(s[4] for s in spans if s[1] > st and s[0] < en)
                by1 = max(s[5] for s in spans if s[1] > st and s[0] < en)
                is_cap = False
                if st == 0:
                    # is this visual line a caption we already accepted?
                    for li in cap_line_ids:
                        L = lines[li]
                        if not (by1 < L["y0"] - 2 or by0 > L["y1"] + 2 or bx1 < L["x0"] - 2 or bx0 > L["x1"] + 2):
                            is_cap = True
                            break
                if is_cap:
                    continue
                # ignore ranges like 表1-1-1～表1-1-5 (both endpoints valid refs) -> keep
                kind, a, b, c = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
                if a != part_no:
                    # references to another part are possible; keep, resolved later
                    pass
                refs.append({"page": pno + 1, "k": kind, "num": f"{a}-{b}-{c}",
                             "r": [round((bx0 - 1) / W * 100, 2), round((by0 - 1) / H * 100, 2),
                                   round((bx1 + 1) / W * 100, 2), round((by1 + 1) / H * 100, 2)]})
    return captions, refs


# ------------------------------------------------------------------ main per-volume
def build_labels(doc, toc):
    """Observed page labels + inferred ones for runs missed by OCR (e.g. chapter opening pages)."""
    n = len(doc)
    obs = [page_label(doc[i].get_text()) for i in range(n)]
    parts = sorted([(int(re.match(r"^第\s*(\d+)\s*篇", t).group(1)), pg)
                    for lvl, t, pg in toc if lvl == 1 and re.match(r"^第\s*\d+\s*篇", t)])
    known = []
    for pno in range(1, n + 1):
        cur = parts[0][0]
        for num, sp in parts:
            if sp <= pno:
                cur = num
        known.append(cur)
    inf = obs[:]
    i = 0
    while i < n:
        if obs[i] is not None:
            i += 1
            continue
        a = i
        while i < n and obs[i] is None:
            i += 1
        b = i - 1
        left = obs[a - 1] if a > 0 else None
        right = obs[b + 1] if b + 1 < n else None
        for k in range(a, b + 1):
            kp = known[k]
            cand = None
            if right and right[0] == kp:
                pg = right[1] - ((b + 1) - k)
                if pg >= 1:
                    cand = (kp, pg)
            if cand is None and left and left[0] == kp:
                pg = left[1] + (k - (a - 1))
                if pg >= 1 and (right is None or right[0] != kp or right[1] - ((b + 1) - k) == pg):
                    cand = (kp, pg)
            inf[k] = cand
    return obs, inf


def extract_volume(vol_id):
    t0 = time.time()
    v = next(x for x in VOLUMES if x["id"] == vol_id)
    doc = pymupdf.open(pdf_path(vol_id))
    n = len(doc)
    toc = doc.get_toc()

    # labels (observed + inferred for OCR-missed runs such as chapter opening pages)
    raw_texts = [doc[i].get_text() for i in range(n)]
    labels, full_labels = build_labels(doc, toc)
    obs_labels = labels
    label_map = {}
    # first the observed ones
    for i, lbl in enumerate(labels):
        if lbl and lbl not in label_map:
            label_map[lbl] = i + 1
    for i, lbl in enumerate(full_labels):
        if lbl and lbl not in label_map:
            label_map[lbl] = i + 1
    labels = full_labels

    # printed TOC pages
    toc_start = None
    for lvl, title, pg in toc:
        if "目录" in title:
            toc_start = pg
            break
    first_part = next(pg for lvl, title, pg in toc if lvl == 1 and re.match(r"^第\s*\d+\s*篇", title))
    toc_pages = list(range(toc_start, first_part))
    entries = parse_toc_pages(doc, toc_pages, label_map)

    # bookmark chapters
    bookmarks = [{"lv": l, "title": t.strip(), "page": p} for l, t, p in toc]

    # captions and refs (skip front matter)
    cappart_labels = [(labels[i] if i + 1 >= first_part else None) for i in range(n)]
    captions, refs = extract_captions_and_refs(doc, cappart_labels)

    # page texts for search
    pages = []
    for i in range(n):
        pages.append({"i": i + 1,
                      "label": (f"{labels[i][0]}-{labels[i][1]}" if labels[i] else None),
                      "text": clean_text(raw_texts[i]) if i + 1 >= first_part else ""})

    out = {"id": vol_id, "key": v["key"], "title": v["title"], "n": n,
           "toc_pages": toc_pages, "bookmarks": bookmarks, "entries": entries,
           "labels": [("-%d-%d" % l if l else None) for l in labels],
           "dims": [[round(doc[i].rect.width), round(doc[i].rect.height)] for i in range(n)],
           "pages": pages, "captions": captions, "refs": refs}
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, f"vol{vol_id}.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    n_inferred = sum(1 for a, b in zip(obs_labels, labels) if a is None and b is not None)
    print(f"[v{vol_id}] pages={n} inferred_labels={n_inferred} "
          f"toc_entries={len(entries)} captions={len(captions)} refs={len(refs)} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        extract_volume(int(sys.argv[1]))
    else:
        from multiprocessing import Pool
        with Pool(5) as pool:
            pool.map(extract_volume, [1, 2, 3, 4, 5])