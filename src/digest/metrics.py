"""Task 4.2: every number in the weekly digest. Plain code only: the AI is handed these, never asked for them."""
from src.digest.calendar import previous_week, sunday_of

# Only these may be used as a GROUP BY column (it is put into the SQL text).
_GROUPS = {None: "", "region": "region", "category": "category"}


def pct_change(new, old):
    """Percent change, or None when there is nothing to compare with."""
    return None if not old else (new - old) / abs(old) * 100


def ratio(a, b):
    return None if not b else a / b


def monthly_impact(weekly_change):
    """If this week's change in margin dollars continued: change x 52 / 12."""
    return weekly_change * 52 / 12


def _sums(conn, monday, group):
    """{group value: {"this": totals, "last": totals}} for the week and the week before."""
    col = _GROUPS[group]
    cur = conn.cursor()
    cur.execute(
        f"SELECT {col + ', ' if col else ''}(date >= %s) AS this_week, SUM(net_sales), SUM(gross_margin), SUM(sold_qty), "
        f"SUM(gross_sales), SUM(manufacturing_cost), SUM(post_invoice_discount), SUM(net_invoice_sales) "
        f"FROM v_sales_daily WHERE date BETWEEN %s AND %s GROUP BY {col + ', ' if col else ''}this_week",
        (monday, previous_week(monday), sunday_of(monday)))
    out = {}
    for row in cur.fetchall():
        key, rest = (row[0], row[1:]) if col else (None, row)
        names = ("net_sales", "margin", "units", "gross_sales", "mfg_cost", "discount", "net_invoice")
        out.setdefault(key, {})["this" if rest[0] else "last"] = dict(zip(names, (float(v or 0) for v in rest[1:])))
    cur.close()
    return out


def _zero():
    return dict.fromkeys(("net_sales", "margin", "units", "gross_sales", "mfg_cost", "discount", "net_invoice"), 0.0)


def _weeks(entry):
    return entry.get("this", _zero()), entry.get("last", _zero())


def _target(conn, monday):
    cur = conn.cursor()
    cur.execute("SELECT SUM(net_sales_target) FROM targets_daily WHERE date BETWEEN %s AND %s", (monday, sunday_of(monday)))
    value = cur.fetchone()[0]
    cur.close()
    return float(value or 0)


def _points(new, old):
    return None if new is None or old is None else new - old


def scorecard(conn, monday):
    """The company scorecard plus the by-region and by-category tables handed to the AI first."""
    this, last = _weeks(_sums(conn, monday, None).get(None, {}))
    target = _target(conn, monday)
    gm_pct, gm_pct_last = (ratio(this["margin"], this["net_sales"]) or 0) * 100, (ratio(last["margin"], last["net_sales"]) or 0) * 100
    weekly_margin_change = this["margin"] - last["margin"]

    regions = []
    for region, entry in sorted(_sums(conn, monday, "region").items()):
        t, l = _weeks(entry)
        disc, disc_last = (ratio(t["discount"], t["net_invoice"]) or 0) * 100, (ratio(l["discount"], l["net_invoice"]) or 0) * 100
        m, m_last = (ratio(t["margin"], t["net_sales"]) or 0) * 100, (ratio(l["margin"], l["net_sales"]) or 0) * 100
        regions.append({"region": region, "net_sales": t["net_sales"], "net_sales_last": l["net_sales"],
                        "net_sales_change_pct": pct_change(t["net_sales"], l["net_sales"]),
                        "gm_pct": m, "gm_pct_last": m_last, "gm_change_pts": m - m_last,
                        "discount_pct": disc, "discount_pct_last": disc_last, "discount_change_pts": disc - disc_last})

    categories = []
    for category, entry in sorted(_sums(conn, monday, "category").items()):
        t, l = _weeks(entry)
        row = {"category": category, "units": t["units"], "units_last": l["units"],
               "units_change_pct": pct_change(t["units"], l["units"])}
        for name, key in (("price_per_unit", "gross_sales"), ("cost_per_unit", "mfg_cost")):
            now, before = ratio(t[key], t["units"]), ratio(l[key], l["units"])
            row.update({name: now, name + "_last": before, name + "_change_pct": pct_change(now, before) if now and before else None})
        categories.append(row)

    return {
        "monday": monday, "sunday": sunday_of(monday),
        "net_sales": {"value": this["net_sales"], "last": last["net_sales"],
                      "change_pct": pct_change(this["net_sales"], last["net_sales"]),
                      "target": target, "vs_target_pct": pct_change(this["net_sales"], target)},
        "gm_pct": {"value": gm_pct, "last": gm_pct_last, "change_pts": gm_pct - gm_pct_last},
        "gm_dollars": {"value": this["margin"], "last": last["margin"],
                       "change_pct": pct_change(this["margin"], last["margin"]), "change_dollars": weekly_margin_change},
        "units": {"value": this["units"], "last": last["units"], "change_pct": pct_change(this["units"], last["units"])},
        "impact": {"weekly_margin_change": weekly_margin_change, "monthly_if_continues": monthly_impact(weekly_margin_change)},
        "regions": regions, "categories": categories,
    }
