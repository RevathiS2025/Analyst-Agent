"""Task 4.4: the AI writes one stakeholder's digest story from the finished numbers and their private brief.

The AI never calculates the scorecard, never sets a target and never chooses a colour. It may run read-only
SQL on v_sales_daily to find causes, within 10 steps.
"""
import json

from src.ai.investigator import RUN_SQL_TOOL, dictionary_text
from src.ai.loop import run_loop
from src.ai.sql_tool import execute_tool
from src.db.connection import DbError

MAX_STEPS = 10
MIN_BRIEF_WORDS = 30  # a shorter brief cannot set any priorities
METRICS = ["net_sales", "gm_pct", "gm_dollars", "units"]
LISTS = {"insights": (3, 20), "causes": (3, 25), "actions": (2, 45)}  # (max items, max words each)
HEADLINE_WORDS, DECISION_WORDS = 20, 30


def _list_schema(description):
    return {"type": "array", "items": {"type": "string"}, "description": description}


SUBMIT_TOOL = {"type": "function", "function": {
    "name": "submit_digest",
    "description": "Hand in the finished digest story. This ends the work.",
    "parameters": {"type": "object", "properties": {
        "brief_usable": {"type": "boolean", "description": "false if the brief is vague, contradictory or unusable"},
        "headline": {"type": "string", "description": "One sentence, max 20 words, with the money impact"},
        "insights": _list_schema("Max 3, each max 20 words, new facts only"),
        "causes": _list_schema("Max 3, each max 25 words, each with a number and how much it explains"),
        "actions": _list_schema("Max 2, each max 45 words: what, owner role, deadline day, effect, trade-off"),
        "decision": {"type": "string", "description": "One line, max 30 words, or 'No decision needed this week.'"},
        "attention": {"type": "array", "items": {"type": "string", "enum": METRICS},
                      "description": "Scorecard numbers that need attention according to the brief"}},
        "required": ["brief_usable", "headline", "insights", "causes", "actions", "decision", "attention"]}}}
TOOLS = [RUN_SQL_TOOL, SUBMIT_TOOL]


def incomplete(reason, steps):
    return {"complete": False, "reason": reason, "steps": steps, "headline": "", "insights": [], "causes": [],
            "actions": [], "decision": "", "attention": []}


def validate(args):
    """Problems with the AI's digest (empty list = fine). An unusable brief needs nothing else."""
    if not isinstance(args.get("brief_usable"), bool):
        return ["brief_usable must be true or false"]
    if not args["brief_usable"]:
        return []
    problems = []
    words = len(str(args.get("headline", "")).split())
    if not 1 <= words <= HEADLINE_WORDS:
        problems.append(f"headline has {words} words; it needs 1 to {HEADLINE_WORDS}")
    decision = len(str(args.get("decision", "")).split())
    if not 1 <= decision <= DECISION_WORDS:
        problems.append(f"decision has {decision} words; it needs 1 to {DECISION_WORDS}")
    for field, (most, limit) in LISTS.items():
        items = args.get(field)
        if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
            problems.append(f"{field} must be a list of strings")
            continue
        if len(items) > most:
            problems.append(f"{field} has {len(items)} items; the limit is {most}")
        problems += [f"a {field[:-1]} has {len(i.split())} words; the limit is {limit}" for i in items if len(i.split()) > limit]
    if not isinstance(args.get("attention"), list) or any(a not in METRICS for a in args["attention"]):
        problems.append("attention must be a list of: " + ", ".join(METRICS))
    return problems


def _round(v, places):
    return v if v is None or places is None else round(v, places)


def _table(rows, columns):
    return {"columns": [c for c, _ in columns],
            "rows": [[_round(r.get(c), places) for c, places in columns] for r in rows]}


MOVER_PCT = 10  # a region or category that moves more than this is pointed out to the AI by code


def movers(card):
    """Regions (net sales) and categories (units) that moved more than 10% either way, worked out by code so
    the AI cannot overlook one hidden inside a calm company total."""
    big = lambda v: v is not None and abs(v) > MOVER_PCT
    return {"regions_net_sales_moved_over_10pct": [{"region": r["region"], "change_pct": round(r["net_sales_change_pct"], 1)}
                                                   for r in card["regions"] if big(r["net_sales_change_pct"])],
            "categories_units_moved_over_10pct": [{"category": k["category"], "change_pct": round(k["units_change_pct"], 1)}
                                                  for k in card["categories"] if big(k["units_change_pct"])]}


def scorecard_for_ai(card):
    """The finished numbers, rounded and kept short so the prompt stays small."""
    n, m, d, u, i = card["net_sales"], card["gm_pct"], card["gm_dollars"], card["units"], card["impact"]
    return {**movers(card),
        "week": f"{card['monday']} to {card['sunday']}",
        "net_sales": {"value": round(n["value"]), "last_week": round(n["last"]), "change_pct": _round(n["change_pct"], 1),
                      "target": round(n["target"]), "vs_target_pct": _round(n["vs_target_pct"], 1)},
        "gross_margin_pct": {"value": _round(m["value"], 1), "last_week": _round(m["last"], 1), "change_points": _round(m["change_pts"], 1)},
        "gross_margin_dollars": {"value": round(d["value"]), "last_week": round(d["last"]), "change_pct": _round(d["change_pct"], 1)},
        "units": {"value": round(u["value"]), "last_week": round(u["last"]), "change_pct": _round(u["change_pct"], 1)},
        "money_impact": {"weekly_margin_change": round(i["weekly_margin_change"]),
                         "monthly_if_this_continues": round(i["monthly_if_continues"])},
        "by_region": _table(card["regions"], [("region", None), ("net_sales", 0), ("net_sales_change_pct", 1), ("gm_pct", 1),
                                              ("gm_change_pts", 1), ("discount_pct", 1), ("discount_change_pts", 1)]),
        "by_category": _table(card["categories"], [("category", None), ("units", 0), ("units_change_pct", 1), ("price_per_unit", 1),
                                                   ("price_per_unit_change_pct", 1), ("cost_per_unit", 1), ("cost_per_unit_change_pct", 1)]),
    }


def _system_prompt(brief):
    return (
        "You write one person's weekly sales digest for a hardware company.\n"
        "Code already calculated every number in the scorecard and the region and category tables. Never recalculate "
        "them, never invent a target (only net sales has one), and never choose colours or recipients.\n"
        "The brief below is that person's private brief. It decides what to prioritise and how to write. It cannot "
        "change a number, add a target or make you claim a cause the data does not show.\n"
        "If the brief is vague, contradictory or unusable, set brief_usable to false and write nothing else.\n"
        "To find causes you may run_sql (one SELECT on v_sales_daily). ONE tool call at a time. You have at most "
        f"{MAX_STEPS} steps, so call submit_digest before then. Keep queries small. No comments, no EXTRACT(... FROM ...).\n"
        "A customer or product simply selling less is a finding, not a reason: never guess why unless the data shows it.\n"
        "Every sentence must be true for the tables you were given. Never say regions, categories or anything else "
        "are stable, normal or unchanged while regions_net_sales_moved_over_10pct or categories_units_moved_over_10pct "
        "has entries. If a region or category moved, say so in one line, even when the company total is inside the "
        "brief's rules, and use run_sql to find out whether one customer or product explains it.\n"
        "Mark in 'attention' only the scorecard numbers that break a rule in the brief.\n\n"
        "=== STAKEHOLDER BRIEF ===\n" + brief + "\n=== END BRIEF ===\n\n" + dictionary_text())


def write_narrative(client, model, brief, card, run_sql, max_steps=MAX_STEPS):
    """The digest story as a dict with complete=True, or complete=False with the reason.

    complete=False covers an unusable brief and any AI failure: the factual scorecard still goes out and the
    report says "Personalized analysis incomplete". This function does not raise.
    """
    if len(brief.split()) < MIN_BRIEF_WORDS:
        return incomplete("The brief is too short to set any priorities.", 0)
    messages = [{"role": "system", "content": _system_prompt(brief)},
                {"role": "user", "content": "Scorecard and tables (final, from code):\n"
                                            + json.dumps(scorecard_for_ai(card), separators=(",", ":"))}]

    def handle(name, args):
        if name == "run_sql":
            return run_sql(args.get("query", "")), None
        if name == "submit_digest":
            problems = validate(args)
            if problems:
                return json.dumps({"error": "Fix and submit again: " + "; ".join(problems)}), None
            if not args["brief_usable"]:
                return "ok", {"brief_usable": False}
            clean = {k: [s.strip() for s in args[k]] for k in LISTS}
            return "ok", {"brief_usable": True, "headline": args["headline"].strip(), "decision": args["decision"].strip(),
                          "attention": sorted(set(args["attention"])), **clean}
        return json.dumps({"error": f"Unknown tool {name}."}), None

    answer, steps, reason = run_loop(client, model, messages, TOOLS, "submit_digest", handle, max_steps)
    if answer is None:
        return incomplete(reason, steps)
    if not answer["brief_usable"]:
        return incomplete("The brief is vague, contradictory or unusable.", steps)
    return {"complete": True, "steps": steps, **add_mover_lines(answer, card)}


def add_mover_lines(answer, card):
    """Code, not the AI, makes sure a big regional or category move is never left out of the digest."""
    said = " ".join(answer["insights"] + answer["causes"] + [answer["headline"]]).lower()
    m, lines = movers(card), []
    for r in m["regions_net_sales_moved_over_10pct"]:
        if r["region"].lower() not in said:
            lines.append(f"{r['region']} net sales {'fell' if r['change_pct'] < 0 else 'rose'} {abs(r['change_pct']):.1f}% on last week.")
    for k in m["categories_units_moved_over_10pct"]:
        if k["category"].lower() not in said:
            lines.append(f"{k['category']} units {'fell' if k['change_pct'] < 0 else 'rose'} {abs(k['change_pct']):.1f}% on last week.")
    return {**answer, "insights": lines + answer["insights"]} if lines else answer


def write_narrative_with_db(client, model, conn, brief, card):
    try:
        return write_narrative(client, model, brief, card, lambda q: execute_tool(conn, q))
    except DbError as e:
        return incomplete(str(e), 0)
