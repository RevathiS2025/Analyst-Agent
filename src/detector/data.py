"""Read what the detectors need from v_sales_daily (agent_ro). Two queries per day."""
from collections import defaultdict
from functools import lru_cache

from src.detector.baseline import comparison_dates, money


@lru_cache(maxsize=1)  # scanning the whole view takes ~3s and the answer cannot change during a run
def first_date(conn):
    cur = conn.cursor()
    cur.execute("SELECT MIN(date) FROM v_sales_daily")
    value = cur.fetchone()[0]
    cur.close()
    return value


def load_day(conn, d):
    """Sales for day d and its 4 comparison days, by market+channel and by customer."""
    dates = [d] + comparison_dates(d)
    marks = ",".join(["%s"] * len(dates))
    cur = conn.cursor()

    cur.execute(f"SELECT date, market, channel, SUM(net_sales) FROM v_sales_daily "
                f"WHERE date IN ({marks}) GROUP BY date, market, channel", dates)
    mc_actual, mc_hist = {}, defaultdict(dict)
    for day, market, channel, net in cur.fetchall():
        if day == d:
            mc_actual[(market, channel)] = money(net)
        else:
            mc_hist[(market, channel)][day] = money(net)

    cur.execute(f"SELECT date, customer, market, channel, SUM(net_sales) FROM v_sales_daily "
                f"WHERE date IN ({marks}) GROUP BY date, customer, market, channel", dates)
    cust_today, cust_hist, cust_info = set(), defaultdict(dict), {}
    for day, customer, market, channel, net in cur.fetchall():
        cust_info[customer] = (market, channel)
        if day == d:
            cust_today.add(customer)
        else:
            cust_hist[customer][day] = money(net)
    cur.close()
    return {"mc_actual": mc_actual, "mc_hist": mc_hist,
            "cust_today": cust_today, "cust_hist": cust_hist, "cust_info": cust_info}
