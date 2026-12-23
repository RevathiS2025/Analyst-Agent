"""Task 4.5: the one-page Word digest, attached to the email."""
from pathlib import Path

from docx import Document
from docx.shared import Cm, Pt, RGBColor

from src.config import ROOT
from src.reports.content import BLUE
from src.reports.digest_content import build_digest
from src.reports.docx_escalation import safe

OUT_DIR = ROOT / "digests"


def file_name(stakeholder, monday, sunday):
    return f"{safe(stakeholder['name']).lower()}_{monday}_to_{sunday}.docx"


def _run(paragraph, text, color=None, bold=False, size=None):
    run = paragraph.add_run(text)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    if size:
        run.font.size = Pt(size)


def write_digest(stakeholder, card, narrative, brief_source="live", out_dir=None):
    """Write the digest and return its path. The path always stays inside out_dir."""
    out_dir = Path(out_dir or OUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    c = build_digest(stakeholder, card, narrative, brief_source)

    doc = Document()
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = Cm(1.3)
    section.left_margin = section.right_margin = Cm(1.6)
    normal = doc.styles["Normal"]
    normal.font.size = Pt(9.5)
    normal.paragraph_format.space_after = Pt(2)

    _run(doc.add_paragraph(), c["title"], BLUE, bold=True, size=15)
    _run(doc.add_paragraph(), c["subtitle"], None, size=9.5)

    for heading, kind, data in c["sections"]:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(5)
        _run(p, heading, BLUE, bold=True, size=10.5)
        if kind == "table":
            table = doc.add_table(rows=0, cols=len(data[0]))
            table.style = "Table Grid"
            for r, row in enumerate(data):
                cells = table.add_row().cells
                for cell, (text, color) in zip(cells, row):
                    cell.paragraphs[0].paragraph_format.space_after = Pt(0)
                    _run(cell.paragraphs[0], text, color, bold=bool(r == 0 or color and color != BLUE), size=8.5)
        elif kind == "list":
            for item in data:
                doc.add_paragraph(item, style="List Bullet")
        else:
            doc.add_paragraph(data)

    path = (out_dir / file_name(stakeholder, card["monday"], card["sunday"])).resolve()
    if out_dir.resolve() not in path.parents:
        raise ValueError(f"Refusing to write outside {out_dir}: {path}")
    doc.save(path)
    return path
