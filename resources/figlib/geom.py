"""Text metrics and box geometry.

Everything is measured in PostScript points (1/72 inch). Widths are deliberately
conservative: over-estimating costs a little white space, under-estimating causes
label overflow, which is a scored defect ("文字溢出").
"""

import math

# CJK / full-width ranges that occupy roughly one em.
WIDE_RANGES = (
    (0x1100, 0x115F), (0x2E80, 0xA4CF), (0xA960, 0xA97F),
    (0xAC00, 0xD7A3), (0xF900, 0xFAFF), (0xFE30, 0xFE6F),
    (0xFF00, 0xFF60), (0xFFE0, 0xFFE6), (0x20000, 0x2FFFD),
)

# Multiplier of font size for a single character (DejaVu Sans metrics, padded ~5%).
_NARROW = set("iljtfr.,;:'!|()[]{}/\\" "’")
_WIDE = set("mMW@%&")


def is_wide(ch):
    o = ord(ch)
    for lo, hi in WIDE_RANGES:
        if lo <= o <= hi:
            return True
    return False


def char_units(ch):
    """Advance width in em units."""
    if ch in ("\n", "\r", "\t"):
        return 0.0
    if is_wide(ch):
        return 1.0
    if ch == " ":
        return 0.30
    if ch in _NARROW:
        return 0.30
    if ch in _WIDE:
        return 0.88
    if ch.isdigit():
        return 0.60
    if ch.isupper():
        return 0.66
    if "α" <= ch <= "ω" or "Α" <= ch <= "Ω":
        return 0.62
    return 0.53


def text_width(text, size_pt, bold=False):
    units = sum(char_units(c) for c in text)
    if bold:
        units *= 1.06
    return units * size_pt


def wrap_text(text, max_width, size_pt, bold=False):
    """Greedy wrap. Breaks on spaces for latin runs, per character for CJK.

    Returns a list of lines (never an empty list; empty input yields [""]).
    """
    text = (text or "").strip()
    if not text:
        return [""]
    if text_width(text, size_pt, bold) <= max_width:
        return [text]

    lines, current = [], ""
    tokens, buf = [], ""
    for ch in text:
        if is_wide(ch):
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        elif ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        else:
            buf += ch
    if buf:
        tokens.append(buf)

    for tok in tokens:
        candidate = current + tok
        if current and text_width(candidate.rstrip(), size_pt, bold) > max_width:
            lines.append(current.rstrip())
            current = "" if tok == " " else tok
        else:
            current = candidate
    if current.strip():
        lines.append(current.rstrip())
    return lines or [text]


def rect_intersection(cx, cy, w, h, tx, ty):
    """Point on the rectangle border from its centre toward (tx, ty)."""
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    hw, hh = w / 2.0, h / 2.0
    sx = hw / abs(dx) if dx else float("inf")
    sy = hh / abs(dy) if dy else float("inf")
    s = min(sx, sy)
    return cx + dx * s, cy + dy * s


def ellipse_intersection(cx, cy, w, h, tx, ty):
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    rx, ry = w / 2.0, h / 2.0
    denom = math.hypot(dx / rx, dy / ry)
    if denom == 0:
        return cx, cy
    return cx + dx / denom, cy + dy / denom


def box_intersection(node, tx, ty):
    if node.get("shape") in ("ellipse", "hexagon"):
        return ellipse_intersection(node["cx"], node["cy"], node["w"], node["h"], tx, ty)
    return rect_intersection(node["cx"], node["cy"], node["w"], node["h"], tx, ty)


def overlaps(a, b, pad=0.0):
    ax0, ay0 = a["x"] - pad, a["y"] - pad
    ax1, ay1 = a["x"] + a["w"] + pad, a["y"] + a["h"] + pad
    bx0, by0, bx1, by1 = b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]
    return ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1


def node_boxes(nodes):
    return [
        {"id": nid, "x": n["cx"] - n["w"] / 2.0, "y": n["cy"] - n["h"] / 2.0,
         "w": n["w"], "h": n["h"]}
        for nid, n in nodes.items()
    ]
