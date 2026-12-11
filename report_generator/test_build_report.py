"""py -I test_build_report.py   (reference studies only run if the files are present)"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report_rules as R                                      # noqa: E402
from build_report import build, find_sets                      # noqa: E402
from docx_tools import Docx, ptext, tag, pstyle                # noqa: E402

# --- rules ---------------------------------------------------------------------------------------------------------
assert R.to_past("Mice will be housed on a 12 hr cycle") == "Mice were housed on a 12 hr cycle"
assert R.to_past("The study will not be blinded") == "The study was not blinded"
assert R.to_past("Melior will record weights and will not dose") == "Melior recorded weights and did not dose"
assert R.compress_sizes([12, 20, 20]) == "12 (Group 1); 20 (Groups 2–3)"
assert R.clean_animal_line("No more than 4 mice per cage depending on size") == "4 mice per cage"
rows = [["Number of families", "1"], [], ["Dunnett's multiple comparisons test", "Mean Diff.", "CI", "Below?", "Summary",
                                        "Adjusted P Value", "A-?"],
        ["Sham vs. Bleo", "-0.1", "x", "Yes", "**", "0.0015", "B", "Bleo"], [], ["Test details", "Mean 1"],
        ["Sham vs. Bleo", "0.1", "0.2"]]
c = R.parse_comparisons(rows)
assert len(c) == 1 and c[0]["p"] == "0.0015" and R.significance_text(c) == "Bleo was significantly higher than Sham."

# --- reference studies ---------------------------------------------------------------------------------------------
ROOT = HERE.parent
for key, groups, total in [("OATH_02", [12, 20, 20], 52), ("OATH_03", [12, 16, 12], 40)]:
    s = find_sets(ROOT / "Trao Study Reports").get(key)
    if not s or "proposal" not in s:
        print("skip", key)
        continue
    out = Path(tempfile.mkdtemp()) / f"{key}.docx"
    info = build(s["proposal"], s["prism"], out)
    assert list(info["groups"].values()) == groups, info
    d = Docx(out)                                   # re-parse = well-formed XML
    text = "\n".join(ptext(k) for k in d.body if tag(k) == "p")
    assert f"Total number of animals: {total}" in text
    assert "will be" not in text.split("Experimental Procedures", 1)[1].split("Results", 1)[0]
    for gone in ("Terms and Conditions", "CONFIDENTIALITY", "Pricing", "Key Personnel", "Date of Issue"):
        assert gone.lower() not in text.lower(), gone
    assert out.with_suffix(".needs_input.md").exists()
print("ok")
