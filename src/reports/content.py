"""What an escalation report says. The Word file and the email both render this, so they match.

Code decides every number, colour and label here. The AI only supplies the cause text.
"""
RED = "D32F2F"   # drop alert, or needs attention
BLUE = "1976D2"  # neutral information, labels, headings
SECTIONS = ["Incident summary", "Scorecard", "Root cause", "Evidence", "Next steps"]  # fixed order


def money(x):
    return f"${float(x):,.0f}"


def level_text(day):
    return f"Day {day}" if isinstance(day, int) else "Unconfirmed"


def severity(incident):
    return "High" if incident["kind"] in ("combined", "customer") or incident["drop_pct"] >= 50 else "Medium"


def headline(incident):
    d = incident["date"]
    when = f"{d:%a %d %b %Y}"
    names = ", ".join(incident["customers"])
    if incident["kind"] == "customer":
        return f"{names} placed no orders on {when}"
    text = f"{incident['market']} / {incident['channel']} net sales down {incident['drop_pct']:.0f}% on {when}"
    return text + (f". No orders from {names}" if names else "")


def _cause(analysis):
    if not analysis.get("complete"):
        return ("Analysis incomplete. The numbers above are correct, but the cause was not established.", BLUE)
    cause = analysis["likely_cause"]
    if analysis["evidence"] == "none":
        return ("The cause could not be determined from the data.", BLUE)
    if analysis["evidence"] == "partial":
        return (f"Partial evidence, not proven: {cause}", BLUE)
    return (cause, BLUE)


def build_content(incident, analysis):
    """Everything a report shows, as plain data. analysis may be None (treated as incomplete)."""
    analysis = analysis or {"complete": False}
    day, owner, cc = incident.get("escalation_day"), incident["owner"], incident.get("cc", [])
    if cc:
        copied = ", ".join(f"{o['name']} ({o['role']})" for o in cc)
    else:
        copied = "Nobody yet (copied from day 2)" if day == 1 else "Nobody (no one above this owner)"
    level = level_text(day) + ("" if isinstance(day, int) else " (could not be confirmed from the records)")

    evidence = []
    if incident["customers"]:
        evidence.append(("No orders from", ", ".join(incident["customers"])))
    if analysis.get("complete"):
        evidence += [("What the data shows", analysis["evidence_summary"]),
                     ("Customers", analysis["customer_impact"]), ("Products", analysis["product_impact"])]
    else:
        evidence.append(("Status", "Analysis incomplete"))

    steps = []
    if incident["customers"]:
        steps.append(f"Contact {', '.join(incident['customers'])} today and confirm why orders stopped.")
    steps.append("Review the customer and product changes above with your team.")
    if cc:
        steps.append(f"{', '.join(o['name'] for o in cc)} has been copied because this issue is on {level_text(day)}.")

    cause_text, cause_color = _cause(analysis)
    high = severity(incident) == "High"
    return {
        "headline": headline(incident),
        "level": level_text(day),
        "summary": [("Severity", severity(incident), RED if high else BLUE), ("Escalation level", level, BLUE),
                    ("Owner", f"{owner['name']} ({owner['role']})", BLUE), ("Copied", copied, BLUE)],
        "scorecard": [("Normal day", money(incident["baseline_net_sales"]), BLUE),
                      ("Actual", money(incident["actual_net_sales"]), BLUE),
                      ("Change", f"-{incident['drop_pct']:.1f}% (Needs attention)", RED),
                      ("Impact", f"-{money(incident['drop_dollars'])} (Needs attention)", RED)],
        "cause": (cause_text, cause_color),
        "evidence": evidence,
        "steps": steps,
    }
