# Source data

The agent runs on a fictional MySQL database, `analyst_agent`, for a hardware company. All names, customers and
emails are made up. The data comes in two SQL files. Import them **in this order**, in MySQL Workbench or the
`mysql` command line:

1. `01_silver_raw_data.sql`
2. `02_gold_agent_layer.sql`

`data_dictionary.md` describes every column of the view the agent reads. The agent's AI reads the same file.

## 01_silver_raw_data.sql: the raw source data ("Silver")
Drops and recreates the `analyst_agent` database, then loads the data as the business systems would hold it.
It holds quantities and rules only, never ready-made money figures.

| Table | What it holds |
|---|---|
| `dim_market` | 15 markets, their sub-zone and one of 5 regions (APAC, EU, LATAM, MEA, North America) |
| `dim_customer` | customers, with channel (E-Commerce, Retailer, Distributor), platform and market |
| `dim_product` | products with division, segment, category and variant (Standard, Plus, Pro) |
| `sales_orders` | **the daily orders**: date, customer, product and units sold |
| `price_list` | list price per unit, with the dates it is valid |
| `cost_sheet` | manufacturing cost per unit, with the dates it is valid |
| `discount_rules` | promotional discount per region, with the dates it is valid |
| `customer_terms` | each customer's invoice discount and other deductions |
| `freight_rates` | freight and other costs per market, as a share of net sales |

The orders run to early October 2026. They include one built-in problem the agent should find: a major USA
retail customer (ElectroHub USA) stops ordering for a week in July 2026.

## 02_gold_agent_layer.sql: the agent layer ("Gold")
Adds what the agent needs on top of the raw data.

| Object | Purpose |
|---|---|
| `v_sales_daily` (view) | **the only thing the agent and its AI may read for sales.** It joins the Silver tables and calculates gross sales, deductions, net sales, costs and gross margin, and shows only days up to `as_of_date`, so the agent can never see "the future" |
| `targets_daily` | planned net sales per region per day, for the weekly "vs target" comparison |
| `owners` | who is told about a problem: a market and channel owner, a market manager, or a region head |
| `settings` | one row, `as_of_date`: the latest day the agent can see (starts at 2026-09-30) |
| `run_log` | history of every agent run, used to avoid duplicate emails and to retry failed days |
| `agent_ro`, `agent_ingest` | two database logins with minimum permissions: `agent_ro` reads the view and support tables and writes `run_log`; `agent_ingest` only reads orders and moves `as_of_date` |

The logins are created with the placeholder password `change_me`. Change it in the SQL file before importing,
and put the same password in your `.env`.

## How the two layers fit
```
sales_orders + prices, costs, discounts, terms   (Silver, raw)
            |  v_sales_daily joins and calculates the money
            v
   v_sales_daily  (Gold)  ->  the agent detects drops, the AI investigates, reports go out
```
This is the medallion pattern: raw data stays untouched, and one controlled view is the safe window the agent
looks through.
