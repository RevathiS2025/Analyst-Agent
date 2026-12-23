"""Task 3.4: the half-page Word file attached to an escalation email."""
import re
from pathlib import Path

from docx import Document
from docx.shared import Cm, Pt, RGBColor

from src.config import ROOT
from src.reports.content import BLUE, SECTIONS, build_content

OUT_DIR = ROOT / "escalations"


def safe(part):
    """One file-name piece: letters, digits, dot, dash, underscore only. No slashes, no '..'."""
    return re.sub(r"\.{2,}", ".", re.sub(r"[^A-Za-z0-9._-]+", "_", str(part))).strip("._") or "x"


def file_name(incident):
    parts = [incident["market"], incident["channel"]]
    if incident["kind"] == "customer":
        parts.append(incident["customers"][0])
    parts.append(incident["date"].isoformat())
    return "_".join(safe(p) for p in parts) + ".docx"


def _run(paragraph, text, color=None, bold=False, size=None):
    run = paragraph.add_run(text)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    if size:
        run.font.size = Pt(size)
    return run


def _heading(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(6), Pt(2)
    _run(p, text, BLUE, bold=True, size=11)


def _table(doc, rows):
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for label, value, *color in rows:
        cells = table.add_row().cells
        _run(cells[0].paragraphs[0], label, BLUE, bold=True)
        _run(cells[1].paragraphs[0], value, color[0] if color else None, bold=bool(color and color[0] != BLUE))
    return table


def write_escalation(incident, analysis, out_dir=None):
    """Write the report and return its path. The path always stays inside out_dir."""
    out_dir = Path(out_dir or OUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    c = build_content(incident, analysis)

    doc = Document()
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = Cm(1.5)
    section.left_margin = section.right_margin = Cm(1.8)
    doc.styles["Normal"].font.size = Pt(10)
    doc.styles["Normal"].paragraph_format.space_after = Pt(2)

    p = doc.add_paragraph()
    _run(p, "Escalation Incident Report", BLUE, bold=True, size=16)
    doc.add_paragraph(c["headline"]).runs[0].bold = True

    values = dict(zip(SECTIONS, [c["summary"], c["scorecard"], None, c["evidence"], None]))
    for name in SECTIONS:
        _heading(doc, name)
        if name == "Root cause":
            text, color = c["cause"]
            _run(doc.add_paragraph(), text, color)
        elif name == "Next steps":
            for step in c["steps"]:
                doc.add_paragraph(step, style="List Bullet")
        else:
            _table(doc, values[name])

    path = (out_dir / file_name(incident)).resolve()
    if out_dir.resolve() not in path.parents:
        raise ValueError(f"Refusing to write outside {out_dir}: {path}")
    doc.save(path)
    return path
