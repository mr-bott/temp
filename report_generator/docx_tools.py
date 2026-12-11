"""Tiny stdlib .docx editor: open a proposal, edit paragraphs/tables, save. No python-docx needed."""
import io
import re
import xml.etree.ElementTree as ET
import zipfile

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % W_NS
XMLSPACE = "{http://www.w3.org/XML/1998/namespace}space"


class Docx:
    def __init__(self, path):
        self.zin = zipfile.ZipFile(path)
        raw = self.zin.read("word/document.xml")
        text = raw.decode("utf8")
        self.root_tag = re.search(r"<w:document[^>]*>", text).group(0)
        for _, (prefix, uri) in ET.iterparse(io.BytesIO(raw), events=("start-ns",)):
            ET.register_namespace(prefix, uri)
        self.root = ET.fromstring(raw)
        self.body = self.root.find(W + "body")

    def save(self, out):
        xml = ET.tostring(self.root, encoding="unicode")
        # ElementTree drops unused xmlns/mc:Ignorable declarations; restore the original root tag.
        def root(m):
            # keep original declarations + any extra prefixes (nsN) ElementTree invented for body-local namespaces
            extra = [d for d in re.findall(r'xmlns:\w+="[^"]*"', m.group(0)) if d.split("=")[0] + "=" not in self.root_tag]
            return self.root_tag[:-1] + (" " + " ".join(extra) if extra else "") + ">"
        xml = re.sub(r"<w:document[^>]*>", root, xml, count=1)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for item in self.zin.infolist():
                data = self.zin.read(item.filename)
                if item.filename == "word/document.xml":
                    data = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + xml).encode("utf8")
                z.writestr(item, data)


def tag(e):
    return e.tag.split("}")[1]


def ptext(p):
    return "".join(t.text or "" for t in p.iter(W + "t"))


def pstyle(p):
    e = p.find(f"{W}pPr/{W}pStyle")
    return e.get(W + "val") if e is not None else ""


def has_sectpr(p):
    return p.find(f"{W}pPr/{W}sectPr") is not None


def _runs(p):
    return [r for r in p.iter(W + "r") if r.find(W + "t") is not None]


def _set_run(r, txt):
    ts = r.findall(W + "t")
    ts[0].text = txt
    ts[0].set(XMLSPACE, "preserve")
    for t in ts[1:]:
        r.remove(t)


def _run_text(r):
    return "".join(t.text or "" for t in r.findall(W + "t"))


def edit_text(p, fn):
    """Apply fn(str)->str to the paragraph text, keeping run formatting when the change stays inside runs."""
    runs = _runs(p)
    if not runs:
        return False
    old = [_run_text(r) for r in runs]
    joined = "".join(old)
    new = fn(joined)
    if new == joined:
        return False
    per = [fn(x) for x in old]
    if "".join(per) == new:
        for r, t in zip(runs, per):
            _set_run(r, t)
    else:
        _set_run(runs[0], new)
        for r in runs[1:]:
            _set_run(r, "")
    return True


def highlight(p):
    for r in p.iter(W + "r"):
        rpr = r.find(W + "rPr")
        if rpr is None:
            rpr = ET.Element(W + "rPr")
            r.insert(0, rpr)
        if rpr.find(W + "highlight") is None:
            h = ET.SubElement(rpr, W + "highlight")
            h.set(W + "val", "yellow")


def blank(p):
    """Remove content of a paragraph but keep its pPr (it may hold a section break)."""
    for c in list(p):
        if tag(c) != "pPr":
            p.remove(c)


def mk_p(text, style=None, bold=False, italic=False, hl=False, nonum=False, size=None):
    p = ET.Element(W + "p")
    if style or nonum:
        ppr = ET.SubElement(p, W + "pPr")
        if style:
            ET.SubElement(ppr, W + "pStyle").set(W + "val", style)
        if nonum:
            npr = ET.SubElement(ppr, W + "numPr")
            ET.SubElement(npr, W + "ilvl").set(W + "val", "0")
            ET.SubElement(npr, W + "numId").set(W + "val", "0")
    r = ET.SubElement(p, W + "r")
    rpr = ET.SubElement(r, W + "rPr")
    if bold:
        ET.SubElement(rpr, W + "b")
    if italic:
        ET.SubElement(rpr, W + "i")
    if size:
        ET.SubElement(rpr, W + "sz").set(W + "val", str(size))
    if hl:
        ET.SubElement(rpr, W + "highlight").set(W + "val", "yellow")
    if not len(rpr):
        r.remove(rpr)
    t = ET.SubElement(r, W + "t")
    t.text = text
    t.set(XMLSPACE, "preserve")
    return p


def mk_table(rows, header=True, size=16, hl_cells=()):
    """rows: list of lists of str. Ragged rows are padded. hl_cells: set of (row, col) to highlight."""
    width = max((len(r) for r in rows), default=1)
    tbl = ET.Element(W + "tbl")
    pr = ET.SubElement(tbl, W + "tblPr")
    ET.SubElement(pr, W + "tblW").attrib.update({W + "w": "0", W + "type": "auto"})
    borders = ET.SubElement(pr, W + "tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        ET.SubElement(borders, W + side).attrib.update(
            {W + "val": "single", W + "sz": "4", W + "space": "0", W + "color": "808080"})
    grid = ET.SubElement(tbl, W + "tblGrid")
    for _ in range(width):
        ET.SubElement(grid, W + "gridCol").set(W + "w", str(9000 // width))
    for i, row in enumerate(rows):
        tr = ET.SubElement(tbl, W + "tr")
        for j in range(width):
            tc = ET.SubElement(tr, W + "tc")
            ET.SubElement(ET.SubElement(tc, W + "tcPr"), W + "tcW").attrib.update(
                {W + "w": str(9000 // width), W + "type": "dxa"})
            tc.append(mk_p(row[j] if j < len(row) else "", bold=header and i == 0,
                           hl=(i, j) in hl_cells, size=size))
    return tbl
