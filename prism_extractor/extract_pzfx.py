"""Extract the data tables of GraphPad Prism .pzfx files into JSON (+ a flat CSV).

Usage:  py -I extract_pzfx.py [file.pzfx ...]    (no args: every .pzfx next to this script)
Output: <name>.json (full structure, raw values kept) and <name>_long.csv, next to each input.

Skipped on purpose: the binary <Template> blob (saved graphs and Prism's own ANOVA text).
shortcut: summaries are plain n/mean/SD/SEM; no ANOVA / post-hoc, add when scipy is approved.
"""
import csv
import json
import sys
import xml.etree.ElementTree as ET
from math import sqrt
from pathlib import Path
from statistics import mean, stdev


def _text(e):
    return "".join(e.itertext()).strip() if e is not None else ""


def _label(s):
    """Row/x label: number when it parses, else the text, None when blank."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except ValueError:
        return s


def _cell(d, where, warnings):
    """<d> -> (value or None, excluded). Prism marks excluded values with a trailing '*'."""
    s = (d.text or "").strip()
    excluded = d.get("Excluded") == "1" or s.endswith("*")
    s = s.rstrip("*")
    if not s:
        return None, excluded
    try:
        return float(s), excluded
    except ValueError:
        warnings.append(f"{where}: non-numeric cell {s!r} stored as null")
        return None, excluded


def _summary(animals):
    out = {"n": [], "mean": [], "sd": [], "sem": []}
    for k in range(len(animals[0]["values"]) if animals else 0):
        vs = [a["values"][k] for a in animals
              if a["values"][k] is not None and k not in a.get("excluded", [])]
        sd = stdev(vs) if len(vs) > 1 else None
        out["n"].append(len(vs))
        out["mean"].append(round(mean(vs), 6) if vs else None)
        out["sd"].append(round(sd, 6) if sd is not None else None)
        out["sem"].append(round(sd / sqrt(len(vs)), 6) if sd is not None else None)
    return out


def parse_table(tb, warnings):
    tid, title = tb.get("ID"), _text(tb.find("Title"))
    where = f"{tid} '{title}'"
    t = {"id": tid, "title": title, "type": tb.get("TableType"), "x": None}

    xc, rc = tb.find("XColumn"), tb.find("RowTitlesColumn")
    if tb.get("TableType") != "OneWay":  # one-way tables: no x axis, each row is an animal
        if xc is not None:
            vals = [_cell(d, where + " X", warnings)[0] for d in xc.find("Subcolumn").findall("d")]
            t["x"] = {"label": _text(xc.find("Title")) or None, "values": vals}
        elif rc is not None:
            t["x"] = {"label": None, "values": [_label(d.text) for d in rc.find("Subcolumn").findall("d")]}
        if t["x"] is None or not t["x"]["values"]:  # x column left empty in Prism: keep the rows, unlabeled
            y1 = tb.find("YColumn")
            nrows = len(y1.find("Subcolumn").findall("d")) if y1 is not None and y1.find("Subcolumn") is not None else 0
            t["x"] = {"label": t["x"]["label"] if t["x"] else None, "values": [None] * nrows}

    groups = {}  # same title on several columns (one animal per column) -> one group
    for y in tb.findall("YColumn"):
        name = _text(y.find("Title")) or f"column{len(groups) + 1}"
        g = groups.setdefault(name, {"name": name, "animals": []})
        cols = [[_cell(d, f"{where} / {name}", warnings) for d in s.findall("d")]
                for s in y.findall("Subcolumn")]
        # with an x axis each subcolumn is one animal over x; without one each row is an animal
        series = cols if t["x"] is not None else [list(r) for r in zip(*cols)]
        for s in series:
            a = {"animal": len(g["animals"]) + 1, "values": [v for v, _ in s]}
            ex = [k for k, (_, e) in enumerate(s) if e]
            if ex:
                a["excluded"] = ex
            g["animals"].append(a)

    t["groups"] = list(groups.values())
    for g in t["groups"]:
        g["n"] = len(g["animals"])
        g["summary"] = _summary(g["animals"])
    return t


def _fill_row_labels(tables):
    """Prism often leaves row titles blank on tables that share rows with an earlier one."""
    for t in tables:
        x = t["x"]
        if not x or all(v is not None for v in x["values"]) or all(v is None for v in x["values"]):
            continue  # complete already, or no label to anchor a fill on (don't guess)
        for ref in tables:
            rv = ref["x"] and ref["x"]["values"]
            if (ref is not t and rv and len(rv) == len(x["values"]) and None not in rv
                    and all(a is None or a == b for a, b in zip(x["values"], rv))):
                x["values"], x["labels_filled_from"] = list(rv), ref["id"]
                break


def extract(path):
    root = ET.parse(path).getroot()
    if root.tag != "GraphPadPrismFile":
        raise ValueError(f"{path.name}: not a Prism .pzfx file (root <{root.tag}>)")
    warnings = []
    created = root.find("Created")
    info = root.find("Info")
    doc = {
        "source": {
            "file": path.name,
            "prism_xml_version": root.get("PrismXMLVersion"),
            "created": dict(created.find("OriginalVersion").attrib) if created is not None else None,
            "last_saved": dict(created.find("MostRecentVersion").attrib) if created is not None else None,
        },
        "info": {_text(c.find("Name")): _text(c.find("Value"))
                 for c in (info.findall("Constant") if info is not None else [])},
        "tables": [parse_table(tb, warnings) for tb in root.findall("Table")],
        "skipped": ["Template (binary: saved graphs and Prism's own analysis text)"],
        "warnings": warnings,
    }
    _fill_row_labels(doc["tables"])
    return doc


def write_long_csv(doc, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["table_id", "table_title", "group", "animal", "x", "value", "excluded"])
        for t in doc["tables"]:
            for g in t["groups"]:
                for a in g["animals"]:
                    for k, v in enumerate(a["values"]):
                        x = t["x"]["values"][k] if t["x"] else ""
                        w.writerow([t["id"], t["title"], g["name"], a["animal"],
                                    "" if x is None else x, "" if v is None else v,
                                    int(k in a.get("excluded", []))])


def main(argv):
    files = [Path(a) for a in argv] or sorted(Path(__file__).parent.glob("*.pzfx"))
    if not files:
        print("no .pzfx files found", file=sys.stderr)
        return 1
    rc = 0
    for p in files:
        try:
            doc = extract(p)
        except (OSError, ET.ParseError, ValueError) as e:
            print(f"FAILED {p}: {e}", file=sys.stderr)
            rc = 1
            continue
        out = p.with_suffix(".json")
        out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        write_long_csv(doc, p.with_name(p.stem + "_long.csv"))
        animals = sum(len(g["animals"]) for t in doc["tables"] for g in t["groups"])
        print(f"{p.name}: {len(doc['tables'])} tables, {animals} animal series, "
              f"{len(doc['warnings'])} warnings -> {out.name}, {p.stem}_long.csv")
        for w in doc["warnings"]:
            print("  warning:", w)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
