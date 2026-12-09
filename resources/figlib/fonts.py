"""Font discovery with real glyph-coverage verification.

A Chinese label rendered with a latin-only font silently becomes tofu boxes -- a
failure that survives export and only a human notices. So coverage is proven with
fontTools against the actual characters the figure needs, not guessed from the
font name.
"""

import os
import shutil
import subprocess

CJK_CANDIDATES = (
    "Noto Sans CJK SC", "Noto Sans SC", "Noto Sans CJK JP", "Noto Serif CJK SC",
    "Source Han Sans SC", "Source Han Sans CN", "Source Han Serif SC",
    "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "Droid Sans Fallback",
    "SimHei", "SimSun", "Microsoft YaHei", "PingFang SC", "Heiti SC",
    "STHeiti", "Arial Unicode MS", "Hiragino Sans GB", "Sarasa Gothic SC",
    "LXGW WenKai", "Alibaba PuHuiTi", "HarmonyOS Sans SC",
)

CJK_FILE_HINTS = ("msyh", "simhei", "simsun", "msjh", "mingliu", "kaiu", "deng",
                  "noto", "sourcehan", "sourcehans", "wqy", "droidsansfallback",
                  "pingfang", "heiti", "sarasa", "lxgw", "alibaba", "harmonyos",
                  "arialuni", "fzhei", "fangsong", "stsong")

LATIN_FALLBACKS = ("DejaVu Sans", "Arial", "Helvetica", "Liberation Sans", "Nimbus Sans")

_COVER_CACHE = {}


def needs_cjk(text):
    for ch in text or "":
        o = ord(ch)
        if 0x2E80 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFF66:
            return True
    return False


def _covers(path, chars):
    """True only when every character has a real glyph in this font file."""
    key = (path, "".join(chars))
    if key in _COVER_CACHE:
        return _COVER_CACHE[key]
    try:
        from fontTools.ttLib import TTFont
    except Exception:
        _COVER_CACHE[key] = None
        return None  # cannot prove; caller must treat as unknown
    try:
        font = TTFont(path, fontNumber=0, lazy=True)
        cmap = font.getBestCmap() or {}
        ok = all(ord(c) in cmap for c in chars if c.strip())
        _COVER_CACHE[key] = ok
        return ok
    except Exception:
        _COVER_CACHE[key] = None
        return None


def _font_files_from_matplotlib():
    try:
        from matplotlib import font_manager
    except Exception:
        return []
    out = []
    for entry in font_manager.fontManager.ttflist:
        out.append((entry.name, entry.fname))
    return out


def _font_files_from_fc_list():
    if not shutil.which("fc-list"):
        return []
    try:
        raw = subprocess.run(["fc-list", "--format", "%{family[0]}|%{file}\n"],
                             capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return []
    out = []
    for line in raw.splitlines():
        if "|" in line:
            fam, path = line.split("|", 1)
            out.append((fam.strip(), path.strip()))
    return out


def _font_dirs():
    dirs = []
    for base in ("/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"),
                 "/System/Library/Fonts", "/Library/Fonts", "C:/Windows/Fonts",
                 os.path.expanduser("~/Library/Fonts")):
        if os.path.isdir(base):
            dirs.append(base)
    return dirs


def _walk_fonts():
    out = []
    for base in _font_dirs():
        for root, _dirs, files in os.walk(base):
            for name in files:
                low = name.lower()
                if low.endswith((".ttf", ".otf", ".ttc", ".otc")):
                    out.append((os.path.splitext(name)[0], os.path.join(root, name)))
    return out


def _name_is_cjk(family):
    low = (family or "").lower()
    return any(c.lower() in low for c in CJK_CANDIDATES)


def _file_is_cjk_hint(path):
    base = os.path.splitext(os.path.basename(path))[0].lower()
    return any(h in base for h in CJK_FILE_HINTS)


def _candidate_entries(want_cjk):
    """Path candidates in priority order: cheap hints first, full walk last."""
    out, seen = [], set()

    def push(origin, family, path, priority):
        if path and path not in seen and os.path.isfile(path):
            seen.add(path)
            out.append((priority, origin, family, path))

    for family, path in _font_files_from_matplotlib():
        if want_cjk:
            priority = 0 if _name_is_cjk(family) else 3
        else:
            priority = 0 if (family in LATIN_FALLBACKS) else 2
        push("matplotlib", family, path, priority)
    for family, path in _font_files_from_fc_list():
        push("fc-list", family, path, 0 if (want_cjk and _name_is_cjk(family)) else 4)
    for family, path in _walk_fonts():
        if want_cjk and not _file_is_cjk_hint(path):
            continue
        if want_cjk:
            priority = 1
        else:
            # Without matplotlib there is no curated list, so a raw directory walk
            # would happily pick a display face (AGENCYB.TTF) for body text.
            priority = 1 if (family in LATIN_FALLBACKS) else 5
        push("filesystem", family, path, priority)
    out.sort(key=lambda e: e[0])
    return [(origin, family, path) for _p, origin, family, path in out]


def resolve(text, verbose=False):
    """Pick the best available family for `text`. Returns a dict, never raises.

    Acceptance is decided by proven glyph coverage of the actual characters, not
    by the font's name -- "msyh.ttc" is Microsoft YaHei even though the filename
    says nothing of the sort.
    """
    chars = [c for c in (text or "") if c.strip()]
    sample = sorted(set(chars))[:80] or ["A"]
    want_cjk = needs_cjk(text or "")
    tried, unverified = [], None

    for origin, family, path in _candidate_entries(want_cjk):
        cov = _covers(path, sample)
        tried.append({"family": family, "path": path, "origin": origin, "coverage": cov})
        if cov:
            chain = [family]
            if family != "DejaVu Sans":
                chain.append("DejaVu Sans")  # matplotlib >=3.6 per-glyph fallback
            return {"family": family, "family_chain": chain, "path": path, "origin": origin,
                    "cjk": want_cjk, "verified": True, "status": "ok",
                    "tried": tried[:10]}
        if cov is None and unverified is None and (not want_cjk or _name_is_cjk(family)):
            unverified = {"family": family, "family_chain": [family, "DejaVu Sans"],
                          "path": path, "origin": origin, "cjk": want_cjk,
                          "verified": False, "status": "coverage_unverified",
                          "note": "fontTools unavailable (or file unreadable); glyph coverage "
                                  "could not be proven, font chosen by name only.",
                          "tried": tried[:10]}

    if unverified:
        return unverified
    if want_cjk:
        # A CJK label with no covering font is a real defect: report it, do not hide it.
        return {"family": "DejaVu Sans", "family_chain": ["DejaVu Sans"], "path": None,
                "cjk": True, "verified": False, "status": "missing_cjk_font",
                "tried": tried[:10],
                "note": "No installed font covers every CJK character in this figure; "
                        "labels may render as boxes. Install Noto Sans CJK SC or set "
                        "DIAG_FONT to a CJK-capable .ttf/.ttc."}
    return {"family": "DejaVu Sans", "family_chain": ["DejaVu Sans"], "path": None,
            "cjk": False, "verified": False, "status": "matplotlib_default",
            "tried": tried[:6],
            "note": "Fell back to the matplotlib bundled font."}


def register(matplotlib_font_manager, resolved):
    """Register a discovered font file with matplotlib so PDF/SVG embed it."""
    if not resolved.get("path"):
        return resolved
    try:
        matplotlib_font_manager.fontManager.addfont(resolved["path"])
        from matplotlib import font_manager
        name = font_manager.FontProperties(fname=resolved["path"]).get_name()
        resolved = dict(resolved, family=name)
    except Exception:
        pass
    return resolved


def override():
    """DIAG_FONT lets an operator pin an exact font file."""
    path = os.environ.get("DIAG_FONT")
    if path and os.path.isfile(path):
        return {"family": os.path.splitext(os.path.basename(path))[0], "path": path,
                "origin": "env", "cjk": True, "verified": _covers(path, "中文") is not False,
                "status": "ok_env"}
    return None
