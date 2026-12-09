"""Read whatever the case ships as a data table, without assuming one format.

Delimited text, JSON and .xlsx are all supported. .xlsx is parsed with the
standard library (a workbook is a zip of XML), so a table still loads in an
interpreter that has no openpyxl installed. Every failure is returned as a note
instead of an exception: a chart skill that crashes on a stray byte is useless.
"""

import csv
import io
import json
import os
import re
import zipfile
from xml.etree import ElementTree

NULL_TOKENS = {"", "-", "--", "na", "n/a", "nan", "null", "none", "nd", "#n/a", "."}

# "12.3 ± 0.4", "12.3+-0.4", "12.3 (0.4)" -- a mean with its dispersion written
# in the same cell. Reading the ± correctly is the difference between plotting
# the mean and silently plotting the number that happens to come first.
MEASURE_RE = re.compile(
    r"^\s*(?P<mean>[<>~]?\s*[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)"
    r"\s*(?:±|\+/-|\+-|\u00b1)\s*(?P<sd>[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)"
)
PAREN_SD_RE = re.compile(
    r"^\s*(?P<mean>[-+]?\d+(?:[.,]\d+)?)\s*\(\s*(?P<sd>\d+(?:[.,]\d+)?)\s*\)\s*$")
UNIT_RE = re.compile(r"^(?P<name>.*?)\s*[\(\[]\s*(?P<unit>[^\)\]]{1,24})\s*[\)\]]\s*$")


def split_unit(header):
    """'Tumor volume (mm³)' -> ('Tumor volume', 'mm³'). Units belong in the axis label."""
    text = str(header or "").strip()
    m = UNIT_RE.match(text)
    if not m or not m.group("name").strip():
        return text, ""
    unit = m.group("unit").strip()
    # A parenthesised plural or a pure number is not a unit.
    if re.match(r"^[0-9\s.,]+$", unit):
        return text, ""
    return m.group("name").strip(), unit


def parse_number(text):
    """Return (value, dispersion) or (None, None). Handles 'mean ± sd' cells."""
    if text is None:
        return None, None
    raw = str(text).strip()
    if raw.lower() in NULL_TOKENS:
        return None, None
    m = MEASURE_RE.match(raw)
    if m:
        return _float(m.group("mean")), _abs_float(m.group("sd"))
    m = PAREN_SD_RE.match(raw)
    if m:
        return _float(m.group("mean")), _abs_float(m.group("sd"))
    cleaned = raw.replace(",", "") if raw.count(",") and "." in raw else raw
    cleaned = cleaned.replace("\u2212", "-").replace("\u00a0", " ")
    m = re.match(r"^\s*[<>~]?\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*%?\s*$", cleaned)
    if m:
        return _float(m.group(1)), None
    return None, None


def _float(text):
    try:
        return float(str(text).replace(" ", "").replace("\u2212", "-"))
    except (TypeError, ValueError):
        return None


def _abs_float(text):
    v = _float(text)
    return None if v is None else abs(v)


def _clean_header(name, index):
    text = str(name or "").strip().replace("\ufeff", "")
    if not text:
        text = "col%d" % (index + 1)
    return text


def _dedupe(headers):
    out, seen = [], {}
    for h in headers:
        if h in seen:
            seen[h] += 1
            out.append("%s_%d" % (h, seen[h]))
        else:
            seen[h] = 0
            out.append(h)
    return out


def _read_delimited(path, notes):
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        sample = fh.read(8192)
        fh.seek(0)
        delimiter = None
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
        except Exception:
            counts = {d: sample.count(d) for d in (",", ";", "\t", "|")}
            best = max(counts, key=counts.get)
            delimiter = best if counts[best] else ","
            if delimiter != ",":
                notes.append("delimiter sniffing failed; used %r by frequency" % delimiter)
        reader = csv.reader(fh, delimiter=delimiter)
        rows = [r for r in reader if any(str(c).strip() for c in r)]
    if not rows:
        return [], []
    header = _dedupe([_clean_header(c, i) for i, c in enumerate(rows[0])])
    body = []
    for r in rows[1:]:
        if len(r) < len(header):
            r = list(r) + [""] * (len(header) - len(r))
        body.append(r[:len(header)])
    return header, body


def _xlsx_cell_text(value, shared):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    # ElementTree node
    tag = value.tag.split("}")[-1]
    if tag == "v":
        return value.text or ""
    if tag == "is":
        return "".join(t.text or "" for t in value.iter() if t.tag.split("}")[-1] == "t")
    return ""


def _read_xlsx_minimal(path, notes):
    """Parse sheet1 with the standard library only."""
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ElementTree.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(t.text or "" for t in si.iter()
                                      if t.tag.split("}")[-1] == "t"))
        sheets = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            notes.append("xlsx has no worksheet part")
            return [], []
        if len(sheets) > 1:
            notes.append("xlsx has %d sheets; read the first one (%s)"
                         % (len(sheets), os.path.basename(sheets[0])))
        root = ElementTree.fromstring(zf.read(sheets[0]))
        grid = []
        for row in root.iter():
            if row.tag.split("}")[-1] != "row":
                continue
            cells = {}
            for cell in row:
                if cell.tag.split("}")[-1] != "c":
                    continue
                ref = cell.get("r") or ""
                col = re.match(r"([A-Z]+)", ref)
                idx = _col_index(col.group(1)) if col else len(cells)
                ctype = cell.get("t")
                vnode = None
                for child in cell:
                    if child.tag.split("}")[-1] == "v":
                        vnode = child
                if ctype == "s" and vnode is not None:
                    try:
                        cells[idx] = shared[int(vnode.text)]
                    except (ValueError, IndexError):
                        cells[idx] = ""
                elif ctype == "inlineStr":
                    cells[idx] = "".join(t.text or "" for t in cell.iter()
                                         if t.tag.split("}")[-1] == "t")
                else:
                    cells[idx] = (vnode.text or "") if vnode is not None else ""
            if cells:
                width = max(cells) + 1
                grid.append([cells.get(i, "") for i in range(width)])
    if not grid:
        return [], []
    header = _dedupe([_clean_header(c, i) for i, c in enumerate(grid[0])])
    body = []
    for r in grid[1:]:
        if len(r) < len(header):
            r = list(r) + [""] * (len(header) - len(r))
        body.append(r[:len(header)])
    return header, body


def _col_index(letters):
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch.upper()) - 64)
    return max(0, n - 1)


def _read_json(path, notes):
    with open(path, "r", encoding="utf-8-sig") as fh:
        payload = json.load(fh)
    if isinstance(payload, dict):
        for key in ("rows", "data", "records", "values"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
        else:
            if all(isinstance(v, list) for v in payload.values()) and payload:
                header = list(payload.keys())
                length = max(len(v) for v in payload.values())
                body = [[payload[h][i] if i < len(payload[h]) else "" for h in header]
                        for i in range(length)]
                return _dedupe(header), body
            notes.append("json object has no row list; treated as one record")
            payload = [payload]
    if not isinstance(payload, list) or not payload:
        return [], []
    if all(isinstance(item, dict) for item in payload):
        header = []
        for item in payload:
            for k in item:
                if k not in header:
                    header.append(str(k))
        body = [[item.get(h, "") for h in header] for item in payload]
        return _dedupe(header), body
    if all(isinstance(item, list) for item in payload):
        header = _dedupe([_clean_header(c, i) for i, c in enumerate(payload[0])])
        return header, [list(r) for r in payload[1:]]
    return [], []


class Table(object):
    """A table plus everything needed to trace a mark back to a cell."""

    def __init__(self, path, columns, rows, notes=None):
        self.path = path
        self.notes = list(notes or [])
        self.columns = list(columns)
        self.rows = [dict(zip(self.columns, r)) for r in rows]
        self.raw_rows = rows
        self.labels, self.units = {}, {}
        for col in self.columns:
            label, unit = split_unit(col)
            self.labels[col] = label
            self.units[col] = unit
        self.kinds = {}
        for col in self.columns:
            values = [parse_number(r.get(col))[0] for r in self.rows]
            numeric = [v for v in values if v is not None]
            self.kinds[col] = "numeric" if numeric and len(numeric) >= max(1, len(self.rows) // 2) else "text"
        # Missingness only means something for a measurement column; a text column
        # is "missing" only when the cell is empty.
        self.missing = {}
        for col in self.columns:
            if self.kinds[col] == "numeric":
                self.missing[col] = sum(1 for r in self.rows
                                        if parse_number(r.get(col))[0] is None)
            else:
                self.missing[col] = sum(1 for r in self.rows
                                        if str(r.get(col) or "").strip().lower() in NULL_TOKENS)

    @property
    def n_rows(self):
        return len(self.rows)

    def numeric_columns(self):
        return [c for c in self.columns if self.kinds[c] == "numeric"]

    def value(self, col, row_index):
        """1-based row index, the same number a spreadsheet shows."""
        row = self.rows[row_index - 1]
        return parse_number(row.get(col))

    def describe(self):
        return {
            "path": self.path,
            "bytes": os.path.getsize(self.path) if os.path.exists(self.path) else None,
            "rows": self.n_rows,
            "columns": [{"name": c, "label": self.labels[c], "unit": self.units[c],
                         "kind": self.kinds[c], "missing": self.missing[c]}
                        for c in self.columns],
            "notes": self.notes,
        }


def read_table(path, notes=None):
    """Dispatch on extension. Returns a Table (possibly empty) and never raises."""
    notes = [] if notes is None else notes
    if not path or not os.path.isfile(path):
        notes.append("data file not found: %r" % (path,))
        return Table(path, [], [], notes)
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".csv", ".tsv", ".txt", ".dat", ".tab"):
            columns, rows = _read_delimited(path, notes)
        elif ext in (".xlsx", ".xlsm"):
            columns, rows = _read_xlsx_minimal(path, notes)
        elif ext == ".xls":
            columns, rows = _read_xlsx_minimal(path, notes)
            if not columns:
                notes.append("legacy .xls binary format is not readable without a converter; "
                             "save as .xlsx or .csv")
        elif ext == ".json":
            columns, rows = _read_json(path, notes)
        else:
            columns, rows = _read_delimited(path, notes)
            notes.append("unrecognised extension %r; parsed as delimited text" % ext)
    except Exception as exc:                      # a broken file must not stop the run
        notes.append("failed to parse %s: %s: %s" % (os.path.basename(path),
                                                     type(exc).__name__, exc))
        return Table(path, [], [], notes)
    if not columns:
        notes.append("%s parsed to zero columns" % os.path.basename(path))
    return Table(path, columns, rows, notes)


def find_tables(directory, notes=None, limit=8):
    """All readable tables in a directory, biggest first (the main one is rarely tiny)."""
    exts = (".csv", ".tsv", ".txt", ".json", ".xlsx", ".xlsm", ".dat", ".tab")
    found = []
    for root, dirs, files in os.walk(directory or "."):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
        for name in sorted(files):
            if name.lower().endswith(exts):
                found.append(os.path.join(root, name))
    found.sort(key=lambda p: -os.path.getsize(p))
    return found[:limit]


_SUPERSCRIPTS = {"0": "\u2070", "1": "\u00b9", "2": "\u00b2", "3": "\u00b3",
                 "4": "\u2074", "5": "\u2075", "6": "\u2076", "7": "\u2077",
                 "8": "\u2078", "9": "\u2079", "-": "\u207b", "+": "\u207a"}


def pretty_unit(text):
    """'mm^3' -> 'mm³', 'm s^-1' -> 'm s⁻¹'. Journal style, without a math renderer."""
    if not text:
        return ""
    out = str(text)
    for exp, sup in (("^-2", "\u207b\u00b2"), ("^-1", "\u207b\u00b9"), ("^2", "\u00b2"),
                     ("^3", "\u00b3"), ("^1", "\u00b9")):
        out = out.replace(exp, sup)
    return out


def pretty_label(label, unit):
    unit = pretty_unit(unit)
    if not unit:
        return label
    return "%s (%s)" % (label, unit)
