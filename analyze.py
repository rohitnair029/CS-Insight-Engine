"""
ServiceNow Incident Insight Engine - quantitative layer.

Reads a row-level ServiceNow incident export (CSV) and computes defensible,
quantifiable metrics: volume, root-cause mix (from sys_tags), priority/module/
market/region breakdowns, assignee workload, resolution-time (MTTR proxy),
recurring-theme detection, and repeat/linked tickets.

Deterministic on purpose - every number here is real math you can defend in an
interview. The LLM layer (insights_interactive.py, option 11) only *interprets*
this output; it never invents the figures.

Std-lib only (csv, datetime, json, collections, re) - no pip install needed.

Usage:
    python analyze.py data/april_2026.csv                       # prints report
    python analyze.py data/*.csv                                # several months
    python analyze.py data/april_2026.csv --json metrics.json   # also saves metrics
"""

import csv
import sys
import os
import json
import re
from collections import Counter, defaultdict
from datetime import datetime

# ServiceNow tag fields look like:
#   "I: User Education, Market: Atlas, Module: Inventory, Region: North America"
# The "I:" value is the resolution/root-cause classification - the most useful signal.
TAG_KEYS = ("I", "Market", "Module", "Region", "Layer")

# Tools/keywords to scan in short_description for recurring-theme detection.
# Extend this list as you learn the product's vocabulary.
THEME_KEYWORDS = ["dashboard", "report", "Power BI", "ERP", "forecast", "inventory",
                  "dispatch", "access", "credentials", "refresh", "export"]

# Ticket numbers cited inside a description (e.g. "follow-up to INC0012345").
# ServiceNow incidents use INC by default; some instances use a custom prefix.
TICKET_RE = r"\b(?:INC|INT)\d{6,}\b"

DATE_FMT = "%d/%m/%Y %H:%M:%S"  # ServiceNow export format: DD/MM/YYYY HH:MM:SS


def parse_tags(raw):
    """Turn a sys_tags string into a dict: {'I': 'User Education', 'Market': 'Atlas', ...}."""
    out = {}
    if not raw:
        return out
    for part in raw.split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            k, v = k.strip(), v.strip()
            if k in TAG_KEYS and v:
                out[k] = v
    return out


def parse_dt(s):
    try:
        return datetime.strptime(s.strip(), DATE_FMT)
    except (ValueError, AttributeError):
        return None


def pct(n, total):
    return round(100.0 * n / total, 1) if total else 0.0


def breakdown(counter, total):
    """Sorted [(label, count, pct)] descending by count."""
    return [(k, v, pct(v, total)) for k, v in counter.most_common()]


def read_rows(path):
    """Read the CSV, tolerating ServiceNow's non-UTF-8 exports.

    Tries UTF-8 (with BOM) first; falls back to cp1252 (Windows-1252), which is
    how ServiceNow encodes characters like the en-dash (byte 0x96) and smart quotes.
    """
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with open(path, newline="", encoding=enc) as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    # last resort: never fails, replaces undecodable bytes
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        return list(csv.DictReader(f))


def expand_paths(args):
    """Turn a mix of file paths, globs, and folders into a deduped list of CSV files.

    Examples:
        expand_paths(["april_2026.csv"])               -> one file
        expand_paths(["*.csv"])                         -> all CSVs in the folder
        expand_paths(["../data"])                       -> all CSVs in that folder
        expand_paths(["apr.csv", "may.csv", "jun.csv"]) -> three files
    """
    import glob as _glob
    out, seen = [], set()
    for a in args:
        if os.path.isdir(a):
            matches = sorted(_glob.glob(os.path.join(a, "*.csv")))
        else:
            matches = sorted(_glob.glob(a)) or [a]
        for p in matches:
            if p not in seen and os.path.exists(p):
                seen.add(p)
                out.append(p)
    return out


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _month_key(path):
    """Sort key so 'April', 'May', 'June' order chronologically (not alphabetically)."""
    name = os.path.basename(path).lower()
    for m, i in _MONTHS.items():
        if m in name:
            return i
    return 99  # unknown month names sort to the end, in name order


def order_by_month(paths):
    return sorted(paths, key=lambda p: (_month_key(p), os.path.basename(p)))


def dimension_trend(paths, key="root_cause"):
    """Per-file breakdown of one dimension, ordered chronologically when filenames
    contain month names. Returns:
        columns  -> [(source_label, total_incidents), ...] in time order
        cats     -> category labels, sorted by overall volume (desc)
        table    -> {category: {source_label: pct}}
    Used to show how a mix (e.g. root cause) shifts month over month.
    """
    if isinstance(paths, str):
        paths = [paths]
    columns, table, totals = [], defaultdict(dict), Counter()
    for p in order_by_month(paths):
        m = analyze(p)
        label = os.path.basename(p)
        columns.append((label, m["total_incidents"]))
        for cat, cnt, pct in m[key]:
            table[cat][label] = pct
            totals[cat] += cnt
    cats = [c for c, _ in totals.most_common()]
    return columns, cats, table


def biggest_mover(columns, cats, table):
    """First-vs-last delta per category; returns (category, delta_pct_points) of the
    largest absolute change. None if fewer than 2 columns."""
    if len(columns) < 2:
        return None
    first, last = columns[0][0], columns[-1][0]
    best, best_delta = None, 0.0
    for c in cats:
        delta = table[c].get(last, 0.0) - table[c].get(first, 0.0)
        if abs(delta) >= abs(best_delta):
            best, best_delta = c, delta
    return best, round(best_delta, 1)


def analyze(paths):
    """Analyze one CSV (str) or several (list). Multiple files are combined, and
    each row is tagged with its source file so you also get a per-file (e.g. per-month)
    breakdown for trend analysis."""
    if isinstance(paths, str):
        paths = [paths]

    rows = []
    by_source = Counter()
    for p in paths:
        these = read_rows(p)
        label = os.path.basename(p)
        for r in these:
            r["_source"] = label
        rows.extend(these)
        by_source[label] = len(these)

    total = len(rows)
    cause = Counter()
    priority = Counter()
    module = Counter()
    market = Counter()
    region = Counter()
    state = Counter()
    assignee = Counter()
    subcategory = Counter()
    themes = Counter()
    res_days = []          # resolution time in days (MTTR proxy)
    aged = []              # tickets open > 30 days
    linked = []            # tickets that reference another INT number (repeat/reopen signal)

    for r in rows:
        tags = parse_tags(r.get("sys_tags", ""))
        cause[tags.get("I", "Untagged")] += 1
        module[tags.get("Module", "Untagged")] += 1
        market[tags.get("Market", "Untagged")] += 1
        region[tags.get("Region", "Untagged")] += 1
        priority[r.get("priority", "Unknown").strip()] += 1
        state[r.get("state", "Unknown").strip()] += 1
        assignee[r.get("assigned_to", "Unassigned").strip()] += 1
        subcategory[(r.get("subcategory") or "Uncategorized").strip()] += 1

        desc = r.get("short_description", "") or ""
        for kw in THEME_KEYWORDS:
            if kw.lower() in desc.lower():
                themes[kw] += 1

        # repeat/linked ticket detection: a description that cites another ticket number
        cited = re.findall(TICKET_RE, desc)
        if cited:
            linked.append((r.get("number", "?"), cited))

        opened = parse_dt(r.get("opened_at", ""))
        updated = parse_dt(r.get("sys_updated_on", ""))
        if opened and updated:
            days = (updated - opened).total_seconds() / 86400.0
            res_days.append(days)
            if days > 30:
                aged.append((r.get("number", "?"), round(days, 1)))

    avg_res = round(sum(res_days) / len(res_days), 1) if res_days else None
    med_res = round(sorted(res_days)[len(res_days) // 2], 1) if res_days else None

    return {
        "total_incidents": total,
        "files_analyzed": list(by_source.keys()),
        "by_source": breakdown(by_source, total),
        "resolution_time_proxy_days": {
            "note": "opened_at -> sys_updated_on (proxy; replace with resolved_at for true MTTR)",
            "average": avg_res,
            "median": med_res,
            "max": round(max(res_days), 1) if res_days else None,
        },
        "root_cause": breakdown(cause, total),
        "priority": breakdown(priority, total),
        "module": breakdown(module, total),
        "market": breakdown(market, total),
        "region": breakdown(region, total),
        "state": breakdown(state, total),
        "assignee_workload": breakdown(assignee, total),
        "subcategory": breakdown(subcategory, total),
        "recurring_themes": breakdown(themes, total),
        "aged_over_30d": sorted(aged, key=lambda x: -x[1]),
        "linked_or_repeat_tickets": linked,
    }


def print_report(m):
    def section(title, rows_):
        print(f"\n== {title} ==")
        for label, cnt, p in rows_:
            print(f"  {label:<28} {cnt:>4}  ({p}%)")

    print(f"\nTOTAL INCIDENTS: {m['total_incidents']}  (from {len(m['files_analyzed'])} file(s))")
    rt = m["resolution_time_proxy_days"]
    print(f"Resolution time (proxy): avg {rt['average']}d | median {rt['median']}d | max {rt['max']}d")
    if len(m["files_analyzed"]) > 1:
        section("Volume by source file (trend)", m["by_source"])
    section("Root cause (I: tag)", m["root_cause"])
    section("Priority", m["priority"])
    section("Module", m["module"])
    section("Market", m["market"])
    section("Region", m["region"])
    section("Assignee workload", m["assignee_workload"])
    section("Recurring themes (keyword in description)", m["recurring_themes"])
    if m["aged_over_30d"]:
        print("\n== Aged > 30 days ==")
        for num, d in m["aged_over_30d"]:
            print(f"  {num}  {d}d")
    if m["linked_or_repeat_tickets"]:
        print("\n== Linked / repeat tickets (cite another ticket) ==")
        for num, cites in m["linked_or_repeat_tickets"]:
            print(f"  {num} -> {', '.join(cites)}")


if __name__ == "__main__":
    argv = sys.argv[1:]

    # optional: --json <file>
    json_out = None
    if "--json" in argv:
        i = argv.index("--json")
        json_out = argv[i + 1]
        del argv[i:i + 2]

    if not argv:
        print(__doc__)
        sys.exit(1)

    paths = expand_paths(argv)
    if not paths:
        print("No CSV files matched your input.")
        sys.exit(1)

    print(f"Analyzing {len(paths)} file(s): {', '.join(os.path.basename(p) for p in paths)}")
    metrics = analyze(paths)
    print_report(metrics)
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(metrics, f, indent=2)
        print(f"\nMetrics written to {json_out}")
