"""What a weekly digest says. The Word file and the email both render this, so they match, in this order:
scorecard, headline, insights, causes, actions, decision needed, analysis status.

Code decides every number, colour and label. The AI only supplies the words and the "needs attention" flags.
"""
from src.reports.content import BLUE, RED

GREEN = "2E7D32"  # better than last week, or above target
SECTION_ORDER = ["Scorecard", "Headline", "Insights", "Causes", "Actions", "Decision needed", "Analysis status"]


def money(x):
    x = float(x)
    return f"{'-' if x < 0 else ''}${abs(x) / 1e6:.1f}M" if abs(x) >= 1e6 else f"{'-' if x < 0 else ''}${abs(x):,.0f}"


def signed_money(x):
    return ("+" if float(x) >= 0 else "") + money(x)


def pct(x):
    return "n/a" if x is None else f"{x:+.1f}%"


def points(x):
    return "n/a" if x is None else f"{x:+.1f} pts"


def week_label(monday, sunday):
    return f"{monday:%d %b} to {sunday:%d %b %Y}"


def _status(flagged, better, label_better="Better than last week"):
    """Red 'Needs attention' wins; green only when better. Colour is never the only signal: the text and the sign stay."""
    if flagged:
        return ("Needs attention", RED)
    return (label_better, GREEN) if better else ("Not flagged", BLUE)


def scorecard_rows(card, attention):
    n, m, d, u, i = card["net_sales"], card["gm_pct"], card["gm_dollars"], card["units"], card["impact"]
    flag = lambda key: key in attention
    up = lambda v: v is not None and v > 0

    def row(label, value, last, change, key, better):
        text, color = _status(flag(key), better)
        return [(label, BLUE), (value, None), (last, None), (change, color if flag(key) or better else None), (text, color)]

    if up(n["vs_target_pct"]):
        target_text, target_color = "Above target", GREEN
    elif flag("net_sales"):
        target_text, target_color = "Needs attention", RED
    else:
        target_text, target_color = "Below target", BLUE
    weekly, monthly = i["weekly_margin_change"], i["monthly_if_continues"]
    money_text, money_color = _status(flag("gm_dollars"), weekly > 0, "Better than last week")
    return [
        row("Net sales", money(n["value"]), money(n["last"]), pct(n["change_pct"]), "net_sales", up(n["change_pct"])),
        [("Net sales target", BLUE), (money(n["target"]), None), ("", None), (pct(n["vs_target_pct"]), target_color), (target_text, target_color)],
        row("Gross margin %", f"{m['value']:.1f}%", f"{m['last']:.1f}%", points(m["change_pts"]), "gm_pct", m["change_pts"] > 0.05),
        row("Gross margin $", money(d["value"]), money(d["last"]), pct(d["change_pct"]), "gm_dollars", up(d["change_pct"])),
        row("Units sold", f"{u['value']:,.0f}", f"{u['last']:,.0f}", pct(u["change_pct"]), "units", up(u["change_pct"])),
        [("Money impact", BLUE), (f"{signed_money(weekly)} margin this week", None), ("", None),
         (f"{signed_money(monthly)} a month if this continues", money_color if flag("gm_dollars") or weekly > 0 else None),
         (money_text, money_color)],
    ]


def factual_headline(card):
    n = card["net_sales"]
    return (f"Net sales {money(n['value'])}, {pct(n['change_pct'])} on last week and {pct(n['vs_target_pct'])} against target.")


def build_digest(stakeholder, card, narrative, brief_source):
    """Everything a digest shows: {"title", "subtitle", "sections": [(heading, kind, data)]}.
    kind is "table" (data = header + rows of (text, colour)), "text" or "list"."""
    complete = narrative.get("complete", False)
    attention = narrative.get("attention", []) if complete else []
    header = [(h, BLUE) for h in ("Metric", "This week", "Last week", "Change", "Status")]
    sections = [("Scorecard", "table", [header] + scorecard_rows(card, attention)),
                ("Headline", "text", narrative["headline"] if complete else factual_headline(card))]
    if complete:
        sections += [(h, "list", narrative[k]) for h, k in (("Insights", "insights"), ("Causes", "causes"), ("Actions", "actions"))
                     if narrative[k]]
        sections.append(("Decision needed", "text", narrative["decision"]))
    notes = []
    if not complete:
        notes.append("Personalized analysis incomplete. The scorecard above is calculated by code and is correct, "
                     "but the story for this brief could not be written.")
    if brief_source == "cache":
        notes.append("Written from the last saved copy of the brief, because the Google Doc could not be read today.")
    if notes:
        sections.append(("Analysis status", "text", " ".join(notes)))
    return {"title": "Weekly digest", "subtitle": f"{week_label(card['monday'], card['sunday'])}, for {stakeholder['name']}",
            "sections": sections}
