"""
CS Insight Engine - INTERACTIVE explorer.

A menu-driven console app over your ServiceNow incident export. Pick a CSV, then
drill into any view: root-cause mix, priority/module/market/region breakdowns,
assignee workload, aged tickets, recurring themes, repeat tickets, and (optionally)
a Claude-generated narrative.

Reuses the deterministic math in analyze.py - so every number is defensible.

Run:
    python insights_interactive.py

Std-lib only for everything except the optional Claude step (pip install anthropic).
Without an API key, option 11 writes a paste-ready prompt file instead.
"""

import os
import sys
import json
import glob

# Pull the proven analysis functions from analyze.py (same folder).
from analyze import (analyze, breakdown, expand_paths,  # noqa: F401
                     dimension_trend, biggest_mover, order_by_month)


def build_per_file(paths):
    """One (label, metrics) pair per file, in chronological order. Never combined."""
    return [(os.path.basename(p), analyze(p)) for p in order_by_month(paths)]


def find_default_csvs():
    """Find CSVs in ./data (the sample exports) or the current folder."""
    here = os.path.dirname(os.path.abspath(__file__))
    return sorted(glob.glob(os.path.join(here, "data", "*.csv")) + glob.glob("*.csv"))


def prompt(msg, default=None):
    suffix = f" [{default}]" if default else ""
    val = input(f"{msg}{suffix}: ").strip()
    return val or (default or "")


def show_breakdown(title, rows):
    print(f"\n=== {title} ===")
    if not rows:
        print("  (no data)")
        return
    width = max(len(str(r[0])) for r in rows)
    for label, cnt, pct in rows:
        bar = "#" * int(pct / 3)  # simple text bar
        print(f"  {str(label):<{width}}  {cnt:>3}  {pct:>5}%  {bar}")


def show_summary(per_file):
    """Per-month summary - one block per file, never combined."""
    print("\n=== Summary by month ===")
    for label, m in per_file:
        rt = m["resolution_time_proxy_days"]
        head = ""
        if m["root_cause"]:
            lbl, cnt, pct = m["root_cause"][0]
            head = f" | #1 cause: {lbl} {pct}%"
        print(f"  [{label}]  {m['total_incidents']} incidents | "
              f"resolution avg {rt['average']}d (max {rt['max']}d){head}")


def list_aged(per_file):
    print("\n=== Tickets aged > 30 days (by month) ===")
    for label, m in per_file:
        rows = m["aged_over_30d"]
        print(f"\n  [{label}]")
        if not rows:
            print("    none")
        for num, days in rows:
            print(f"    {num}  {days} days")


def list_repeats(per_file):
    print("\n=== Repeat / linked tickets (by month) ===")
    for label, m in per_file:
        rows = m["linked_or_repeat_tickets"]
        print(f"\n  [{label}]")
        if not rows:
            print("    none")
        for num, cites in rows:
            print(f"    {num} -> {', '.join(cites)}")


INSIGHT_TASK = (
    "You are a Customer Success operations analyst. Use ONLY the numbers given; never invent "
    "figures. The data is one metrics object PER MONTH (keys are the source files). Analyze each "
    "month SEPARATELY - do not merge months into a single total. Produce: (1) a one-line headline "
    "per month, (2) the cross-month TREND with numbers (what is improving/worsening), "
    "(3) prioritized, measurable recommendations tied to customer outcomes, (4) 3 sentences for a "
    "client QBR."
)


def write_paste_prompt(per_file, path="insight_prompt_ready.txt"):
    """No-API fallback: write a ready-to-paste prompt (task + per-month metrics) to a file.
    Paste it into any approved assistant (enterprise Claude, Copilot, etc.)."""
    bundle = {label: m for label, m in per_file}
    text = INSIGHT_TASK + "\n\nMETRICS BY MONTH:\n" + json.dumps(bundle, indent=2)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"\n[no API key] Wrote a ready-to-paste prompt to: {path}")
    print("Open it, copy everything, and paste into your approved assistant.")


def run_claude(per_file):
    try:
        from anthropic import Anthropic
    except ImportError:
        print("\n[!] SDK not installed. Using paste-prompt fallback instead.")
        write_paste_prompt(per_file)
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("\n[!] No ANTHROPIC_API_KEY found (org accounts often can't create one).")
        write_paste_prompt(per_file)
        return
    print("\n... asking Claude to interpret the metrics (per month, not combined) ...")
    bundle = {label: m for label, m in per_file}
    client = Anthropic()
    msg = client.messages.create(
        model=os.environ.get("CLAUDE_MODEL", "claude-opus-5-5"),
        max_tokens=2000,
        system=("You are a Customer Success operations analyst. Use ONLY the numbers given; "
                "never invent figures. Analyze each month SEPARATELY - do not merge months "
                "into a single total. Lead with the biggest lever per month. Every "
                "recommendation must be specific, measurable, and tied to customer outcomes."),
        messages=[{"role": "user", "content":
                   "The data is one metrics object PER MONTH (keys are the source files). "
                   "Produce: (1) a one-line headline per month, (2) the cross-month TREND - "
                   "what is improving or worsening, with the numbers, (3) prioritized "
                   "recommendations, (4) 3 sentences for a client QBR. "
                   "METRICS BY MONTH:\n" + json.dumps(bundle, indent=2)}],
    )
    print("\n" + msg.content[0].text)


def show_dimension_trend(paths, key, title):
    """Pivot table: category (rows) x month/file (cols), values are % of that month."""
    columns, cats, table = dimension_trend(paths, key)
    print(f"\n=== {title} - month over month (% of each file's volume) ===")
    if len(columns) < 2:
        print("  (Load 2+ monthly files to see a real trend - showing what we have.)")
    # short column headers (drop a trailing ' Incident.csv' etc.)
    heads = [lbl.replace(".csv", "")[:10] for lbl, _ in columns]
    width = max([len(str(c)) for c in cats] + [len("(n incidents)")])
    print(f"  {'Category':<{width}}  " + "  ".join(f"{h:>10}" for h in heads))
    totals_row = "  ".join(f"{tot:>10}" for _, tot in columns)
    print(f"  {'(n incidents)':<{width}}  {totals_row}")
    print("  " + "-" * (width + 2 + 12 * len(columns)))
    for c in cats:
        cells = []
        for lbl, _ in columns:
            v = table[c].get(lbl)
            cells.append(f"{v:>9.1f}%" if v is not None else f"{'-':>10}")
        print(f"  {str(c):<{width}}  " + "  ".join(cells))
    mover = biggest_mover(columns, cats, table)
    if mover:
        cat, delta = mover
        arrow = "up" if delta > 0 else "down"
        print(f"\n  Biggest mover: '{cat}' is {arrow} {abs(delta)} pts "
              f"({heads[0]} -> {heads[-1]}).")
        if cat.lower().startswith("user education") and delta < 0:
            print("  -> User Education falling = enablement is working (fewer avoidable tickets).")


MENU = """
------------- CS INSIGHT EXPLORER (per-month, never combined) -------------
  1  Summary by month
  2  Root cause (the key signal)
  3  Priority
  4  Module
  5  Market
  6  Region
  7  Assignee workload
  8  Recurring themes (keywords in descriptions)
  9  Aged > 30 days
 10  Repeat / linked tickets
 11  Generate Claude insight (needs API key)
 12  Volume by month
 13  Load different CSV(s)
 14  Export metrics to JSON (per month)
  q  Quit
  Note: with multiple files, every view is split by month side by side.
---------------------------------------------------------------------------"""


def resolve_input(raw, fallback):
    """Turn whatever the user typed into a list of CSV paths.

    Accepts: a single path, a wildcard (*.csv), a folder, or several paths
    separated by spaces or commas. Quote paths that contain spaces, e.g.
        "data/april_2026.csv" "data/may_2026.csv"
    Empty input falls back to the auto-detected list.
    """
    import shlex
    raw = raw.strip()
    if not raw:
        return fallback
    try:
        tokens = shlex.split(raw.replace(",", " "))
    except ValueError:
        tokens = raw.replace(",", " ").split()
    paths = expand_paths(tokens)
    return paths or fallback


def main():
    print("CS Insight Engine - interactive mode")
    found = find_default_csvs()
    if found:
        print("Detected CSV(s):")
        for p in found:
            print(f"   - {p}")
    print("Enter a path, a wildcard (e.g. data\\*.csv), a folder, or several quoted paths. "
          "Press Enter to use the detected file(s).")
    raw = prompt("CSV input", default="")
    paths = resolve_input(raw, found)
    if not paths:
        print("No CSV files found.")
        sys.exit(1)

    per_file = build_per_file(paths)
    grand = sum(m["total_incidents"] for _, m in per_file)
    print(f"\nLoaded {grand} incidents from {len(per_file)} file(s): "
          f"{', '.join(lbl for lbl, _ in per_file)}")
    print("All views are split by month - never combined.")

    def show_volume():
        total = sum(m["total_incidents"] for _, m in per_file) or 1
        rows = [(lbl, m["total_incidents"], round(100 * m["total_incidents"] / total, 1))
                for lbl, m in per_file]
        show_breakdown("Volume by month", rows)

    actions = {
        "1": lambda: show_summary(per_file),
        "2": lambda: show_dimension_trend(paths, "root_cause", "Root cause"),
        "3": lambda: show_dimension_trend(paths, "priority", "Priority"),
        "4": lambda: show_dimension_trend(paths, "module", "Module"),
        "5": lambda: show_dimension_trend(paths, "market", "Market"),
        "6": lambda: show_dimension_trend(paths, "region", "Region"),
        "7": lambda: show_dimension_trend(paths, "assignee_workload", "Assignee workload"),
        "8": lambda: show_dimension_trend(paths, "recurring_themes", "Recurring themes"),
        "9": lambda: list_aged(per_file),
        "10": lambda: list_repeats(per_file),
        "11": lambda: run_claude(per_file),
        "12": show_volume,
    }

    while True:
        print(MENU)
        choice = input("Choose: ").strip().lower()
        if choice == "q":
            print("Bye!")
            break
        elif choice == "13":
            raw = prompt("CSV input (path / wildcard / folder / several)", default="")
            newpaths = resolve_input(raw, [])
            if newpaths:
                paths = newpaths
                per_file = build_per_file(paths)
                total = sum(m["total_incidents"] for _, m in per_file)
                print(f"Loaded {total} incidents from {len(per_file)} file(s).")
            else:
                print("No CSV files found.")
        elif choice == "14":
            out = prompt("Output JSON filename", default="metrics.json")
            bundle = {lbl: m for lbl, m in per_file}   # keyed by month, not combined
            with open(out, "w", encoding="utf-8") as f:
                json.dump(bundle, f, indent=2)
            print(f"Saved per-month metrics to {out}")
        elif choice in actions:
            actions[choice]()
        else:
            print("Unknown option.")


if __name__ == "__main__":
    main()
