"""Read a Prism 10 '.prism' file (a ZIP of JSON + CSV) into the same structures the .pzfx path produces.

read_prism(path) -> (doc, statistics, graphs)
  doc         same shape as extract_pzfx.extract(): source, info, tables (groups -> animals -> values, n/mean/SD/SEM)
  statistics  every saved analysis with its result tables exactly as Prism displays them (text rows)
  graphs      each graph: title, axis/asterisk labels (read from its binary record), source table, layouts it sits on
Also: detect_format(path) -> 'pzfx' | 'prism' | 'pzf' | 'unknown'.
shortcut: graph formatting (symbols, colours, axes, asterisk positions) stays in Prism's binary record and is not
decoded; chart type is guessed from the table type (column table -> bars, xy table -> lines).
"""
import csv
import io
import json
import re
import zipfile
from pathlib import Path

from extract_pzfx import _summary
from prism_stats import read_graph_defs

UUID = re.compile(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")


def detect_format(path):
    p = Path(path)
    head = p.read_bytes()[:8]
    if zipfile.is_zipfile(p):
        with zipfile.ZipFile(p) as z:
            return "prism" if "document.json" in z.namelist() else "unknown"
    if head.lstrip()[:5] == b"<?xml" or b"GraphPadPrismFile" in p.read_bytes()[:400]:
        return "pzfx"
    if head[:4] == b"PCFF" or p.suffix.lower() == ".pzf":
        return "pzf"
    return "unknown"


def _s(x):
    """Prism stores some text as {'string': ..., 'formatting': ...}."""
    return x.get("string") if isinstance(x, dict) else x


def _num(c):
    c = (c or "").strip()
    if not c:
        return None
    try:
        return float(c)
    except ValueError:
        return None


class _Archive:
    def __init__(self, path):
        self.z = zipfile.ZipFile(path)
        self.names = [i.filename for i in self.z.infolist() if not i.is_dir()]
        self.doc = json.loads(self.z.read("document.json"))

    def json(self, name):
        return json.loads(self.z.read(name))

    def sheets(self, folder):
        out = {}
        for n in self.names:
            if n.startswith(folder + "/") and n.endswith("/sheet.json"):
                d = self.json(n)
                out[d["uid"]] = d
        return out

    def rows(self, sheet):
        try:
            raw = self.z.read(f"data/tables/{sheet['table']['uid']}/data.csv").decode("utf-8", "replace")
        except KeyError:  # an empty or collapsed sheet has no stored table
            return []
        return list(csv.reader(io.StringIO(raw)))

    def dataset(self, uid):
        return self.json(f"data/sets/{uid}.json")


def _rows(spec):
    """'5', '39~45' or '1,3~4' -> set of row indexes."""
    out = set()
    for part in str(spec).split(","):
        lo, _, hi = part.strip().partition("~")
        if lo:
            out |= set(range(int(lo), int(hi or lo) + 1))
    return out


def _excluded(rep):
    return set().union(*[_rows(c["rows"]) for c in rep.get("cellAttributes", []) if "EXCLUDED" in c.get("attributes", [])] or [set()])


def _columns(a, sheet, rows, warnings):
    """[(dataset json, [(csv column, used?, excluded rows)])] in order; csv column 0 holds the row titles."""
    sets = [a.dataset(u) for u in sheet["table"]["dataSets"]]
    width = max((len(r) for r in rows), default=0)

    def build(start):
        out, col = [], start
        for d in sets:
            reps = []
            if "replicate ranges" in d:   # one entry per range of replicate columns; lastRow -1 means an unused column
                for rr in d["replicate ranges"]:
                    rep = rr["replicate"]
                    for _ in sorted(_rows(rr["range"])):
                        reps.append((col, rep.get("lastRow", -1) >= 0, _excluded(rep)))
                        col += 1
            else:
                for rep in d.get("replicates") or [{}]:
                    reps.append((col, rep.get("lastRow", 0) >= 0, _excluded(rep)))
                    col += 1
            out.append((d, reps))
        return out, col

    out, end = build(1)
    if rows and width == end + 1:   # an extra X column sits right after the row titles
        out, end = build(2)
    if rows and width < end:
        warnings.append(f"{sheet['title']}: {end - 1} data columns expected, {width - 1} found in the CSV")
    return out


def _table(a, sheet, warnings):
    t = sheet["table"]
    rows = a.rows(sheet)
    cols = _columns(a, sheet, rows, warnings)
    cell = lambda r, c: rows[r][c] if r < len(rows) and c < len(rows[r]) else ""  # noqa: E731
    out = {"id": sheet["uid"], "title": sheet["title"], "x": None,
           "type": {"column": "OneWay", "xy": "XY"}.get(t["format"], t["format"])}
    xs = [reps for d, reps in cols if "DS_ATTR_X" in (d.get("attributes") or [])]
    ys = [(d, reps) for d, reps in cols if "DS_ATTR_X" not in (d.get("attributes") or [])]
    if t["format"] != "column":
        if xs:
            out["x"] = {"label": None, "values": [_num(cell(r, xs[0][0][0])) for r in range(len(rows))]}
        else:  # row titles are the x labels
            out["x"] = {"label": None, "values": [(cell(r, 0).strip() or None) for r in range(len(rows))]}
    groups = []
    for d, reps in ys:
        g = {"name": _s(d.get("title")) or f"column{len(groups) + 1}", "animals": []}
        if t["format"] == "column":            # each row is one animal
            c, _, ex = reps[0]
            vals = [_num(cell(r, c)) for r in range(len(rows))]
            while vals and vals[-1] is None:   # shorter groups are padded with blanks
                vals.pop()
            for i, v in enumerate(vals):
                an = {"animal": i + 1, "values": [v]}
                if i in ex:
                    an["excluded"] = [0]
                g["animals"].append(an)
        else:                                  # each replicate column is one animal over the rows
            for c, used, ex in reps:
                if not used:
                    continue
                an = {"animal": len(g["animals"]) + 1, "values": [_num(cell(r, c)) for r in range(len(rows))]}
                if ex:
                    an["excluded"] = sorted(r for r in ex if r < len(rows))
                g["animals"].append(an)
        groups.append(g)
    if t["format"] != "column":   # drop trailing rows that hold neither a label nor a value
        keep = max([r + 1 for r in range(len(rows)) if (out["x"]["values"][r] is not None)
                    or any(an["values"][r] is not None for g in groups for an in g["animals"])] or [0])
        out["x"]["values"] = out["x"]["values"][:keep]
        for g in groups:
            for an in g["animals"]:
                an["values"] = an["values"][:keep]
                if "excluded" in an:
                    an["excluded"] = [r for r in an["excluded"] if r < keep]
    for g in groups:
        g["n"] = len(g["animals"])
        g["summary"] = _summary(g["animals"]) if g["animals"] else {"n": [], "mean": [], "sd": [], "sem": []}
    out["groups"] = groups
    return out


def _info(a):
    for d in a.sheets("info").values():
        return {"title": d.get("title"), "experiment_date": d.get("experimentDate"), "notes": _s(d.get("notesText")),
                **{str(_s(c.get("name"))): _s(c.get("value")) for c in d.get("constants", []) if isinstance(c, dict)}}
    return {}


def _who(p, when):
    return {"CreatedByProgram": p.get("name"), "CreatedByVersion": p.get("version"), "Login": p.get("user"),
            "Platform": p.get("platform"), "DateTime": when}


def read_prism(path):
    path = Path(path)
    a = _Archive(path)
    warnings = []
    data = a.sheets("data/sheets")
    views = {u: s for u, s in data.items() if "ANALYSIS_VIEW" in s.get("flags", [])}
    plain = [u for u in a.doc["sheets"].get("data", []) if u in data and u not in views]
    plain += [u for u in data if u not in views and u not in plain]
    doc = {"source": {"file": path.name, "format": "prism", "format_version": a.doc.get("formatVersion"),
                      "created": _who(a.doc.get("createdBy", {}), a.doc.get("creationDate")),
                      "last_saved": _who(a.doc.get("modifiedBy", {}), a.doc.get("modificationDate"))},
           "info": _info(a), "tables": [_table(a, data[u], warnings) for u in plain],
           "skipped": ["graph formatting (binary record per graph)"], "warnings": warnings}

    ds2sheet = {d: u for u, s in data.items() for d in s["table"]["dataSets"]}
    title_of = lambda u: data[u]["title"] if u in data else None  # noqa: E731
    analyses = []
    for uid, an in a.sheets("analyses").items():
        folder = f"analyses/{uid}/"
        text = " ".join(a.z.read(n).decode("utf-8", "replace") for n in a.names if n.startswith(folder) and n.endswith(".json"))
        ids = set(UUID.findall(text))
        res = [data[u] for u in ids if u in views]
        src = {title_of(ds2sheet[u]) for u in ids if u in ds2sheet and ds2sheet[u] not in views}
        tables = []
        for v in sorted(res, key=lambda s: s["title"]):
            rows = a.rows(v)
            cols = _columns(a, v, rows, warnings)
            rows = [[c.strip() for c in r] for r in rows]
            while rows and not any(rows[-1]):
                rows.pop()
            rows = [r[:max((i + 1 for i, c in enumerate(r) if c), default=0)] for r in rows]  # drop trailing empty cells
            tables.append({"title": v["title"], "kind": "text" if v["table"]["dataFormat"] == "text" else v["table"]["dataFormat"],
                           "column_titles": [_s(d.get("title")) for d, _ in cols], "rows": rows})
        analyses.append({"name": an.get("title"), "analysis_class": an.get("analysisClass"),
                         "source_tables": sorted(s for s in src if s), "result_tables": tables})
    stats = {"source": path.name, "format": "prism", "analyses": sorted(analyses, key=lambda x: (x["name"] or "", x["source_tables"])),
             "note": "Result tables are copied exactly as Prism saved them (rows of text); nothing was recalculated."}

    layouts = {}
    for lay in a.sheets("layouts").values():
        for g in lay.get("linkedGraphSheets", []):
            layouts.setdefault(g, []).append(lay["title"])
    graphs = []
    gsheets = a.sheets("graphs")
    for uid in a.doc["sheets"].get("graphs", list(gsheets)):
        g = gsheets.get(uid)
        if not g:
            continue
        src = sorted({ds2sheet[d] for d in g.get("inputDataSets", []) if d in ds2sheet})
        d = {"title": g["title"], "y_title": None, "x_title": None, "stars": []}
        try:
            found = read_graph_defs(a.z.read(f"graphs/{uid}/data.bin"))
            if found:
                d.update({k: found[0][k] for k in ("y_title", "x_title", "stars")})
        except KeyError:
            pass
        graphs.append({**d, "uid": uid, "table": title_of(src[0]) if len(src) == 1 else None,
                       "layouts": sorted(layouts.get(uid, []))})
    return doc, stats, graphs
