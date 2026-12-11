"""Draft study report = proposal.docx + Prism file  ->  report.docx (+ needs_input.md).

Usage:
  py -I build_report.py proposal.docx data.prism [out.docx]
  py -I build_report.py --all <folder> <out_folder>      (pairs files by study name, e.g. OATH_02)

Rules come from report_rules.py (derived from OATH_02, OATH_03, TTX_24 and the annotated template).
Everything the code cannot know is highlighted yellow in the .docx and listed in <out>.needs_input.md.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "prism_extractor"))

import report_rules as R                                    # noqa: E402
from docx_tools import (Docx, W, edit_text, has_sectpr, highlight, blank, mk_p, mk_table,  # noqa: E402
                        ptext, pstyle, tag)
from prism_reader import detect_format, read_prism          # noqa: E402


def _is_h(k, level):
    return tag(k) == "p" and pstyle(k).lower() == f"heading{level}"


def _title(p):
    return ptext(p).strip().lower()


def _set_cell(tc, text):
    ps = tc.findall(W + "p")
    for extra in ps[1:]:
        tc.remove(extra)
    p = ps[0]
    blank(p)
    p.append(mk_p(text)[-1])


def _fill_design_table(tbl, sizes, needs):
    rows = tbl.findall(W + "tr")
    head = ["".join(ptext(p) for p in tc.findall(W + "p")).lower() for tc in rows[0].findall(W + "tc")]
    try:
        gcol = next(i for i, h in enumerate(head) if "group size" in h or h.strip() == "n")
        tcol = next(i for i, h in enumerate(head) if "treatment" in h)
    except StopIteration:
        needs.append("Table 1: could not find 'Group Size'/'Treatment' columns - fill in actual group sizes by hand.")
        return
    names = list(sizes)
    if len(rows) - 1 != len(names):
        needs.append(f"Table 1 has {len(rows) - 1} groups but the Prism file has {len(names)} - "
                     "group sizes were NOT filled in.")
        return
    for r, name in zip(rows[1:], names):
        cells = r.findall(W + "tc")
        _set_cell(cells[gcol], str(sizes[name]))
        _set_cell(cells[tcol], name)
    needs.append("Table 1: group sizes and treatment names were taken from the Prism file in the same order as the "
                 "proposal's groups - check the order. Group size is the largest n over all Prism tables; "
                 "later endpoints may have fewer animals.")


def build(proposal, prism, out):
    if detect_format(prism) != "prism":
        raise SystemExit("build_report currently reads .prism files only (statistics layout of .pzfx differs).")
    d = Docx(proposal)
    body = d.body
    kids = list(body)
    sect = kids.pop() if tag(kids[-1]) == "sectPr" else None
    doc, stats, graphs = read_prism(prism)
    needs = []

    toc_i = next(i for i, k in enumerate(kids) if tag(k) == "p" and ptext(k).strip().upper() == "TABLE OF CONTENTS")
    first_h1 = next(i for i, k in enumerate(kids) if i > toc_i and _is_h(k, 1))
    cover, toc_old, rest = kids[:toc_i], kids[toc_i + 1:first_h1], kids[first_h1:]
    toc_styles = {pstyle(k).lower(): pstyle(k) for k in toc_old if tag(k) == "p"}
    h1 = pstyle(rest[0])
    h2 = next((pstyle(k) for k in rest if _is_h(k, 2)), "Heading2")
    bullet = next((pstyle(k) for k in kids if tag(k) == "p" and pstyle(k).lower().startswith("bullet1")), None)

    kept_breaks = []                       # paragraphs that carry a section break must survive deletion

    def drop(p):
        if tag(p) == "p" and has_sectpr(p):
            blank(p)
            kept_breaks.append(p)

    # ---- cover ----------------------------------------------------------------------------------------------
    study_id, title, new_cover, exton = None, None, [], None
    for p in cover:
        if tag(p) != "p":
            new_cover.append(p)
            continue
        t = ptext(p).strip()
        m = re.match(r"Project Quotation:\s*(.+)", t)
        if m:
            study_id = m.group(1).strip()
            drop(p)
        elif re.match(r"(Date of (Re-)?Issue|CONFIDENTIALITY NOTICE|This proposal and its contents)", t, re.I):
            drop(p)
        else:
            if t.lower().startswith("prepared for"):
                edit_text(p, lambda s: re.sub(r"^Prepared for\s*", "Sponsor:  ", re.sub(r"\s*\(.*?\)", "", s)))
            if title is None and t:
                title = t
            new_cover.append(p)
            if "exton" in t.lower():
                exton = p
    if study_id is None:
        needs.append("Study # could not be found in the proposal ('Project Quotation: ...') - fill in the cover.")
    head = [mk_p("Nonclinical Pharmacology STUDY REPORT:", bold=True),
            mk_p(study_id or "[Study # (proposal #)]", bold=True, hl=study_id is None)]
    ti = next((i for i, p in enumerate(new_cover) if tag(p) == "p" and ptext(p).strip() == title), 0)
    new_cover[ti:ti] = head
    rd = mk_p("Report Date: [xxxxx]", hl=True)
    needs.append("Cover: Report Date.")
    new_cover.insert(new_cover.index(exton) + 1 if exton in new_cover else len(new_cover), rd)
    for p in toc_old:
        drop(p)

    # ---- sections of the proposal ----------------------------------------------------------------------------
    sections = []
    for k in rest:
        if _is_h(k, 1) and ptext(k).strip():      # empty 'Heading 1' paragraphs are page-layout artefacts
            sections.append([k, []])
        else:
            sections[-1][1].append(k)

    sizes = R.group_sizes(doc)
    varies = R.size_ranges(doc)
    if varies:
        needs.append("Group sizes differ between Prism tables (" +
                     ", ".join(f"{k}: {lo}-{hi}" for k, (lo, hi) in list(varies.items())[:6]) +
                     "). The largest was used - confirm against the animal log.")
    abbrev, intro, procedures, references, other = [], None, None, None, []
    for head_p, els in sections:
        name = _title(head_p)
        if any(name.startswith(x) for x in R.DROP_H1):
            for e in els + [head_p]:
                drop(e)
        elif name.startswith("introduction"):
            intro = [head_p]
            mode = None
            for e in els:
                if _is_h(e, 2):
                    mode = "abbrev" if "abbreviation" in _title(e) else "background"
                    continue
                if mode == "abbrev" and tag(e) == "p" and ptext(e).strip():
                    abbrev.append(e)
                elif tag(e) == "p" and ptext(e).strip() and not R.PROPOSAL_ONLY.search(ptext(e)):
                    intro.append(e)
                else:
                    drop(e)
        elif name.startswith("experimental"):
            procedures = [head_p]
            mode = None
            for e in els:
                if _is_h(e, 2):
                    mode = _title(e)
                    if mode in R.DROP_H2:
                        drop(e)
                        continue
                    procedures.append(e)
                    continue
                if mode in R.DROP_H2:
                    drop(e)
                    continue
                procedures.append(_edit_procedure_element(e, sizes, needs, mode))
        elif name.startswith("reference"):
            references = [head_p] + els
        else:
            other += [head_p] + els
            needs.append(f"Unrecognised proposal section kept as-is: '{ptext(head_p).strip()}'.")

    if procedures is None:
        needs.append("No 'Experimental Procedures' section found in the proposal.")
        procedures = []
    # confirm statistical methods after Data Analysis; add deviations at the end
    methods = list(dict.fromkeys(R.method_text(a) for a in stats["analyses"] if a["analysis_class"] != "SURVIVAL"))
    if procedures:
        di = next((i for i, e in enumerate(procedures) if _is_h(e, 2) and "data analysis" in _title(e)), None)
        note = mk_p("[Confirm] Analyses saved in the Prism file: " + "; ".join(methods) +
                    ". Data expressed as mean ± [SEM or SD - confirm].", hl=True)
        if di is not None:
            j = di + 1
            while j < len(procedures) and not _is_h(procedures[j], 2) and not _is_h(procedures[j], 3):
                j += 1
            procedures.insert(j, note)
        else:
            procedures.append(note)
        needs.append("Data Analysis: confirm test names, and mean +/- SEM vs SD (OATH_02's proposal said SEM, its "
                     "report said SD).")
        procedures += [
            mk_p("Protocol Deviations", style=h2),
            mk_p("[Confirm] No protocol deviations occurred during the course of this study.", hl=True),
            mk_table([["Deviation", "Impact to Study"], ["No deviations occurred.", "N/A"]], size=20,
                     hl_cells={(1, 0), (1, 1)}),
        ]
        needs.append("Protocol deviations: only the lab can confirm.")

    # ---- figures, summary, raw data -----------------------------------------------------------------------------
    by_table = {}
    for a in stats["analyses"]:
        for s in a["source_tables"]:
            by_table.setdefault(s, a)
    chosen = graphs          # every graph; layouts are not a reliable "goes in report" signal (OATH_02: 8 figures)
    fig_info = []
    for n, g in enumerate(chosen, 1):
        a = by_table.get(g["table"])
        comps, sig = [], ""
        if a:
            for rt in a["result_tables"]:
                comps += R.parse_comparisons(rt["rows"])
            sig = R.significance_text(comps)
        fig_info.append(dict(n=n, title=g["title"], analysis=a, sig=sig,
                             method=R.method_text(a) if a else None))

    summary = [mk_p("Summary", style=h1)]
    obj = R.objective_sentence(title or "")
    summary.append(mk_p(obj or "This study report describes the effect of the test article… [objective]",
                        hl=obj is None))
    if sizes:
        summary.append(mk_p(f"The study includes {len(sizes)} groups:"))
        summary += [mk_p(f"Group {i}: {nm}") for i, nm in enumerate(sizes, 1)]
    summary.append(mk_p("The findings of this study are summarized below."))
    summary += [mk_p(f"{f['title']}: {f['sig']}", style=bullet) for f in fig_info if f["sig"]]
    summary.append(mk_p("[Scientist to review and rewrite the findings above.]", hl=True))
    needs.append("Summary and Conclusion: auto-drafted from the saved comparisons; a scientist must rewrite them.")

    results = [mk_p("Results", style=h1)]
    for f in fig_info:
        results.append(mk_p(f["title"], style=h2))
        results.append(mk_p(f'[Insert Figure {f["n"]} - Prism graph "{f["title"]}"]', hl=True))
        cap = f"Figure {f['n']}. {f['title']}. {f['sig']}"
        if f["method"]:
            cap += (f" Data is expressed as the mean ± [SEM/SD] and analyzed by {f['method']}. P-values are "
                    "provided in the corresponding statistical analysis table in the Raw Data section.")
        results.append(mk_p(cap))
        results.append(mk_p("[Scientist: add a description of the endpoint to the figure legend.]", hl=True))
    needs.append("Results: graphs are placeholders - export the chosen graphs from Prism and paste them in; "
                 f"{len(fig_info)} Prism graphs are listed in Prism order, delete the ones not needed.")

    conclusion = [mk_p("Conclusion", style=h1),
                  mk_p("[Insert one or two sentence summary of the effect of the test article in the model.]", hl=True)]

    raw = [mk_p("Raw Data", style=h1), mk_p(R.RAW_DATA), mk_p("Statistical Analysis Tables", style=h2)]
    for a in stats["analyses"]:
        fig = next((f for f in fig_info if f["analysis"] is a), None)
        raw.append(mk_p(f"Table for Figure {fig['n']}. {fig['title']}." if fig else a["name"] + ".", bold=True))
        for rt in a["result_tables"]:
            rows = [r for r in rt["rows"] if r]
            if rows:
                raw.append(mk_table(rows, header=False, size=14))
                raw.append(mk_p(""))

    storage = [mk_p("Storage of Data and Archiving of Materials", style=h1), mk_p(R.STORAGE)]
    signature = [mk_p("Signature Page", style=h1), mk_p(R.SIGNATURE),
                 mk_table([["[Project Manager signature]", "", "[Date]"],
                           ["[Project Manager name], Project Manager", "", "Date"],
                           ["Melior Discovery, Inc.", "", ""]], header=False, size=20,
                          hl_cells={(0, 0), (0, 2), (1, 0)})]
    needs.append("Signature Page / Statement of Compliance: Project Manager name, signature and date.")

    compliance = [mk_p("Statement of Compliance", style=h1, nonum=True)] + [mk_p(t) for t in R.COMPLIANCE] + [
        mk_table([["[Project Manager signature]", "", "[Study Report date of issue]"],
                  ["[Project Manager name]", "", "Date"], ["Melior Discovery, Inc.", "", ""]],
                 header=False, size=20, hl_cells={(0, 0), (0, 2), (1, 0)})]
    abbreviations = [mk_p("List of Abbreviations and Definition of Terms", style=h1, nonum=True)] + abbrev
    if not abbrev:
        abbreviations.append(mk_p("[Update as necessary]", hl=True))
    else:
        needs.append("Abbreviations: copied from the proposal - add/remove terms the report uses (e.g. ANOVA, SD).")

    # ---- assemble ---------------------------------------------------------------------------------------------
    parts = (new_cover + compliance + abbreviations + summary + (intro or []) + procedures + results + conclusion +
             (references or []) + other + raw + storage + signature)
    toc = _static_toc(parts, toc_styles, h1, h2)
    parts = parts[:len(new_cover) + len(compliance) + len(abbreviations)] + toc + \
        parts[len(new_cover) + len(compliance) + len(abbreviations):] + kept_breaks
    for e in list(body):
        body.remove(e)
    for e in parts:
        body.append(e)
    if sect is not None:
        body.append(sect)
    d.save(out)
    notes = Path(out).with_suffix(".needs_input.md")
    notes.write_text("# Needs input before this draft can be issued\n\n" + "\n".join(
        f"- {n}" for n in dict.fromkeys(needs)) + "\n\nEverything flagged in the document is highlighted yellow.\n",
        encoding="utf8")
    return dict(study_id=study_id, figures=len(fig_info), groups=dict(sizes), needs=len(set(needs)))


def _edit_procedure_element(e, sizes, needs, mode):
    if tag(e) == "tbl":
        if "group" in ptext(e.find(f".//{W}tr")).lower() and "treatment" in ptext(e.find(f".//{W}tr")).lower():
            _fill_design_table(e, sizes, needs)
        return e
    if tag(e) != "p":
        return e
    t = ptext(e)
    if re.match(r"\s*\*:?\s*more mice", t, re.I):
        return mk_p("")
    if _is_h(e, 3):
        edit_text(e, lambda s: re.sub(r"(Table \d+\.\s*)\S+_\S+\s+", r"\1", s))
        return e
    if mode and mode.startswith("design"):
        if re.match(r"\s*Number of animals per group", t):
            edit_text(e, lambda s: re.sub(r":.*", ": " + R.compress_sizes(list(sizes.values())), s, count=1))
        elif re.match(r"\s*Total number of animals", t):
            edit_text(e, lambda s: re.sub(r":.*", f": {sum(sizes.values())}", s, count=1))
    edit_text(e, R.to_past)
    edit_text(e, R.clean_animal_line)
    new = ptext(e)
    if R.CONFIRM_LINE.match(new) or R.PLACEHOLDER.search(new):
        highlight(e)
        needs.append(f"Confirm actual value: \"{new.strip()[:70]}\"")
    return e


def _static_toc(parts, toc_styles, h1, h2):
    out = [mk_p("Table of Contents", style=None, bold=True)]
    n1 = n2 = 0
    for p in parts:
        if tag(p) != "p" or pstyle(p) not in (h1, h2):
            continue
        txt = ptext(p).strip()
        if not txt:
            continue
        if pstyle(p) == h1:
            if p.find(f"{W}pPr/{W}numPr") is not None:
                out.append(mk_p(txt.upper(), style=toc_styles.get("toc1")))
                continue
            n1, n2 = n1 + 1, 0
            out.append(mk_p(f"{n1}   {txt.upper()}", style=toc_styles.get("toc1")))
        else:
            n2 += 1
            out.append(mk_p(f"{n1}.{n2}   {txt}", style=toc_styles.get("toc2")))
    out.append(mk_p("[Table of contents has no page numbers - rebuild it in Word.]", hl=True, italic=True))
    return out


def find_sets(folder):
    """Group files under folder by study name (e.g. 'oath_02'): proposal docx + prism."""
    sets = {}
    for f in Path(folder).rglob("*"):
        m = re.match(r"([A-Za-z0-9]+_\d+)", f.name)
        if not m or f.name.startswith("~$"):
            continue
        s = sets.setdefault(m.group(1).upper(), {})
        low = f.name.lower()
        if f.suffix.lower() == ".prism":
            s["prism"] = f
        elif f.suffix.lower() == ".docx":
            kind = "report" if re.search(r"report|draft", low) else "proposal"
            s.setdefault(kind, f)
    return sets


def main(argv):
    if len(argv) >= 3 and argv[0] == "--all":
        out_dir = Path(argv[2])
        out_dir.mkdir(parents=True, exist_ok=True)
        for key, s in sorted(find_sets(argv[1]).items()):
            if "proposal" in s and "prism" in s:
                print(key, build(s["proposal"], s["prism"], out_dir / f"{key}_draft_report.docx"))
            else:
                print(key, "skipped - need proposal + prism, found:", sorted(s))
        return
    if len(argv) < 2:
        raise SystemExit(__doc__)
    out = argv[2] if len(argv) > 2 else str(Path(argv[0]).with_name(Path(argv[0]).stem + "_draft_report.docx"))
    print(build(argv[0], argv[1], out))


if __name__ == "__main__":
    main(sys.argv[1:])
