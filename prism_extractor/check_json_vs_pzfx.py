"""Independent check of extract_pzfx output: reads the raw .pzfx text with regexes (no XML parser)
and compares every value, group, x axis, and recomputed n/mean/SD/SEM with the JSON.
Usage: py -I check_json_vs_pzfx.py "<file>.pzfx" "<file>.json"   (exit 0 = no mismatches)"""
import json, re, sys
from math import sqrt
from statistics import mean, stdev

src = open(sys.argv[1], encoding="utf-8").read()
doc = json.load(open(sys.argv[2], encoding="utf-8"))
strip = lambda s: re.sub(r"<[^>]+>", "", s).strip()
num = lambda s: None if not s.strip() else float(s.strip().rstrip("*"))

blocks = re.findall(r"<Table ID=\"([^\"]+)\"([^>]*)>(.*?)</Table>", src, re.S)
errs, checked = [], 0
assert len(blocks) == len(doc["tables"]), (len(blocks), len(doc["tables"]))

for (tid, attrs, body), t in zip(blocks, doc["tables"]):
    assert t["id"] == tid, (t["id"], tid)
    title = strip(re.search(r"<Title>(.*?)</Title>", body, re.S).group(1))
    if title != t["title"]: errs.append(f"{tid} title {title!r} != {t['title']!r}")

    ycols = re.findall(r"<YColumn[^>]*>(.*?)</YColumn>", body, re.S)
    exp = {}  # group -> list of animals (list of raw floats/None), built from source only
    has_x = 'TableType="OneWay"' not in attrs  # one-way: rows are animals; otherwise rows are the x axis
    for y in ycols:
        name = strip(re.search(r"<Title>(.*?)</Title>", y, re.S).group(1))
        subs = [[num(d) for d in re.findall(r"<d[^>]*>(.*?)</d>|<d[^>]*/>", s, re.S) ] if False else
                [num(m) for m in re.findall(r"<d[^>]*?(?:/>|>(.*?)</d>)", s, re.S)]
                for s in re.findall(r"<Subcolumn>(.*?)</Subcolumn>", y, re.S)]
        animals = subs if has_x else [list(r) for r in zip(*subs)]
        exp.setdefault(name, []).extend(animals)

    got = {g["name"]: [a["values"] for a in g["animals"]] for g in t["groups"]}
    if list(exp) != list(got): errs.append(f"{tid} group names/order {list(exp)} != {list(got)}")
    for name, animals in exp.items():
        if got.get(name) != animals:
            errs.append(f"{tid}/{name}: values differ")
        checked += sum(len(a) for a in animals)
        # recompute summaries from the source values
        g = next(g for g in t["groups"] if g["name"] == name)
        for k in range(len(animals[0])):
            vs = [a[k] for a in animals if a[k] is not None]
            m = mean(vs) if vs else None
            sd = stdev(vs) if len(vs) > 1 else None
            sem = sd / sqrt(len(vs)) if sd is not None else None
            for key, val in (("mean", m), ("sd", sd), ("sem", sem)):
                gv = g["summary"][key][k]
                if (val is None) != (gv is None) or (val is not None and abs(val - gv) > 1e-5):
                    errs.append(f"{tid}/{name}[{k}] {key}: source {val} vs json {gv}")
            if g["summary"]["n"][k] != len(vs): errs.append(f"{tid}/{name}[{k}] n")

    # x axis
    xm = re.search(r"<XColumn[^>]*>(.*?)</XColumn>", body, re.S)
    if xm and "<d" in xm.group(1):  # an empty x column is stored as unlabeled rows
        xs = [num(m) for m in re.findall(r"<d[^>]*?>(.*?)</d>", xm.group(1), re.S)]
        if xs != t["x"]["values"]: errs.append(f"{tid} x {xs} != {t['x']['values']}")

print("tables compared:", len(blocks))
print("value cells compared:", checked)
print("MISMATCHES:", len(errs))
for e in errs[:20]: print(" ", e)
sys.exit(1 if errs else 0)
