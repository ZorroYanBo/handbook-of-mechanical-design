# -*- coding: utf-8 -*-
"""Merge per-volume extraction output into the data files consumed by the HTML reader."""
import json
import os
import re
import sys
from collections import defaultdict

from common import OUT_DIR, DATA_DIR, VOLUMES, norm

BOOK_TITLE = "机械设计手册（第六版）"


def ntitle(s):
    """Normalise a bookmark / TOC title."""
    s = norm(s).replace("\u3000", " ").strip()
    s = re.sub(r"\s+", " ", s)
    s = s.replace("--", "——")
    return s


def title_from_bookmark(t):
    t = ntitle(t)
    t = re.sub(r"^第\s*\d+\s*篇\s*", "", t)
    t = re.sub(r"^第\s*\d+\s*章\s*", "", t)
    return t


def sanitize_caption_title(c):
    t = c["title"].strip()
    if not t:
        return ""
    if re.match(r"^[表图]\s*\d+-\d+-\d+", t):
        return ""
    if re.match(r"^[,，。、；;:：]", t):
        return ""
    if t in ("续表", "mm", "cm"):
        return ""
    # titles with no CJK characters that are very short are OCR fragments / units
    if len(t) <= 6 and not re.search(r"[\u4e00-\u9fff]", t):
        return ""
    t = re.sub(r"\s*(图|表)\s*\d+-\d+-\d+\s*$", "", t).strip()
    return t


def load_vol(vid):
    with open(os.path.join(OUT_DIR, f"vol{vid}.json"), encoding="utf-8") as f:
        return json.load(f)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    vols = {}
    for v in VOLUMES:
        vols[v["id"]] = load_vol(v["id"])

    # ---------------------------------------------------------------- global caption index
    caps = []
    for vid in range(1, 6):
        for c in vols[vid]["captions"]:
            t = sanitize_caption_title(c)
            caps.append({"k": c["k"], "n": c["num"], "t": t, "v": vid, "p": c["page"], "l": c["label"]})

    by_key = defaultdict(list)
    for c in caps:
        by_key[c["k"] + c["n"]].append(c)

    # caption count stats (unique keys), used for the landing page
    cap_stat = {"表": 0, "图": 0}
    for key, lst in by_key.items():
        if len(lst) == 1:
            cap_stat[lst[0]["k"]] += 1

    # ---------------------------------------------------------------- resolve refs
    refs_out = {}
    resolved = unresolved = ambiguous = 0
    for vid in range(1, 6):
        per_page = defaultdict(list)
        for r in vols[vid]["refs"]:
            key = r["k"] + r["num"]
            lst = by_key.get(key)
            if not lst:
                unresolved += 1
                continue
            if len(lst) > 1:
                ambiguous += 1
                continue
            tgt = lst[0]
            if tgt["v"] == vid and tgt["p"] == r["page"]:
                # same-page reference: still a useful jump target (to the caption)
                pass
            x0, y0, x1, y1 = r["r"]
            per_page[str(r["page"])].append([x0, y0, x1, y1, tgt["v"], tgt["p"], key])
            resolved += 1
        refs_out[str(vid)] = dict(per_page)

    # ---------------------------------------------------------------- volumes & TOC tree
    manifest_vols = []
    total_chapters = 0
    for v in VOLUMES:
        vid = v["id"]
        d = vols[vid]
        n = d["n"]
        bms = d["bookmarks"]
        # parts from bookmarks
        part_bm = [(int(re.match(r"^第\s*(\d+)\s*篇", b["title"]).group(1)), b["page"], ntitle(b["title"]))
                   for b in bms if b["lv"] == 1 and re.match(r"^第\s*\d+\s*篇", b["title"])]
        part_bm.sort(key=lambda x: x[1])
        first_part_page = part_bm[0][1]

        # front matter groups (bookmarks before first part)
        front = []
        front_items = [b for b in bms if b["lv"] == 1 and b["page"] < first_part_page]
        for i, b in enumerate(front_items):
            end = (front_items[i + 1]["page"] - 1) if i + 1 < len(front_items) else first_part_page - 1
            front.append({"title": ("目录" if ntitle(b["title"]) == "目录页" else ntitle(b["title"])),
                          "page": b["page"], "end": end})

        # printed TOC entries for this volume
        entries = d["entries"]
        # demote '附录' chapter entries to sections
        for e in entries:
            if e["lv"] == 2 and e["title"].strip() in ("附录", "附录A", "附录B"):
                e["lv"] = 3
        # chapter entries aligned with bookmark chapters
        toc_chaps = [e for e in entries if e["lv"] == 2 and e["num"] is not None and not e["title"].startswith("参考文献")]
        bm_chaps = [b for b in bms if b["lv"] == 2 and re.match(r"^第\s*\d+\s*章", b["title"])]
        # align by part: toc entry label part == part number
        bm_by_part = defaultdict(list)
        cur_part = None
        for b in bms:
            mt = re.match(r"^第\s*(\d+)\s*篇", b["title"]) if b["lv"] == 1 else None
            if mt:
                cur_part = int(mt.group(1))
            if b["lv"] == 2 and cur_part is not None and re.match(r"^第\s*\d+\s*章", b["title"]):
                bm_by_part[cur_part].append(b)

        # build parts
        parts_out = []
        mismatch_notes = []
        for pi, (pnum, ppage, ptitle) in enumerate(part_bm):
            pend = (part_bm[pi + 1][1] - 1) if pi + 1 < len(part_bm) else n
            p_entries = [e for e in entries if e["_part"] == pnum]
            # prefer bookmark title for the part
            bm_part = next((b for b in bms if b["lv"] == 1 and b["page"] == ppage), None)
            if bm_part:
                ptitle = title_from_bookmark(bm_part["title"])
            # chapters: walk entries by level (lv2 = chapter)
            chaps = []
            stack = []
            p_chaps_toc = [e for e in p_entries if e["lv"] == 2 and e["num"] is not None and not e["title"].startswith("参考文献")]
            bm_ch = bm_by_part.get(pnum, [])
            bm_titles = {int(re.match(r"^第\s*(\d+)\s*章", b["title"]).group(1)): b for b in bm_ch}
            for e in p_entries:
                node = {"lv": e["lv"], "num": e["num"], "title": ntitle(e["title"]), "page": e["page"], "label":
                        (f"{e['label'][0]}-{e['label'][1]}" if e["label"] else None), "children": []}
                if e["lv"] == 2:
                    chaps.append(node)
                    stack = [node]
                    continue
                while stack and stack[-1]["lv"] >= e["lv"]:
                    stack.pop()
                if stack:
                    stack[-1]["children"].append(node)
                stack.append(node)
            # bookmark titles are only used as a fallback: the printed TOC (parsed from the book
            # itself) proved to be the more accurate source for chapter titles.
            for ch in chaps:
                if ch["num"] is not None and ch["num"] in bm_titles:
                    if not ch["title"]:
                        ch["title"] = title_from_bookmark(bm_titles[ch["num"]]["title"])
                    if ch["page"] is None:
                        ch["page"] = bm_titles[ch["num"]]["page"]
            # renumber chapters sequentially 1..N (参考文献 / 附录 等编号为空)
            idx = 0
            for ch in chaps:
                if ch["num"] is not None:
                    idx += 1
                    ch["num"] = idx
            # fill missing pages: inherit from previous sibling
            def fill_pages(nodes, parent_page):
                last = parent_page
                for nd in nodes:
                    if nd.get("page") is None:
                        nd["page"] = last
                    last = nd["page"]
                    fill_pages(nd.get("children", []), nd["page"])
            fill_pages(chaps, ppage)
            # compute ends
            def fill_ends(nodes, parent_end):
                for i, nd in enumerate(nodes):
                    if i + 1 < len(nodes):
                        nd["end"] = nodes[i + 1]["page"] - 1
                    else:
                        nd["end"] = parent_end
                    fill_ends(nd.get("children", []), nd["end"])
            fill_ends(chaps, pend)
            total_chapters += sum(1 for c in chaps if c["num"] is not None)
            parts_out.append({"num": pnum, "title": ptitle, "page": ppage, "end": pend,
                              "label": next((p["label"] for p in d["pages"] if p["i"] == ppage and p["label"]), None),
                              "chapters": chaps})

        # dims (default + explicit exceptions for e.g. V2's taller pages 835-1380)
        raw_dims = d.get("dims") or [[541, 754]] * n
        counts = {}
        for dm in raw_dims:
            k = (int(dm[0]), int(dm[1]))
            counts[k] = counts.get(k, 0) + 1
        default_dim = max(counts.items(), key=lambda kv: kv[1])[0]
        over = []
        s = None
        sd = None
        for i in range(n):
            k = (int(raw_dims[i][0]), int(raw_dims[i][1]))
            if k != default_dim and s is None:
                s = i
                sd = k
            if s is not None and (k == default_dim or i == n - 1):
                e = i if k != default_dim else i - 1
                over.append([s + 1, e + 1, sd[0], sd[1]])
                s = None
                sd = None
        labels = [l or "" for l in d.get("labels", [])]
        manifest_vols.append({
            "id": vid, "key": v["key"], "name": v["title"], "pages": n,
            "dims": [default_dim[0], default_dim[1]], "dimsOver": over,
            "labels": labels,
            "parts": parts_out, "front": front,
        })

    manifest = {
        "title": BOOK_TITLE,
        "author": "成大先 主编",
        "stats": {"volumes": 5, "parts": sum(len(v["parts"]) for v in manifest_vols),
                  "chapters": total_chapters, "pages": sum(v["pages"] for v in manifest_vols),
                  "tables": cap_stat["表"], "figures": cap_stat["图"]},
        "volumes": manifest_vols,
    }

    with open(os.path.join(DATA_DIR, "manifest.js"), "w", encoding="utf-8") as f:
        f.write("window.BOOK_MANIFEST=" + json.dumps(manifest, ensure_ascii=False, separators=(",", ":")) + ";\n")

    with open(os.path.join(DATA_DIR, "captions.js"), "w", encoding="utf-8") as f:
        f.write("window.BOOK_CAPTIONS=" + json.dumps(caps, ensure_ascii=False, separators=(",", ":")) + ";\n")

    for vid in range(1, 6):
        with open(os.path.join(DATA_DIR, f"refs-{vid}.js"), "w", encoding="utf-8") as f:
            f.write("window.BOOK_REFS=window.BOOK_REFS||{};window.BOOK_REFS[%d]=%s;\n" % (vid, json.dumps(refs_out[str(vid)], ensure_ascii=False, separators=(",", ":"))))

    # search texts
    total_chars = 0
    for vid in range(1, 6):
        pages = vols[vid]["pages"]
        txt = "\x01".join(p["text"] for p in pages)
        total_chars += len(txt)
        with open(os.path.join(DATA_DIR, f"text-{vid}.js"), "w", encoding="utf-8") as f:
            f.write("window.BOOK_TEXT=window.BOOK_TEXT||{};window.BOOK_TEXT[%d]=%s;\n" % (vid, json.dumps(txt, ensure_ascii=False)))

    # summary
    print("manifest volumes:", [(v["name"], len(v["parts"]), sum(len(p["chapters"]) for p in v["parts"])) for v in manifest_vols])
    print("stats:", manifest["stats"])
    print("captions:", len(caps), "unique by key:", len(by_key), "dup keys:", sum(1 for l in by_key.values() if len(l) > 1))
    print("refs resolved:", resolved, "unresolved:", unresolved, "ambiguous:", ambiguous)
    print("search text chars:", total_chars)


if __name__ == "__main__":
    main()