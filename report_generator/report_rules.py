"""Rules observed in Melior's proposal -> study report conversions (OATH_02, OATH_03, TTX_24 + the template).

Everything here is pure text logic so it can be unit-tested without Word files.
"""
import re
from collections import OrderedDict

# ---- boilerplate that is identical in every report (template + reports) --------------------------------------------
COMPLIANCE = [
    "Study was not conducted to GLP. No claim of compliance is made.",
    "I, the undersigned, hereby declare that the work described in this report was performed under my supervision, "
    "as Study Director. The objectives laid down in the study protocol were achieved. All data presented in this "
    "study report have been checked for accuracy and completeness.",
    "Nothing occurred to adversely affect the quality or integrity of the study and I consider the data generated "
    "to be valid.",
    "The report provides a true and accurate record of the study phase and the data generated.",
]
RAW_DATA = "Original Data on file with Study Sponsor and in Melior archives."
STORAGE = ("On completion of the study and the signed final report, raw data, electronic data and final study report "
           "generated during the course of the study at Melior were transferred to the Sponsor.")
SIGNATURE = ("This report has been reviewed by qualified personnel to assure that all results and calculations "
             "contained herein accurately reflect the raw data.")

# proposal H1 sections removed from a report (template: red/strikethrough)
DROP_H1 = ("study deliverables", "terms and conditions", "appendix")
DROP_H2 = ("general operational terms",)
# intro paragraphs that only make sense in a proposal
PROPOSAL_ONLY = re.compile(r"proposal|quotation|re-?issue|revised|requested|discussions? between", re.I)

# ---- tense: "will be performed" -> "was performed" ------------------------------------------------------------------
_IRREG = {"take": "took", "give": "gave", "make": "made", "run": "ran", "have": "had", "do": "did", "go": "went",
          "keep": "kept", "begin": "began", "see": "saw", "write": "wrote", "hold": "held", "send": "sent",
          "weigh": "weighed", "stop": "stopped", "plan": "planned", "drop": "dropped", "set": "set", "put": "put",
          "cut": "cut", "read": "read", "get": "got", "find": "found", "provide": "provided"}
_PLURAL_SUBJ = {"mice", "animals", "rats", "samples", "groups", "lungs", "tissues", "kidneys", "livers", "diets",
                "animals,", "they", "all", "both", "data"}


def _past(v):
    lv = v.lower()
    if lv in _IRREG:
        out = _IRREG[lv]
    elif lv.endswith("e"):
        out = lv + "d"
    elif re.search(r"[^aeiou]y$", lv):
        out = lv[:-1] + "ied"
    else:
        out = lv + "ed"
    return out.capitalize() if v[0].isupper() else out


def _be(subject):
    s = (subject or "").lower()
    plural = s in _PLURAL_SUBJ or (s.endswith("s") and not s.endswith(("ss", "us", "is")))
    return "were" if plural else "was"


def to_past(text):
    """Future ('will ...') -> past tense. Heuristic; the draft is highlighted for human review elsewhere."""
    text = re.sub(r"(\b[\w/-]+)(\s+)will( not)? be\b",
                  lambda m: f"{m.group(1)}{m.group(2)}{_be(m.group(1))}{' not' if m.group(3) else ''}", text)
    text = re.sub(r"\bwill( not)? be\b", lambda m: "was" + (" not" if m.group(1) else ""), text)
    text = re.sub(r"\bwill not (\w+)", r"did not \1", text)
    return re.sub(r"\bwill (\w+)", lambda m: _past(m.group(1)), text)


def clean_animal_line(text):
    text = re.sub(r"\s*(or equivalent (provider|vendor))", "", text)
    text = re.sub(r"No more than (\d+ \w+) per cage depending on size", r"\1 per cage", text)
    return text


PLACEHOLDER = re.compile(r"\bTBD\b|to be provided|to be determined|\bxx+\b|\[.*?\]", re.I)
CONFIRM_LINE = re.compile(r"^\s*(Age or weight|Acclimation|Not less than)", re.I)


# ---- group sizes ---------------------------------------------------------------------------------------------------
def group_sizes(doc):
    """name -> largest n over every table (baseline tables hold all animals), in first-seen order."""
    sizes, names = OrderedDict(), {}
    for t in doc["tables"]:
        for g in t["groups"]:
            m = re.match(r"\s*(\d+)\s*[-.]", g["name"])     # '2- Saline / X' spelled differently per table
            key = m.group(1) if m else g["name"]
            names.setdefault(key, g["name"])
            sizes[key] = max(sizes.get(key, 0), g["n"])
    return OrderedDict((names[k], n) for k, n in sizes.items())


def size_ranges(doc):
    """Groups whose n differs between Prism tables -> {name: (min, max)} (endpoint drop-outs or extra animals)."""
    seen = {}
    for t in doc["tables"]:
        for g in t["groups"]:
            m = re.match(r"\s*(\d+)\s*[-.]", g["name"])
            seen.setdefault(m.group(1) if m else g["name"], []).append(g["n"])
    return {k: (min(v), max(v)) for k, v in seen.items() if min(v) != max(v)}


def compress_sizes(sizes):
    """[12, 20, 20] -> '12 (Group 1); 20 (Groups 2-3)'."""
    out, i = [], 0
    while i < len(sizes):
        j = i
        while j + 1 < len(sizes) and sizes[j + 1] == sizes[i]:
            j += 1
        out.append(f"{sizes[i]} (Group {i + 1})" if i == j else f"{sizes[i]} (Groups {i + 1}–{j + 1})")
        i = j + 1
    return "; ".join(out)


# ---- statistics -> sentences -------------------------------------------------------------------------------------
def parse_comparisons(rows):
    """Prism 'Multiple comparisons' text rows -> [{label, pair, diff, summary, p}]."""
    out, hdr, label = [], None, None
    for r in rows:
        if not r:
            continue
        low = [c.lower() for c in r]
        if low[0] == "test details":
            hdr = None                      # second block repeats the pairs with n/means; skip it
            continue
        if "summary" in low and "comparisons test" in low[0]:
            hdr, label = r, None
            continue
        if hdr is None:
            continue
        if len(r) == 1:
            label = r[0]
        elif " vs. " in r[0]:
            try:
                diff = float(r[1])
            except ValueError:
                diff = None
            pcol = hdr.index("Adjusted P Value") if "Adjusted P Value" in hdr else len(hdr) - 1
            out.append(dict(label=label, pair=r[0], diff=diff, summary=r[hdr.index("Summary")], p=r[pcol]))
    return out


def comparison_test(rows):
    for r in rows:
        if r and "comparisons test" in r[0].lower():
            return r[0].replace(" multiple comparisons test", "").replace(" test", "")
    return None


def significance_text(comps):
    by_pair = OrderedDict()
    for c in comps:
        by_pair.setdefault(c["pair"], []).append(c)
    parts = []
    for pair, cs in by_pair.items():
        ref, grp = pair.split(" vs. ", 1)            # Prism lists control first: diff = ref - grp
        sig = [c for c in cs if c["summary"] not in ("ns", "")]
        if not sig:
            parts.append(f"No significant difference was observed between {grp} and {ref}.")
            continue
        signs = {c["diff"] < 0 for c in sig if c["diff"] is not None}
        word = "higher" if signs == {True} else "lower" if signs == {False} else "different"
        labels = [f"Day {c['label']}" if re.fullmatch(r"-?\d+", c["label"] or "") else c["label"]
                  for c in sig if c["label"]]
        when = f" on {', '.join(labels)}" if labels else ""
        parts.append(f"{grp} was significantly {word} than {ref}{when}.")
    return " ".join(parts)


ANALYSIS_NAMES = {"TWO_WAY_ANOVA": "2-way ANOVA", "ONE_WAY_ANOVA": "ordinary one-way ANOVA"}


def method_text(analysis):
    base = ANALYSIS_NAMES.get(analysis["analysis_class"], analysis["name"])
    test = next((comparison_test(t["rows"]) for t in analysis["result_tables"] if comparison_test(t["rows"])), None)
    return f"{base} with {test} multiple comparisons" if test else base


def objective_sentence(title):
    m = re.match(r"Evaluation of the Effect of (.+)", title, re.I)
    if m:
        return f"This study report describes the effect of {m.group(1)}."
    return None
