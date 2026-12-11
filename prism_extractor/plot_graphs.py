"""Redraw the graphs stored in a Prism file from the extracted JSON (stdlib only, SVG output).

A graph definition is a dict: table, title, ytitle, xtitle, stars, kind ('line' or 'bar'), y (range or None).
Data (means, SEM) comes from the JSON. Look is one generic style copied by eye from Andrew's Prism2 sample.
shortcut: asterisk labels are placed on the last days (line) or on the 2nd, 3rd... group (bar, as if compared
with the first group); their real positions are in the binary and are not read. Axis ranges are automatic
unless a preset gives one. Not computed: the asterisks.
"""
import math
from html import escape as esc

GRAPHS = {  # presets for 'CIA Validation Data 2015.pzfx'; titles and labels as stored in that file
    "hind_paw": dict(table="Average Hind Paw Score", title="Average Hind Paw Clinical Score", ytitle="Clinical Score",
                     y=(-1, 4), stars=["*", "**", "**", "**"]),
    "fore_paw": dict(table="Average Fore Paw Score", title="Average Fore Paw Clinical Score", ytitle="Clinical Score",
                     y=(-1, 4), stars=["**", "**", "**", "**"]),
    "total": dict(table="Total Score", title="Total Clinical Score", ytitle="Clinical Score",
                  y=None, stars=["*", "*", "*", "**"]),
    "body_weight": dict(table="BWs", title="Body Weight Over Time", ytitle="Body Weights (g)", y=None, stars=[]),
}
STYLE = {"Untreated": "#000000", "Vehicle": "#ffffff", "Dexamethasone": "#00a9a9"}  # marker/bar fills
PALETTE = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46c8c8", "#f032e6", "#b4d62a",
           "#fabebe", "#008080", "#9a6324", "#800000"]
W, H = 1372, 900
X_LEFT, X_RIGHT, Y_TOP, Y_BOT = 178, 1057, 118, 703
PX0, PX1 = 237, 990
FONT = "font-family='Arial,Helvetica,sans-serif' font-weight='bold'"


def _def(g):
    return GRAPHS[g] if isinstance(g, str) else g


def _fills(names):
    return {n: STYLE.get(n) or PALETTE[i % len(PALETTE)] for i, n in enumerate(names)}


def _order(names):  # file draw order for the usual groups, then the rest in table order
    return [n for n in STYLE if n in names] + [n for n in names if n not in STYLE]


def nice_range(pairs, scores):
    hi, lo = max(m + e for m, e in pairs), min(m - e for m, e in pairs)
    step = next(s for s in (0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9) if (hi - min(lo, 0)) / s <= 6)
    top = math.ceil(hi / step) * step
    return ((-step, top) if scores else (math.floor(lo / step) * step, top)), step


def _ticks(lo, hi, step):
    n = int(round((hi - lo) / step))
    return [lo + i * step for i in range(n + 1)]


def _fmt(v):
    return v if isinstance(v, str) else f"{v:g}"


def _prepare(doc, g):
    g = _def(g)
    t = next(t for t in doc["tables"] if t["title"] == g["table"])
    groups = {x["name"]: x["summary"] for x in t["groups"]}
    kind = g.get("kind") or ("bar" if t["type"] == "OneWay" else "line")
    names = list(groups) if kind == "bar" else _order(list(groups))   # bars keep the table's group order
    pairs = [(m, e or 0) for n in names for m, e in zip(groups[n]["mean"], groups[n]["sem"]) if m is not None]
    scores = "score" in g["ytitle"].lower()
    if g.get("y"):
        (ymin, ymax), step = g["y"], 1
    elif kind == "bar":
        (_, ymax), step = nice_range(pairs, False)
        ymin = 0
    else:
        (ymin, ymax), step = nice_range(pairs, scores)
    return g, t, groups, names, kind, scores, ymin, ymax, step


def _frame(g, ymin, ymax, step, py, scores, xtitle, f):
    o = [f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{H}' viewBox='0 0 {W} {H}'>",
         f"<rect width='{W}' height='{H}' fill='white'/>",
         f"<text x='{(X_LEFT + X_RIGHT) / 2 - 3}' y='60' text-anchor='middle' font-size='54' {f}>{esc(g['title'])}</text>",
         f"<line x1='{X_LEFT}' y1='{Y_TOP - 4}' x2='{X_LEFT}' y2='{Y_BOT + 4}' stroke='black' stroke-width='9'/>",
         f"<line x1='{X_LEFT - 4}' y1='{Y_BOT}' x2='{X_RIGHT}' y2='{Y_BOT}' stroke='black' stroke-width='9'/>",
         f"<text transform='translate(62 {(Y_TOP + Y_BOT) / 2}) rotate(-90)' text-anchor='middle' font-size='46' {f}>{esc(g['ytitle'])}</text>"]
    if xtitle:
        o.append(f"<text x='{(X_LEFT + X_RIGHT) / 2 - 20}' y='880' text-anchor='middle' font-size='46' {f}>{esc(xtitle)}</text>")
    if scores and ymin < 0 < ymax:
        o.append(f"<line x1='{X_LEFT}' y1='{py(0)}' x2='{X_RIGHT}' y2='{py(0)}' stroke='black' stroke-width='4' stroke-dasharray='2 12'/>")
    for v in _ticks(ymin, ymax, step):
        o.append(f"<line x1='{X_LEFT - 18}' y1='{py(v)}' x2='{X_LEFT}' y2='{py(v)}' stroke='black' stroke-width='9'/>")
        o.append(f"<text x='{X_LEFT - 28}' y='{py(v) + 16}' text-anchor='end' font-size='46' {f}>{v:g}</text>")
    return o


def _xlabels(o, px, xs, f, size=42):
    for i, d in enumerate(xs):
        o.append(f"<line x1='{px(i):.1f}' y1='{Y_BOT}' x2='{px(i):.1f}' y2='{Y_BOT + 18}' stroke='black' stroke-width='9'/>")
        o.append(f"<text transform='translate({px(i) + 14:.1f} {Y_BOT + 40}) rotate(-45)' text-anchor='end' font-size='{size}' {f}>{esc(_fmt(d) if len(_fmt(d)) <= 16 else _fmt(d)[:15] + chr(0x2026))}</text>")


def build_svg(doc, graph):
    g, t, groups, names, kind, scores, ymin, ymax, step = _prepare(doc, graph)
    py = lambda v: Y_BOT - (v - ymin) / (ymax - ymin) * (Y_BOT - Y_TOP)
    fills = _fills(names)
    f = FONT
    if kind == "bar":
        return _bar_svg(g, groups, names, fills, ymin, ymax, step, py, f)
    xs = [d if d is not None else i + 1 for i, d in enumerate(t["x"]["values"])]
    n = len(xs)
    numeric = t["type"] == "XY" and all(isinstance(d, (int, float)) for d in xs) and xs[-1] != xs[0]
    px = (lambda i: PX0 + (xs[i] - xs[0]) / (xs[-1] - xs[0]) * (PX1 - PX0)) if numeric \
        else (lambda i: PX0 + i * (PX1 - PX0) / max(n - 1, 1))
    o = _frame(g, ymin, ymax, step, py, scores, g.get("xtitle", "Study Day"), f)
    _xlabels(o, px, xs, f)
    stars = g["stars"] if isinstance(g["stars"], dict) else dict(zip(range(n - len(g["stars"]), n), g["stars"]))
    for name in names:
        m, s = groups[name]["mean"], groups[name]["sem"]
        pts = [(i, v) for i, v in enumerate(m) if v is not None]
        line = fills[name] if name not in STYLE else "black"   # extra groups get their own colour so lines can be told apart
        o.append("<polyline fill='none' stroke='%s' stroke-width='7' points='%s'/>" % (line, " ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in pts)))
        for i, v in pts:
            e = s[i]
            if e:
                o.append(f"<path d='M{px(i):.1f} {py(v - e):.1f}V{py(v + e):.1f}M{px(i) - 14:.1f} {py(v - e):.1f}H{px(i) + 14:.1f}M{px(i) - 14:.1f} {py(v + e):.1f}H{px(i) + 14:.1f}' stroke='black' stroke-width='5' fill='none'/>")
        for i, v in pts:
            o.append(f"<circle cx='{px(i):.1f}' cy='{py(v):.1f}' r='13' fill='{fills[name]}' stroke='black' stroke-width='6'/>")
        if name == "Dexamethasone" or (name == names[-1] and "Dexamethasone" not in names):
            for i, star in stars.items():
                if m[i] is not None:
                    o.append(f"<text x='{px(i):.1f}' y='{py(m[i] + (s[i] or 0) + 0.12 * (ymax - ymin) / 5):.1f}' text-anchor='middle' font-size='40' {f}>{star}</text>")
    step_y = min(50, 760 // max(len(names), 1))
    for k, name in enumerate(names):
        y = 70 + k * step_y
        o.append(f"<line x1='1030' y1='{y}' x2='1090' y2='{y}' stroke='black' stroke-width='7'/>")
        o.append(f"<circle cx='1060' cy='{y}' r='13' fill='{fills[name]}' stroke='black' stroke-width='6'/>")
        o.append(f"<text x='1104' y='{y + 13}' font-size='{max(14, min(36, step_y - 10, int(268 / (0.56 * max(len(name), 1)))))}' font-family='Arial,Helvetica,sans-serif'>{esc(name)}</text>")
    o.append("</svg>")
    return "\n".join(o)


def _bar_svg(g, groups, names, fills, ymin, ymax, step, py, f):
    o = _frame(g, ymin, ymax, step, py, False, g.get("xtitle"), f)
    n = len(names)
    slot = (X_RIGHT - X_LEFT - 40) / n
    px = lambda i: X_LEFT + 20 + slot * (i + 0.5)
    half = min(60, slot * 0.35)
    stars = dict(zip(range(1, n), g["stars"]))        # labels go on the 2nd, 3rd ... bar
    for i, name in enumerate(names):
        m, s = groups[name]["mean"][0], groups[name]["sem"][0] or 0
        o.append(f"<rect x='{px(i) - half:.1f}' y='{py(m):.1f}' width='{2 * half:.1f}' height='{max(py(0) - py(m), 0):.1f}' fill='{fills[name]}' stroke='black' stroke-width='8'/>")
        o.append(f"<path d='M{px(i):.1f} {py(m):.1f}V{py(m + s):.1f}M{px(i) - 20:.1f} {py(m + s):.1f}H{px(i) + 20:.1f}' stroke='black' stroke-width='7' fill='none'/>")
        if i in stars:
            o.append(f"<text x='{px(i):.1f}' y='{py(m + s) - 18:.1f}' text-anchor='middle' font-size='40' {f}>{stars[i]}</text>")
    for i, name in enumerate(names):
        label = esc(name if len(name) <= 18 else name[:17] + "…")   # long group names are shortened on the axis
        o.append(f"<line x1='{px(i):.1f}' y1='{Y_BOT}' x2='{px(i):.1f}' y2='{Y_BOT + 18}' stroke='black' stroke-width='9'/>")
        if n <= 4:   # short list: horizontal labels, as in the sample
            o.append(f"<text x='{px(i):.1f}' y='{Y_BOT + 62}' text-anchor='middle' font-size='36' {f}>{label}</text>")
        else:
            o.append(f"<text transform='translate({px(i) + 12:.1f} {Y_BOT + 36}) rotate(-45)' text-anchor='end' font-size='30' {f}>{label}</text>")
    o.append("</svg>")
    return "\n".join(o)


def graph_spec(doc, graph):
    """Everything needed to rebuild the graph, as plain data (written to JSON)."""
    g, t, groups, names, kind, scores, ymin, ymax, step = _prepare(doc, graph)
    fills = _fills(names)
    spec = {"title": g["title"], "chart_type": "bar, mean with upward SEM error bar" if kind == "bar" else "line, mean with SEM error bars",
            "source": {"file": doc["source"]["file"], "table": g["table"]},
            "y_axis": {"title": g["ytitle"], "min": ymin, "max": ymax, "step": step,
                       "range_source": "preset" if g.get("y") else "automatic (guess)"},
            "assumptions": ["Titles, axis titles and asterisk labels were read from the Prism file's saved graph; "
                            "which days or groups the asterisks belong to is assumed, not read from the file.",
                            "Marker, colour and line styling is a generic style, not read from the Prism file.",
                            "Asterisks are not computed from the data."]}
    if kind == "bar":
        spec["bars"] = [{"group": nme, "fill": fills[nme], "mean": groups[nme]["mean"][0],
                         "sem": groups[nme]["sem"][0], "n": groups[nme]["n"][0]} for nme in names]
        spec["asterisks"] = [{"group": names[i], "label": s} for i, s in zip(range(1, len(names)), g["stars"])]
        return spec
    xs = [d if d is not None else i + 1 for i, d in enumerate(t["x"]["values"])]
    n = len(xs)
    spec["x_axis"] = {"title": g.get("xtitle", "Study Day"), "type": "numeric" if t["type"] == "XY" else "categorical", "values": xs}
    spec["series"] = [{"name": nme, "marker_fill": fills[nme],
                       "points": [{"x": xs[i], "mean": groups[nme]["mean"][i], "sem": groups[nme]["sem"][i],
                                   "n": groups[nme]["n"][i]} for i in range(n)]} for nme in names]
    items = g["stars"].items() if isinstance(g["stars"], dict) else zip(range(n - len(g["stars"]), n), g["stars"])
    spec["asterisks"] = [{"series": "Dexamethasone" if "Dexamethasone" in names else names[-1], "x": xs[i], "label": s}
                         for i, s in items]
    if g.get("stars_note"):  # asterisks computed by us, not read from the file
        spec["assumptions"] = [g["stars_note"], spec["assumptions"][1]]
    return spec
