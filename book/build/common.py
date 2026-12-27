# -*- coding: utf-8 -*-
"""Shared helpers for the Handbook-of-Mechanical-Design HTML book builder."""
import os
import re
import glob
import pymupdf

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUILD_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BUILD_DIR, "out")
DATA_DIR = os.path.join(os.path.dirname(BUILD_DIR), "data")
PAGES_DIR = os.path.join(os.path.dirname(BUILD_DIR), "pages")

# ---------------------------------------------------------------- volumes
# The three later volumes have a leading "-" in their file names (repo quirk).
VOLUMES = [
    {"id": 1, "key": "v1", "match": "第1卷", "title": "第1卷", "short": "第1卷"},
    {"id": 2, "key": "v2", "match": "第2卷", "title": "第2卷", "short": "第2卷"},
    {"id": 3, "key": "v3", "match": "第3卷", "title": "第3卷", "short": "第3卷"},
    {"id": 4, "key": "v4", "match": "第4卷", "title": "第4卷", "short": "第4卷"},
    {"id": 5, "key": "v5", "match": "第5卷", "title": "第5卷", "short": "第5卷"},
]


def pdf_path(vol_id):
    v = next(v for v in VOLUMES if v["id"] == vol_id)
    hits = sorted(glob.glob(os.path.join(ROOT, "*.PDF")))
    for p in hits:
        if v["match"] in os.path.basename(p):
            return p
    raise FileNotFoundError(v["match"])


# ---------------------------------------------------------------- text normalisation
_TRANS = {}
for _i in range(10):
    _TRANS[chr(0xFF10 + _i)] = str(_i)
for _i in range(26):
    _TRANS[chr(0xFF21 + _i)] = chr(65 + _i)
    _TRANS[chr(0xFF41 + _i)] = chr(97 + _i)
for _a, _b in {
    "\u2043": "-", "\u2044": "-", "\uff0d": "-", "\u2010": "-", "\u2011": "-", "\u2012": "-",
    "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-", "\u2500": "-",
    "\uff0e": ".", "\u2027": ".", "\u00b7": ".", "\u22c5": ".", "\u2219": ".",
    "\uff0f": "/", "\uff08": "(", "\uff09": ")", "\uff0c": ",", "\uff1a": ":", "\uff1b": ";",
    "\uff01": "!", "\uff1f": "?", "\uff1c": "<", "\uff1e": ">", "\uff1d": "=", "\uff0b": "+",
    "\uff0a": "*", "\uff05": "%", "\uff03": "#", "\uff20": "@", "\uff3c": "\\", "\uff06": "&",
    "\uff5b": "{", "\uff5d": "}", "\uff3b": "[", "\uff3d": "]", "\uff5e": "~", "\uffe5": "\u00a5",
    "\u3000": " ",
}.items():
    _TRANS[_a] = _b
# OCR private-use glyphs: U+1001B0 is the decimal point dot, the rest are fraction pieces.
_TRANS[chr(0x1001B0)] = "."
for _c in range(0x100000, 0x100FFF):
    _TRANS.setdefault(chr(_c), "")

TRANS_TABLE = str.maketrans(_TRANS)


def norm(s):
    """Full-width -> half-width, unify dashes/dots, drop PUA glyphs."""
    return s.translate(TRANS_TABLE)


_WS_RE = re.compile(r"[ \t\u00a0\u3000]+")


def clean_text(raw):
    """Normalised, single-line, whitespace-collapsed text for search & snippets."""
    t = norm(raw)
    lines = [_WS_RE.sub(" ", l).strip() for l in t.split("\n")]
    return " ".join(l for l in lines if l)


# ---------------------------------------------------------------- page labels
LABEL_RE = re.compile(r"^(\d{1,2})\s*-\s*(\d{1,4})$")


def page_label(text):
    """Printed page label (part-page, e.g. '1-6') from the first OCR line, or None."""
    t = text.strip()
    if not t:
        return None
    first = norm(t.split("\n")[0]).strip()
    m = LABEL_RE.match(first)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    return None


# ---------------------------------------------------------------- captions / references
CAP_RE = re.compile(r"^\s*([表图])\s*(\d{1,2})\s*-\s*(\d{1,2})\s*-\s*(\d{1,3})(?=$|[\s\u3000(（:：.、,，])")
REF_RE = re.compile(r"([表图])\s?(\d{1,2})\s?-\s?(\d{1,2})\s?-\s?(\d{1,3})")


def cluster_lines(words, ytol=6.0):
    """words: [(x0,y0,x1,y1,text)] -> list of (ycenter, [words sorted by x])."""
    ws = sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines = []
    for w in ws:
        yc = (w[1] + w[3]) / 2
        if lines and abs(yc - lines[-1][0]) <= ytol:
            lines[-1][1].append(w)
            n = len(lines[-1][1])
            lines[-1][0] = lines[-1][0] + (yc - lines[-1][0]) / n
        else:
            lines.append([yc, [w]])
    out = []
    for yc, ws_ in lines:
        ws_.sort(key=lambda w: w[0])
        out.append((yc, ws_))
    return out