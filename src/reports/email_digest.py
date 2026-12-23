"""Task 4.6: the weekly digest email. The email is the report; the Word file is the forwardable record.

Single column, inline styles only (no external CSS, images or scripts). AI text is HTML-escaped.
"""
from html import escape

from src.reports.content import BLUE
from src.reports.digest_content import build_digest

_FONT = "font-family:Arial,Helvetica,sans-serif;"


def _cell(text, color, tag="td", extra=""):
    bold = "font-weight:bold;" if color and color != BLUE or tag == "th" else ""
    colour = f"color:#{color};" if color else ""
    return (f'<{tag} style="padding:6px 6px;border-bottom:1px solid #e0e0e0;text-align:left;vertical-align:top;'
            f'font-size:13px;{colour}{bold}{extra}">{escape(text)}</{tag}>')


def _table_html(rows):
    out = ['<table role="presentation" width="100%" style="border-collapse:collapse;">']
    for r, row in enumerate(rows):
        out.append("<tr>" + "".join(_cell(t, c, "th" if r == 0 else "td") for t, c in row) + "</tr>")
    return "".join(out) + "</table>"


def build_email(stakeholder, card, narrative, brief_source="live"):
    """Return (subject, html, plain_text) with the same sections in the same order as the Word file."""
    c = build_digest(stakeholder, card, narrative, brief_source)
    subject = f"AtliQ weekly digest: {c['subtitle'].split(',')[0]}"

    parts = [f'<div style="font-size:12px;font-weight:bold;color:#{BLUE};">WEEKLY DIGEST</div>',
             f'<h1 style="font-size:20px;line-height:1.25;margin:4px 0 2px 0;color:#222222;">{escape(c["subtitle"])}</h1>']
    lines = [c["title"].upper(), c["subtitle"], ""]
    for heading, kind, data in c["sections"]:
        parts.append(f'<div style="font-size:14px;font-weight:bold;color:#{BLUE};margin:16px 0 6px 0;'
                     f'border-bottom:2px solid #{BLUE};padding-bottom:2px;">{heading}</div>')
        lines += [heading.upper(), "-" * len(heading)]
        if kind == "table":
            parts.append(_table_html(data))
            lines += [" | ".join(t for t, _ in row if t) for row in data[1:]]
        elif kind == "list":
            parts.append('<ul style="margin:0;padding-left:20px;">'
                         + "".join(f'<li style="margin-bottom:4px;">{escape(i)}</li>' for i in data) + "</ul>")
            lines += [f"- {i}" for i in data]
        else:
            parts.append(f'<p style="margin:0;">{escape(data)}</p>')
            lines.append(data)
        lines.append("")
    html = ('<!DOCTYPE html><html><body style="margin:0;padding:0;background:#f4f4f4;">'
            f'<div style="max-width:600px;margin:0 auto;padding:16px;background:#ffffff;{_FONT}font-size:15px;'
            f'line-height:1.4;color:#222222;">{"".join(parts)}</div></body></html>')
    return subject, html, "\n".join(lines).rstrip() + "\n"
