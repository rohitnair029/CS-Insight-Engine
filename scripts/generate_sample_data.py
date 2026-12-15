"""
Generate SYNTHETIC ServiceNow-style incident exports for the demo.

Every value here is invented: ticket numbers, people, markets, modules and
descriptions. No real customer or employee data is used. The output has the same
columns and the same CSV format as a real ServiceNow incident export, so the
analysis engine runs on it exactly as it would on a real one.

The data is seeded (fixed random seed), so it gives the same files every time.

Built-in storyline, so the demo has something to find:
  * April: most tickets are "User Education" (users unsure how to use the product).
  * May:   after a pretend enablement push, User Education falls and volume drops.
  * One support analyst carries a large share of tickets (key-person risk).
  * A few tickets stay open for more than 30 days, and a few cite an earlier ticket.

Usage (from the repo root):
    python scripts/generate_sample_data.py
"""

import csv
import os
import random
from datetime import datetime, timedelta

SEED = 2026
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")

COLUMNS = ["number", "opened_at", "short_description", "subcategory", "caller_id",
           "priority", "state", "assignment_group", "assigned_to", "sys_updated_on",
           "sys_updated_by", "sys_tags", "resolved_by"]

MARKETS = {  # fictional market name -> region
    "Atlas": "North America",
    "Borealis": "Europe",
    "Cascade": "LATAM",
    "Delta": "APAC",
}

# (module code, weight)
MODULES = [("Demand Planning", 30), ("Customer Service", 30),
           ("Inventory", 25), ("Production", 15)]

# Root causes with April / May weights: the shift is the storyline.
ROOT_CAUSES = {
    "User Education": (58, 38),
    "Source Data": (12, 20),
    "Configuration": (10, 14),
    "Enhancement": (10, 14),
    "Auto Resolved": (6, 8),
    "Defect": (4, 6),
}

SUBCATEGORY = {
    "User Education": "General Help or Guidance",
    "Source Data": "Data Issues",
    "Configuration": "Access or Configuration",
    "Enhancement": "Enhancement Request",
    "Auto Resolved": "General Help or Guidance",
    "Defect": "Application Error",
}

DESCRIPTIONS = {
    "User Education": [
        "How do I filter the {m} dashboard by week instead of month?",
        "Where can I find the export button in the {m} report?",
        "Forecast accuracy figure looks different from last week - how is it calculated?",
        "Need guidance on reading the inventory ageing view in the {m} dashboard",
        "Dispatch rate KPI definition - which orders are included?",
        "How do I save a custom view in the {m} dashboard?",
        "Unable to understand why the Power BI report shows blanks for new SKUs",
        "Which date field drives the weekly forecast snapshot?",
    ],
    "Source Data": [
        "Dashboard inventory value does not match ERP for plant {p}",
        "Forecast numbers missing for the last two days - data refresh issue?",
        "Dispatch quantities in the report differ from the ERP extract",
        "Duplicate order lines appearing in the {m} data model",
    ],
    "Configuration": [
        "Access request: new planner cannot see the {m} dashboard",
        "Credentials expired for the scheduled data refresh",
        "Row-level security hides plant {p} for the regional manager",
    ],
    "Enhancement": [
        "Request to add a quantity column to the {m} inventory section",
        "Please add a month-over-month comparison to the forecast view",
        "Add a download-to-Excel option for the dispatch report",
    ],
    "Auto Resolved": [
        "Report not loading this morning",
        "Dashboard slow to open",
    ],
    "Defect": [
        "Power BI visual throws an error when filtering by plant {p}",
        "Totals row double-counts returns in the {m} report",
    ],
}

AGENTS = [("Jordan Lee", 40), ("Priya Shah", 20), ("Sam Ortiz", 15),
          ("Mei Chen", 15), ("Tom Becker", 10)]

CALLERS = ["Alex Rivera", "Nina Kowalski", "Omar Haddad", "Lena Fischer", "Carlos Mendes",
           "Aiko Tanaka", "Grace Okafor", "Lucas Martin", "Sofia Rossi", "Daniel Kim",
           "Fatima Noor", "Ethan Brooks", "Isabel Duarte", "Ravi Menon", "Hannah Weber"]

PRIORITY = [("4-Low", 55), ("3-Medium", 42), ("2-High", 3)]

GROUP = "SC Analytics Support"
FMT = "%d/%m/%Y %H:%M:%S"


def pick(rng, weighted):
    items, weights = zip(*weighted)
    return rng.choices(items, weights=weights, k=1)[0]


def make_month(rng, year, month, count, month_index, start_number):
    causes = [(c, w[month_index]) for c, w in ROOT_CAUSES.items()]
    rows, number = [], start_number
    for i in range(count):
        cause = pick(rng, causes)
        market = pick(rng, [("Atlas", 38), ("Borealis", 32), ("Cascade", 20), ("Delta", 10)])
        module = pick(rng, MODULES)
        agent = pick(rng, AGENTS)
        opened = datetime(year, month, 1, 8) + timedelta(
            days=rng.randint(0, 27), hours=rng.randint(0, 9), minutes=rng.randint(0, 59),
            seconds=rng.randint(0, 59))
        # Most tickets close in 2-25 days; about 1 in 7 drags past 30 days.
        days_open = rng.uniform(31, 50) if rng.random() < 0.15 else rng.uniform(1.5, 25)
        updated = opened + timedelta(days=days_open)

        desc = rng.choice(DESCRIPTIONS[cause]).format(m=module, p=rng.randint(100, 999))
        # A few tickets reopen an earlier issue and cite its number.
        if rows and rng.random() < 0.08:
            desc += f" (follow-up to {rng.choice(rows)['number']})"

        tags = [f"I: {cause}", f"Market: {market}", f"Module: {module}",
                f"Region: {MARKETS[market]}"]
        if rng.random() < 0.05:  # a little tag hygiene noise, like real exports
            tags = [t for t in tags if not t.startswith("Module")]

        rows.append({
            "number": f"INC{number:07d}",
            "opened_at": opened.strftime(FMT),
            "short_description": desc,
            "subcategory": SUBCATEGORY[cause],
            "caller_id": rng.choice(CALLERS),
            "priority": pick(rng, PRIORITY),
            "state": "Closed" if days_open < 45 else "Resolved",
            "assignment_group": GROUP,
            "assigned_to": agent,
            "sys_updated_on": updated.strftime(FMT),
            "sys_updated_by": "system",
            "sys_tags": ", ".join(tags),
            "resolved_by": agent,
        })
        number += rng.randint(1, 40)
    rows.sort(key=lambda r: datetime.strptime(r["opened_at"], FMT))
    return rows, number


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, quoting=csv.QUOTE_ALL)
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} synthetic incidents -> {os.path.normpath(path)}")


def main():
    rng = random.Random(SEED)
    os.makedirs(OUT_DIR, exist_ok=True)
    april, nxt = make_month(rng, 2026, 4, 38, 0, 1000101)
    may, _ = make_month(rng, 2026, 5, 31, 1, nxt + 500)
    write(os.path.join(OUT_DIR, "april_2026.csv"), april)
    write(os.path.join(OUT_DIR, "may_2026.csv"), may)


if __name__ == "__main__":
    main()
