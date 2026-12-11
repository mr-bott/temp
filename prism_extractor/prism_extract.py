"""One command: Prism file -> folder with main.json (all data), statistics.json, and graphs/ (PDF + JSON each).

Usage: py -I prism_extract.py "<file>" [output_folder]     (default folder: <file name>_output next to the file)
Reads  .pzfx (XML)  and  .prism (Prism 10 archive).  The older binary .pzf is not readable: re-save it in Prism.

main.json        every table, group, animal and day, with n / mean / SD / SEM
statistics.json  .pzfx: the saved analyses parsed from text (tests, ANOVA tables, comparisons, P values)
                 .prism: every saved analysis with its result tables exactly as Prism displays them
graphs/          each graph saved in the file, redrawn as PDF + JSON, plus index.json (with the layouts each graph is on)
shortcut: graph styling and asterisk positions are not read from the binary records; see plot_graphs.py.
          For .prism no asterisks are drawn (their positions are unknown); their labels are listed in index.json.
"""
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))  # py -I does not add the script folder
from export_graphs import to_pdf  # noqa: E402
from extract_pzfx import extract  # noqa: E402
from plot_graphs import build_svg, graph_spec  # noqa: E402
from prism_reader import detect_format, read_prism  # noqa: E402
from prism_stats import read_blob, read_graph_defs, read_statistics  # noqa: E402

DROP = {"clinical", "over", "time", "of", "the"}
ALIAS = {"bw": "body weight", "bws": "body weight"}


def _words(s):
    ws = []
    for w in re.findall(r"[a-z]+", s.lower()):
        ws += ALIAS.get(w, w).split()
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in ws} - DROP


def match_table(title, tables):
    """Best table for a graph title by shared words (None when nothing overlaps enough)."""
    a = _words(title)
    best = max(tables, key=lambda t: len(a & _words(t["title"])) / max(len(a | _words(t["title"])), 1))
    score = len(a & _words(best["title"])) / max(len(a | _words(best["title"])), 1)
    return best if score >= 0.5 else None


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:80]


def _pzfx(path):
    doc = extract(path)
    blob = read_blob(path)
    defs = []
    for d in read_graph_defs(blob):
        t = match_table(d["title"], doc["tables"])
        if not t:  # title and y title are sometimes stored the other way round
            t = match_table(d["y_title"], doc["tables"])
            if t:
                d["title"], d["y_title"] = d["y_title"], d["title"]
        defs.append({**d, "table": t["title"] if t else None, "layouts": [], "draw_stars": True})
    return doc, read_statistics(blob, doc), defs


def _prism(path):
    doc, stats, graphs = read_prism(path)
    return doc, stats, [{**g, "draw_stars": False} for g in graphs]


def run(path, out):
    fmt = detect_format(path)
    if fmt not in ("pzfx", "prism"):
        raise SystemExit(f"{path.name}: cannot read this file ({'older binary .pzf: open it in Prism and save as .pzfx or .prism' if fmt == 'pzf' else 'not a Prism file'}).")
    out.mkdir(parents=True, exist_ok=True)
    (out / "graphs").mkdir(exist_ok=True)
    doc, stats, defs = (_pzfx if fmt == "pzfx" else _prism)(path)
    (out / "main.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "statistics.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    index = {"format": fmt, "graphs": [], "skipped": []}
    used = set()
    for d in defs:
        tables = {t["title"]: t for t in doc["tables"]}
        t = tables.get(d["table"])
        if not t or not t["groups"] or not any(g["animals"] for g in t["groups"]):
            index["skipped"].append({"title": d["title"], "reason": "no matching data table"})
            continue
        gdef = {"table": t["title"], "title": d["title"], "ytitle": d["y_title"] or "", "xtitle": d["x_title"],
                "stars": d["stars"] if d["draw_stars"] else [], "y": None}
        name = slug(d["title"])
        name = name if name not in used else f"{name}_{len(used)}"
        used.add(name)
        try:
            svg = build_svg(doc, gdef)
            spec = graph_spec(doc, gdef)
        except (StopIteration, ValueError, ZeroDivisionError, KeyError, TypeError) as e:
            index["skipped"].append({"title": d["title"], "reason": f"could not draw: {e!r}"})
            continue
        (out / "graphs" / f"{name}.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            to_pdf(svg, out / "graphs" / f"{name}.pdf", d["title"])
            ext = "pdf"
        except (SystemExit, Exception):  # no browser / print failed: keep the SVG instead
            (out / "graphs" / f"{name}.svg").write_text(svg, encoding="utf-8")
            ext = "svg"
        index["graphs"].append({"title": d["title"], "file": f"{name}.{ext}", "json": f"{name}.json", "table": t["title"],
                                "chart": spec["chart_type"], "layouts": d["layouts"], "asterisk_labels_in_file": d["stars"]})
    (out / "graphs" / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    return doc, stats, index


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    p = Path(sys.argv[1])
    o = Path(sys.argv[2]) if len(sys.argv) > 2 else p.with_name(p.stem + "_output")
    try:
        doc, stats, index = run(p, o)
    except (ET.ParseError, zipfile.BadZipFile, OSError) as e:
        raise SystemExit(f"{p.name}: could not be read ({e})")
    n_animals = sum(len(g["animals"]) for t in doc["tables"] for g in t["groups"])
    print(f"{p.name} ({index['format']}) -> {o}")
    print(f"  main.json        {len(doc['tables'])} tables, {n_animals} animal series, {len(doc['warnings'])} warnings")
    stale = [a["name"] for a in stats["analyses"] if a.get("stale")]
    print(f"  statistics.json  {len(stats['analyses'])} analyses" + (f"; stale (refer to groups not in the data): {stale}" if stale else ""))
    print(f"  graphs/          {len(index['graphs'])} drawn" + (f", skipped: {index['skipped']}" if index["skipped"] else ""))
