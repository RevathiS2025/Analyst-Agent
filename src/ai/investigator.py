"""Task 3.3: the AI looks for the cause of one incident. Code already found it and calculated every number."""
import json

from src.ai.loop import run_loop
from src.ai.sql_tool import execute_tool
from src.config import ROOT
from src.db.connection import DbError

MAX_STEPS = 8
LIMITS = {"likely_cause": 40, "evidence_summary": 60, "customer_impact": 40, "product_impact": 40}  # words

RUN_SQL_TOOL = {"type": "function", "function": {
    "name": "run_sql",
    "description": "Run ONE SELECT on the view v_sales_daily. Max 30 rows, 3 second limit.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}

TOOLS = [
    RUN_SQL_TOOL,
    {"type": "function", "function": {
        "name": "submit_investigation",
        "description": "Hand in the final answer. This ends the investigation.",
        "parameters": {"type": "object", "properties": {
            "likely_cause": {"type": "string", "description": "Most likely cause, max 40 words"},
            "evidence": {"type": "string", "enum": ["strong", "partial", "none"],
                         "description": "strong = the queries show it; partial = some support; none = not found"},
            "evidence_summary": {"type": "string", "description": "What the queries showed, with numbers, max 60 words"},
            "customer_impact": {"type": "string", "description": "Which customers changed most, max 40 words"},
            "product_impact": {"type": "string", "description": "Which products changed most, max 40 words"}},
            "required": ["likely_cause", "evidence", "evidence_summary", "customer_impact", "product_impact"]}}},
]


def dictionary_text():
    """The view's column list and money formulas, straight from data_dictionary.md."""
    text = (ROOT / "data" / "data_dictionary.md").read_text(encoding="utf-8")
    start = text.index("## Gold view")
    return text[start:text.index("## Agent support tables")].strip()


def validate_answer(args):
    """List of problems with the AI's final answer (empty = fine)."""
    problems = []
    for field, limit in LIMITS.items():
        value = str(args.get(field, "")).strip()
        words = len(value.split())
        if not value:
            problems.append(f"{field} is missing")
        elif words > limit:
            problems.append(f"{field} has {words} words; the limit is {limit}")
    if args.get("evidence") not in ("strong", "partial", "none"):
        problems.append("evidence must be strong, partial or none")
    return problems


def incomplete(reason, steps):
    return {"complete": False, "evidence": "none", "likely_cause": "Analysis incomplete", "evidence_summary": "",
            "customer_impact": "", "product_impact": "", "reason": reason, "steps": steps}


def _money(x):
    return f"${float(x):,.0f}"


def _system_prompt():
    return (
        "You are a sales analyst finding the cause of one sales drop at a hardware company.\n"
        "Code already found the issue and calculated the numbers you are given. Do not recalculate them "
        "and do not decide who is told.\n"
        "Tools: run_sql (one SELECT on v_sales_daily) and submit_investigation. Make ONE tool call at a time. "
        f"You have at most {MAX_STEPS} steps, so submit before then.\n"
        "Method: compare the incident day with the same weekday one week earlier, first by customer, then by "
        "product (category, variant). Keep queries small: GROUP BY, LIMIT. Do not use comments or EXTRACT(... FROM ...).\n"
        "Only state a cause the queries support. Evidence 'strong' means the queries directly show the cause. "
        "A customer or product simply selling less is a finding, not a reason: never guess why (supply, system "
        "problems, pricing, competitors) unless the data shows it. If the reason is not in the data, say so and "
        "use 'partial'; if you found nothing, use 'none'. Plain English, short sentences.\n\n" + dictionary_text())


def _facts(incident):
    d = incident["date"]
    lines = [f"Incident (calculated by code): {d} ({d:%a}), {incident['market']} / {incident['channel']}.",
             f"Net sales {_money(incident['actual_net_sales'])} against a normal {_money(incident['baseline_net_sales'])} "
             f"(-{incident['drop_pct']:.1f}%, -{_money(incident['drop_dollars'])})."]
    for name, base in incident["customer_baselines"].items():
        lines.append(f"{name} placed no orders at all (normal day {_money(base)}).")
    lines.append(f"Start by comparing with {d.fromordinal(d.toordinal() - 7)}, the same weekday last week.")
    return "\n".join(lines)


def investigate(client, model, incident, run_sql, max_steps=MAX_STEPS):
    """Returns the AI's validated answer with complete=True, or an 'Analysis incomplete' answer.

    run_sql(query) -> JSON text. Any failure ends in the incomplete answer, never an exception.
    """
    messages = [{"role": "system", "content": _system_prompt()}, {"role": "user", "content": _facts(incident)}]

    def handle(name, args):
        if name == "run_sql":
            return run_sql(args.get("query", "")), None
        if name == "submit_investigation":
            problems = validate_answer(args)
            if problems:
                return json.dumps({"error": "Fix and submit again: " + "; ".join(problems)}), None
            return "ok", {k: str(args[k]).strip() for k in [*LIMITS, "evidence"]}
        return json.dumps({"error": f"Unknown tool {name}."}), None

    answer, steps, reason = run_loop(client, model, messages, TOOLS, "submit_investigation", handle, max_steps)
    return incomplete(reason, steps) if answer is None else {"complete": True, "steps": steps, **answer}


def investigate_with_db(client, model, conn, incident):
    """investigate() wired to the real database. Database failures also end as 'Analysis incomplete'."""
    try:
        return investigate(client, model, incident, lambda q: execute_tool(conn, q))
    except DbError as e:
        return incomplete(str(e), 0)
