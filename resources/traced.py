"""Query the mark map: data -> mark, mark -> data.

The figure is only reviewable if a reader can point at a bar and land on the
spreadsheet row behind it, and vice versa. This CLI does both directions against
the mark map written by render.py.
"""

import argparse
import json
import os
import sys


def _load(work):
    path = os.path.join(work, "mark_map.json")
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _source_line(data_path, row):
    """The literal line a reviewer would see in the file."""
    if not data_path or not os.path.isfile(data_path):
        return None
    try:
        with open(data_path, "r", encoding="utf-8-sig", errors="replace") as fh:
            lines = fh.read().splitlines()
    except Exception:
        return None
    # Row numbers are data rows, so line 1 is the header.
    if 1 <= row <= len(lines) - 1:
        return lines[row]
    return None


def _match_row(marks, row):
    return [m for m in marks if row in (m.get("data_rows") or [])]


def _match_value(marks, value, tol):
    out = []
    for mark in marks:
        if mark.get("value") is None:
            continue
        if abs(mark["value"] - value) <= tol * max(1.0, abs(value)):
            out.append(mark)
    return out


def _match_mark(marks, token):
    out = []
    for mark in marks:
        name = "%s/%s/%s" % (mark["panel"], mark["series"], mark["category"])
        if token in ("all", "") or token == name or token in name:
            out.append(mark)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Trace marks back to source rows")
    parser.add_argument("--work", default="work")
    parser.add_argument("--row", type=int, help="1-based data row")
    parser.add_argument("--value", type=float, help="value shown in the figure")
    parser.add_argument("--tol", type=float, default=1e-6)
    parser.add_argument("--mark", default="", help="panel/series/category")
    parser.add_argument("--panel", default="")
    parser.add_argument("--data", default="", help="source table, for --row context")
    args = parser.parse_args(argv)

    marks = _load(args.work)
    if args.row is not None:
        hits = _match_row(marks, args.row)
    elif args.value is not None:
        hits = _match_value(marks, args.value, args.tol)
    else:
        hits = _match_mark(marks, args.mark)
        if args.panel:
            hits = [m for m in hits if m["panel"] == args.panel]

    context = None
    if args.row is not None and args.data:
        context = _source_line(args.data, args.row)

    payload = {"query": {"row": args.row, "value": args.value, "mark": args.mark or None,
                         "panel": args.panel or None},
               "matches": len(hits),
               "marks": [{"mark": "%s/%s/%s" % (m["panel"], m["series"], m["category"]),
                          "value": m["value"], "error": m["error"],
                          "error_kind": m["error_kind"], "n": m["n"],
                          "data_rows": m.get("data_rows"),
                          "data_file": m.get("data_file"),
                          "y_column": m.get("y_column"),
                          "cells": m.get("cells")} for m in hits[:50]],
               "source_line": context}
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
