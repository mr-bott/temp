"""Read the statistics and the graph definitions that Prism saved inside a .pzfx file.

They live in the binary <Template> block (base64 + zlib). Only the readable text of that block is used,
so everything here is heuristic: each value is checked where possible and a warning is recorded when not.
shortcut: no binary decoding, so graph styling (symbols, colours, axis ranges) is NOT read, and asterisk
positions are not read (only their labels, in order).
"""
import base64
import re
import zlib
from pathlib import Path


def read_blob(path):
    m = re.search(r"<Template[^>]*>(.*?)</Template>", Path(path).read_text(encoding="utf-8"), re.S)
    return zlib.decompress(base64.b64decode(m.group(1))) if m else b""


def _strings(blob, minlen=4):
    return [(m.start(), m.group().decode()) for m in re.finditer(rb"[\x20-\x7e]{%d,}" % minlen, blob)]


# ---------------------------------------------------------------- statistics

HEADER = re.compile(r"^(.+?):(Tabular results|Multiple comparisons|ANOVA)$")
KINDS = [("2way ANOVA", "two-way ANOVA"), ("Ordinary one-way ANOVA", "one-way ANOVA"),
         ("Unpaired t test", "unpaired t test"), ("AUC of", "area under curve")]
P_STR = r"< ?0\.0001|\d\.\d{4}"


def _stars(p):
    return "ns" if p >= 0.05 else "*" if p >= 0.01 else "**" if p >= 0.001 else "***" if p >= 0.0001 else "****"


def _dedupe(lines):
    return [x for i, x in enumerate(lines) if i == 0 or x != lines[i - 1]]


def _consume(text, vals):
    """Backtracking match of run-together 4-significant-digit numbers against expected values."""
    if not vals:
        return text == ""
    for ln in range(3, 9):
        try:
            if abs(float(text[:ln]) - vals[0]) <= 0.0006 * max(1, abs(vals[0])) and _consume(text[ln:], vals[1:]):
                return True
        except ValueError:
            pass
    return False


def _sections(blob):
    strs = _strings(blob, 5)
    heads = [(o, m.group(1), m.group(2)) for o, s in strs if (m := HEADER.match(s))]
    if not heads:
        return []
    first = heads[0][0]
    for o, s in strs:  # results sheets without a ':' in their name (t test, AUC), only in the results area
        if o > first and (s.startswith("Unpaired t test with") or s.startswith("AUC of")) and ":" not in s:
            heads.append((o, s, "sheet"))
    heads.sort()
    out = []
    for i, (o, name, kind) in enumerate(heads):
        hi = heads[i + 1][0] if i + 1 < len(heads) else o + 25000
        out.append((name, kind, _dedupe([s for so, s in strs if o < so < hi])))
    return out


def _parse_anova(text, analysis):
    m = re.search(r"Table Analyzed(.+?)Alpha", text)
    analysis["test"] = m.group(1).strip() if m else None
    m = re.search(r"\n(.*?)Matching", text)
    analysis["table_analyzed"] = m.group(1).strip() if m else None
    m = re.search(r"(0\.\d+)% of total variation", text)
    analysis["alpha"] = float(m.group(1)) if m else None
    m = re.search(r"Source of Variation(.*?)ANOVA table", text, re.S)
    sources = [s for s in re.split(r"\s{2,}", m.group(1).strip())] if m else []
    fs = re.findall(r"F \((\d+), (\d+)\) = ([\d.]+)", text)
    ps = re.findall(r"(?<!\()P (<|=) ([\d.]+)", text)
    m = re.search(r"Significant\?((?:Yes|No)+)", text)
    sig = re.findall(r"Yes|No", m.group(1)) if m else []
    if not (len(sources) == len(fs) == len(ps) == len(sig)):
        analysis["warnings"].append(f"ANOVA table not fully read (sources {len(sources)}, F {len(fs)}, P {len(ps)}, flags {len(sig)})")
    analysis["anova"] = [{"source": s, "f": float(f[2]), "df_n": int(f[0]), "df_d": int(f[1]),
                          "p_value": ps[i][0] + ps[i][1] if i < len(ps) else None,
                          "significant": sig[i] == "Yes" if i < len(sig) else None}
                         for i, (s, f) in enumerate(zip(sources, fs))]


def _parse_comparisons(lines, analysis, table):
    text = "\n".join(lines)
    head = text.split("Test details")[0]
    m = re.search(r"Alpha(.*?)(?:\s{2}|\n|$)", head)
    method = m.group(1).strip() if m else None
    labels, row = [], None
    for tok in re.split(r"\s{2,}|\n", head.split("Alpha", 1)[-1].split(method or "\0", 1)[-1]):
        tok = tok.strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            row = float(tok) if "." in tok else int(tok)
        elif " vs. " in tok:
            labels.append({"row": row, "comparison": tok})
    d = re.match(r"(.*?)Number of families", head, re.S)
    sig = re.search(r"Significant\?((?:Yes|No)+)", text)
    sig = re.findall(r"Yes|No", sig.group(1)) if sig else []
    pm = re.search(r"(Individual|Adjusted) P Value((?:%s)+)" % P_STR, text)
    pvals = re.findall(P_STR, pm.group(2)) if pm else []
    seg = re.search(r"Mean Diff\.(.*?)(?:Mean 1|95%|Significant)", text)
    if not (len(labels) == len(sig) == len(pvals)):
        analysis["warnings"].append(f"comparison table not fully read (labels {len(labels)}, flags {len(sig)}, P {len(pvals)}); "
                                    "the columns that do not line up with the labels were left out")
        sig, pvals = (sig, pvals) if len(sig) == len(labels) == len(pvals) else (sig if len(sig) == len(labels) else [], pvals if len(pvals) == len(labels) else [])
    groups = {g["name"]: g["summary"]["mean"] for g in table["groups"]} if table else {}
    names = {c["comparison"].split(" vs. ")[i].strip() for c in labels for i in (0, 1)}
    missing = sorted(names - set(groups)) if groups else []
    if missing:
        analysis["stale"] = True
        analysis["warnings"].append(f"saved analysis refers to groups that are not in the data table: {missing}; "
                                    "it was probably run on an earlier version of the data")
    expected = None
    if table and not missing and table["x"] and table["x"]["values"]:
        xs = table["x"]["values"]
        try:
            expected = [groups[c["comparison"].split(" vs. ")[0].strip()][xs.index(c["row"])]
                        - groups[c["comparison"].split(" vs. ")[1].strip()][xs.index(c["row"])] for c in labels]
        except (ValueError, KeyError):
            expected = None
    verified = bool(seg and expected and _consume(seg.group(1), expected))
    comps = []
    for i, c in enumerate(labels):
        p = pvals[i].replace(" ", "") if i < len(pvals) else None
        pv = 0.00005 if p and p.startswith("<") else (float(p) if p else None)
        comps.append({**c, "significant": sig[i] == "Yes" if i < len(sig) else None,
                      "p_value": p, "p_value_kind": pm.group(1).lower() if pm else None,
                      "p_summary": _stars(pv) if pv is not None else None,
                      "mean_difference": round(expected[i], 4) if expected else None})
    analysis["multiple_comparisons"] = {
        "design": d.group(1).split("\n")[-1].strip() if d else None, "method": method,
        "mean_difference_source": ("computed from the data; equals the numbers Prism saved" if verified else
                                   "computed from the data; could not be matched to Prism's saved text") if expected else None,
        "comparisons": comps}


def _parse_ttest(lines, analysis, table_titles):
    for s in lines:
        m = re.search(r"(.+?)vs\.(.+?)(" + P_STR + r")(ns|\*{1,4})(Yes|No)(Two-tailed|One-tailed)t=(-?[\d.]+)", s)
        if m:
            a = m.group(1).strip()
            for t in table_titles:
                if a.startswith(t) and a != t:
                    analysis["table_analyzed"], a = t, a[len(t):].strip()
            c = {"comparison": f"{a} vs. {m.group(2).strip()}", "p_value": m.group(3).replace(" ", ""),
                 "p_summary": m.group(4), "significant": m.group(5) == "Yes", "tails": m.group(6), "t": float(m.group(7))}
            if c not in analysis.setdefault("comparisons", []):  # the saved text repeats each row
                analysis["comparisons"].append(c)
    if "comparisons" not in analysis:
        analysis["warnings"].append("t-test result row not found")


def read_statistics(blob, doc):
    tables = {t["title"]: t for t in doc["tables"]}
    analyses = {}
    for name, kind, lines in _sections(blob):
        a = analyses.setdefault(name, {"name": name, "kind": next((k for p, k in KINDS if name.startswith(p)), "other"),
                                       "table_analyzed": name.split(" of ", 1)[-1], "warnings": []})
        text = "\n".join(lines)
        if kind == "Tabular results":
            _parse_anova(text, a)
        elif kind == "ANOVA":  # one-way ANOVA summary: values are not labelled in the saved text
            a["f_tests"] = [{"df_n": int(x), "df_d": int(y), "f": float(f)} for x, y, f in re.findall(r"F \((\d+), (\d+)\) = ([\d.]+)", text)]
            a["p_values"] = ["".join(p) for p in re.findall(r"(?<!\()P (<|=) ([\d.]+)", text)]
        elif kind == "Multiple comparisons":
            _parse_comparisons(lines, a, tables.get(a.get("table_analyzed") or next(
                (t for t in tables if t in name), None)))
        elif name.startswith("Unpaired t test"):
            _parse_ttest(lines, a, list(tables))
        elif name.startswith("AUC of"):
            a["note"] = "area-under-curve calculation; its result is the AUC data table"
    return {"source": doc["source"]["file"], "analyses": list(analyses.values()),
            "note": "Read from the saved analyses in the Prism file; nothing here was recalculated, "
                    "except mean_difference, which is computed from the data and compared with Prism's saved text."}


# ---------------------------------------------------------------- graph definitions

def read_graph_defs(blob):
    """Graph records: title, y title, x title and asterisk labels, in file order."""
    strs = _strings(blob, 3)
    short = _strings(blob, 1)  # asterisk labels such as '*-' are only 2 characters long
    ys = [o for o, s in strs if s == "Y1Title-"]
    names = [(o, s[:-1]) for o, s in strs if s.endswith("-") and re.search(r"[A-Za-z]{3}", s) and "@" not in s and "+" not in s]
    defs = []
    for o in ys:
        before = [s for so, s in names if o - 1000 < so < o]
        if len(before) < 2:
            continue
        x_off = next((so for so, s in reversed(strs) if o - 3000 < so < o and s == "Study Day-"), None)
        defs.append({"title": before[-1], "y_title": before[-2], "x_title": "Study Day" if x_off else None,
                     "_start": x_off if x_off else o - 450})
    layout = next((o for o, s in strs if re.fullmatch(r"Layout \d+", s)), len(blob))
    for i, d in enumerate(defs):
        end = defs[i + 1]["_start"] if i + 1 < len(defs) else min(layout, d["_start"] + 20000)
        d["stars"] = [s[:-1] for o, s in short if d["_start"] <= o < end and re.fullmatch(r"\*{1,4}-", s)]
        del d["_start"]
    return defs
