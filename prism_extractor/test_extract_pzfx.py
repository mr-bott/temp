"""Self-check against 'CIA Validation Data 2015.pzfx'.  Run: py -I test_extract_pzfx.py"""
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from extract_pzfx import extract  # noqa: E402

doc = extract(HERE / "CIA Validation Data 2015.pzfx")
T = {t["id"]: t for t in doc["tables"]}
G = lambda tid, name: next(g for g in T[tid]["groups"] if g["name"] == name)  # noqa: E731

assert len(doc["tables"]) == 7 and not doc["warnings"], doc["warnings"]

# XY body weights: 3 groups x 8 animals x 9 days; raw value kept as read
bw = T["Table4"]
assert bw["x"]["values"] == [0, 21, 26, 28, 30, 34, 36, 38, 42]
assert [g["name"] for g in bw["groups"]] == ["Vehicle", "Dexamethasone", "Untreated"]
assert all(g["n"] == 8 and len(g["animals"][0]["values"]) == 9 for g in bw["groups"])
assert G("Table4", "Vehicle")["animals"][0]["values"][0] == 19.0
# mean of the 8 Vehicle day-0 values (19.0 20.2 21.4 21.6 21.0 21.1 22.4 18.0)
assert abs(G("Table4", "Vehicle")["summary"]["mean"][0] - 20.5875) < 1e-9

# one-animal-per-column table: 24 columns merge into 3 groups of 8
auc_in = T["Table13"]
assert [g["n"] for g in auc_in["groups"]] == [8, 8, 8]

# one-way table: no x axis, one animal per row
auc = T["Table15"]
assert auc["x"] is None and G("Table15", "Vehicle")["animals"][1]["values"] == [4.35]

# blank row titles on Table1 are filled from Table0 (labels agree where both exist)
assert T["Table1"]["x"]["values"] == [26, 29, 31, 34, 36, 38, 42]
assert T["Table1"]["x"]["labels_filled_from"] == "Table0"

# redrawn line graphs: 3 series x n days + 3 legend markers, and the asterisk labels stored in the file
from plot_graphs import GRAPHS, build_svg  # noqa: E402

for key, g in GRAPHS.items():
    svg = build_svg(doc, key)
    n_days = len(next(t for t in doc["tables"] if t["title"] == g["table"])["x"]["values"])
    assert svg.count("<circle") == 3 * n_days + 3, key
    assert svg.count(">*<") + svg.count(">**<") == len(g["stars"]), key
    from plot_graphs import graph_spec  # noqa: E402
    spec = graph_spec(doc, key)
    assert [s["name"] for s in spec["series"]] == ["Untreated", "Vehicle", "Dexamethasone"]
    assert all(len(s["points"]) == n_days for s in spec["series"]) and len(spec["asterisks"]) == len(g["stars"])

# bar chart (AUC): keeps the table's group order, one bar per group
bar = build_svg(doc, dict(table="AUC", title="AUC", ytitle="Average Clinical Score", xtitle=None, stars=["*"], y=None))
assert bar.count("<rect") == 1 + 3 and bar.index(">Vehicle<") < bar.index(">Dexamethasone<") < bar.index(">Untreated<")

# statistics and graph definitions saved in the Template block
from prism_stats import read_blob, read_graph_defs, read_statistics  # noqa: E402

blob = read_blob(HERE / "CIA Validation Data 2015.pzfx")
st = {a["name"]: a for a in read_statistics(blob, doc)["analyses"]}
hind = st["2way ANOVA of Average Hind Paw Score"]
assert hind["test"] == "Two-way RM ANOVA" and hind["anova"][0]["f"] == 6.685 and hind["anova"][0]["p_value"] == "<0.0001"
mc = hind["multiple_comparisons"]
assert mc["method"] == "Uncorrected Fisher's LSD" and len(mc["comparisons"]) == 14
assert mc["comparisons"][0]["p_value"] == "0.6894" and mc["comparisons"][0]["mean_difference"] == -0.25
assert "equals the numbers Prism saved" in mc["mean_difference_source"]
assert st["2way ANOVA of Total Score"]["stale"] and st["Ordinary one-way ANOVA of AUC"]["stale"]
tt = st["Unpaired t test with equal SD of AUC"]["comparisons"]
assert len(tt) == 1 and tt[0]["p_value"] == "0.0210" and tt[0]["p_summary"] == "*"
defs = read_graph_defs(blob)
assert [d["title"] for d in defs] == ["Average Clinical Score", "Average Hind Paw Clinical Score",
                                      "Average Fore Paw Clinical Score", "Total Clinical Score",
                                      "Body Weight Over Time", "AUC"]
assert [d["stars"] for d in defs] == [["**"] * 4, ["*", "**", "**", "**"], ["**"] * 4, ["*", "*", "*", "**"], [], ["*"]]

# recomputed statistics agree with what Prism saved (two-way RM ANOVA, Fisher's LSD, unpaired t test)
from prism_recompute import lsd, two_way_rm, unpaired_t  # noqa: E402

r = two_way_rm(next(t for t in doc["tables"] if t["title"] == "Average Hind Paw Score"))
assert all(abs(a["f"] - b) < 0.001 for a, b in zip(r["anova"][:4], [6.685, 1.961, 7.828, 29.65]))
assert [(a["df_n"], a["df_d"]) for a in r["anova"][:4]] == [(12, 126), (6, 126), (2, 21), (21, 126)]
c = lsd(r, "Vehicle")
assert len(c) == 14 and abs(c[0]["p"] - 0.6894) < 6e-5 and abs(c[2]["p"] - 0.3184) < 6e-5 and abs(c[0]["se"] - 0.6242) < 5e-5
auc_t = next(t for t in doc["tables"] if t["title"] == "AUC")
v = lambda n: [a["values"][0] for a in next(g for g in auc_t["groups"] if g["name"] == n)["animals"]]  # noqa: E731
u = unpaired_t(v("Dexamethasone"), v("Vehicle"))
assert abs(abs(u["t"]) - 2.600) < 0.001 and u["df"] == 14 and abs(u["p"] - 0.0210) < 6e-5

# .prism reader (Andrew's sample file, only if it is present): sizes equal the sample report's Table 1 and the
# mean / SEM / N equal Prism's own saved row statistics
from prism_reader import detect_format, read_prism  # noqa: E402

assert detect_format(HERE / "CIA Validation Data 2015.pzfx") == "pzfx"
PRISM = HERE.parent / "fwandrewtraonextchallenge" / "TTX_24_AD_10JUL25_Data Summary_11JUL25_corrected.prism"
if PRISM.exists():
    assert detect_format(PRISM) == "prism"
    pdoc, pst, pgr = read_prism(PRISM)
    PT = {t["title"]: t for t in pdoc["tables"]}
    assert len(PT) == 9 and not pdoc["warnings"] and len(pst["analyses"]) == 14 and len(pgr) == 10
    assert [g["n"] for g in PT["Summary_CS FR_ALL animals_C1 & C2"]["groups"]] == [13, 14, 13, 12, 13, 14, 13, 14]
    lay = {g["title"]: g["layouts"] for g in pgr}
    assert lay["Day 1 Baseline Activity"] == ["Activity"] and lay["D1_Pre & Post CS-US_ALL animals_C1 & C2"] == ["Freezing"]
    checked = 0
    for an in pst["analyses"]:
        if not an["name"].startswith("Row statistics of "):
            continue
        tb = PT[an["name"][len("Row statistics of "):]]
        for rt in (r for r in an["result_tables"] if r["kind"] == "y_se_n"):
            for ri, row in enumerate(rt["rows"]):
                nums = [float(x) if x not in ("", "NaN") else None for x in row[1:]]
                nums = nums[1:] if len(nums) == 1 + 3 * len(tb["groups"]) else nums   # leading X column
                for gi, g in enumerate(tb["groups"]):
                    m, se, n = nums[3 * gi:3 * gi + 3]
                    if m is not None and ri < len(g["summary"]["mean"]):
                        assert abs(m - g["summary"]["mean"][ri]) < 1e-6 and abs(n - g["summary"]["n"][ri]) < 1e-9
                        assert abs((se or 0) - (g["summary"]["sem"][ri] or 0)) < 1e-6
                        checked += 1
    assert checked >= 40, checked

# edge cases no real file here has: blank, '*'-excluded, Excluded="1", non-numeric, bad root
import tempfile  # noqa: E402

EDGE = """<?xml version="1.0"?><GraphPadPrismFile PrismXMLVersion="5.00"><Table ID="T" TableType="TwoWay">
<Title>edge</Title><RowTitlesColumn><Subcolumn><d>a</d><d>b</d><d>c</d></Subcolumn></RowTitlesColumn>
<YColumn><Title>A</Title>
<Subcolumn><d>1.5</d><d/><d>3.0*</d></Subcolumn>
<Subcolumn><d>2.0</d><d Excluded="1">9</d><d>abc</d></Subcolumn></YColumn></Table></GraphPadPrismFile>"""
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp) / "edge.pzfx"
    p.write_text(EDGE, encoding="utf-8")
    g = extract(p)["tables"][0]["groups"][0]
    assert [a["values"] for a in g["animals"]] == [[1.5, None, 3.0], [2.0, 9.0, None]]
    assert g["animals"][0]["excluded"] == [2] and g["animals"][1]["excluded"] == [1]
    assert g["summary"]["n"] == [2, 0, 0] and g["summary"]["mean"] == [1.75, None, None]
    assert len(extract(p)["warnings"]) == 1  # 'abc'
    # one-way table with an EMPTY row-titles column: rows are animals, not an x axis
    ONEWAY = EDGE.replace("<RowTitlesColumn><Subcolumn><d>a</d><d>b</d><d>c</d></Subcolumn></RowTitlesColumn>",
                          "<RowTitlesColumn><Subcolumn></Subcolumn></RowTitlesColumn>").replace("TwoWay", "OneWay")
    (Path(tmp) / "ow.pzfx").write_text(ONEWAY, encoding="utf-8")
    ow = extract(Path(tmp) / "ow.pzfx")["tables"][0]
    assert ow["x"] is None and ow["groups"][0]["n"] == 3  # 3 rows -> 3 animals
    (Path(tmp) / "bad.pzfx").write_text("<x/>", encoding="utf-8")
    try:
        extract(Path(tmp) / "bad.pzfx")
        raise AssertionError("bad root accepted")
    except ValueError:
        pass

print("ok")
