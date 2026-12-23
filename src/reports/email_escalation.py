"""Task 3.5: the escalation email. The email is the report; the Word file is the forwardable record.

Single column, inline styles only (no external CSS, images or scripts). AI text is HTML-escaped.
"""
from html import escape

from src.reports.content import BLUE, RED, SECTIONS, build_content

_FONT = "font-family:Arial,Helvetica,sans-serif;"


def _span(text, color):
    bold = "font-weight:bold;" if color == RED else ""
    return f'<span style="color:#{color};{bold}">{escape(text)}</span>'


def _rows(rows):
    out = ['<table role="presentation" width="100%" style="border-collapse:collapse;">']
    for label, value, *color in rows:
        value_html = _span(value, color[0]) if color else escape(value)
        out.append(f'<tr><td style="padding:6px 8px 6px 0;vertical-align:top;width:38%;color:#{BLUE};'
                   f'font-weight:bold;border-bottom:1px solid #e6e6e6;">{escape(label)}</td>'
                   f'<td style="padding:6px 0;vertical-align:top;border-bottom:1px solid #e6e6e6;">{value_html}</td></tr>')
    return "".join(out) + "</table>"


def build_email(incident, analysis):
    """Return (subject, html, plain_text) with the same sections in the same order as the Word file."""
    c = build_content(incident, analysis)
    subject = (f"[{c['level']}] {incident['market']} / {incident['channel']}: sales down "
               f"{incident['drop_pct']:.0f}% on {incident['date']}")

    cause_text, cause_color = c["cause"]
    bodies = {
        "Incident summary": _rows(c["summary"]),
        "Scorecard": _rows(c["scorecard"]),
        "Root cause": f'<p style="margin:0;">{_span(cause_text, cause_color)}</p>',
        "Evidence": _rows(c["evidence"]),
        "Next steps": '<ul style="margin:0;padding-left:20px;">'
                      + "".join(f'<li style="margin-bottom:4px;">{escape(s)}</li>' for s in c["steps"]) + "</ul>",
    }
    parts = [f'<div style="font-size:12px;font-weight:bold;color:#{BLUE};">ESCALATION &middot; {escape(c["level"].upper())}</div>',
             f'<h1 style="font-size:20px;line-height:1.25;margin:4px 0 8px 0;color:#222222;">{escape(c["headline"])}</h1>']
    for name in SECTIONS:
        parts.append(f'<div style="font-size:14px;font-weight:bold;color:#{BLUE};margin:16px 0 6px 0;'
                     f'border-bottom:2px solid #{BLUE};padding-bottom:2px;">{name}</div>{bodies[name]}')
    html = ('<!DOCTYPE html><html><body style="margin:0;padding:0;background:#f4f4f4;">'
            f'<div style="max-width:600px;margin:0 auto;padding:16px;background:#ffffff;{_FONT}font-size:15px;'
            f'line-height:1.4;color:#222222;">{"".join(parts)}</div></body></html>')

    lines = [f"ESCALATION - {c['level'].upper()}", c["headline"], ""]
    for name in SECTIONS:
        lines += [name.upper(), "-" * len(name)]
        if name == "Root cause":
            lines.append(cause_text)
        elif name == "Next steps":
            lines += [f"- {s}" for s in c["steps"]]
        else:
            lines += [f"{label}: {value}" for label, value, *_ in {"Incident summary": c["summary"],
                                                                    "Scorecard": c["scorecard"],
                                                                    "Evidence": c["evidence"]}[name]]
        lines.append("")
    return subject, html, "\n".join(lines).rstrip() + "\n"
