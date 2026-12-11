"""Write each graph as a PDF (vector) and a JSON (data + axes + labels) into graphs_for_andrew/.

Usage: py -I export_graphs.py [graph ...]   (default: fore_paw total body_weight; add hind_paw if wanted)
Needs the extracted JSON ('CIA Validation Data 2015.json') and Microsoft Edge or Chrome for the PDF step.
shortcut: PDF comes from a headless browser print; replace with a plotting library if one is approved.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))  # py -I does not add the script folder
from plot_graphs import GRAPHS, build_svg, graph_spec, W, H  # noqa: E402
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe"]


def to_pdf(svg, out, title):
    out = Path(out).resolve()  # the browser needs an absolute path
    exe = next((b for b in BROWSERS if Path(b).exists()), None)
    if not exe:
        raise SystemExit("no Edge/Chrome found for the PDF step")
    html = (f"<!doctype html><meta charset='utf-8'><title>{title}</title><style>@page{{size:{W}px {H}px;margin:0}}"
            f"html,body{{margin:0}}svg{{display:block}}</style>{svg}")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "g.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
                        f"--user-data-dir={tmp}/profile", f"--print-to-pdf={out}", page.as_uri()],
                       check=True, capture_output=True, timeout=120)
    if not out.exists():
        raise SystemExit(f"PDF not written: {out}")


if __name__ == "__main__":
    keys = sys.argv[1:] or ["fore_paw", "total", "body_weight"]
    doc = json.loads((HERE / "CIA Validation Data 2015.json").read_text(encoding="utf-8"))
    out_dir = HERE / "graphs_for_andrew"
    out_dir.mkdir(exist_ok=True)
    for k in keys:
        assert k in GRAPHS, f"unknown graph {k}; choose from {list(GRAPHS)}"
        (out_dir / f"{k}.json").write_text(json.dumps(graph_spec(doc, k), indent=2, ensure_ascii=False), encoding="utf-8")
        to_pdf(build_svg(doc, k), out_dir / f"{k}.pdf", GRAPHS[k]["title"])
        print("wrote", out_dir / f"{k}.pdf", "and", f"{k}.json")
