"""Prints the result, keeps history in SQLite, and writes one HTML page."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from pathlib import Path


def _chance(row: dict) -> str:
    return "" if row["chance"] is None else f"{row['chance']:.0%}" if row["chance"] >= 0.01 else "<1%"


def text(summary: dict) -> str:
    lines = [f"{'':16}{'baseline':>10}{'candidate':>11}{'limit':>9}{'noise':>8}{'chance':>8}"]
    for q in summary["quality"]:
        lines.append(f"{q['category']:16}{q['baseline']:9.1f}%{q['candidate']:10.1f}%{-q['limit']:9.1f}"
                     f"{q['noise']:8.1f}{_chance(q):>8}{'  FAIL' if q['failed'] else ''}")
        if q["noise"] > q["limit"]:
            lines.append(f"{'':16}note: chance alone moves this more than the limit. Add cases or repeats.")
    for u in summary["usage"]:
        limit = "" if u["limit"] is None else f"+{u['limit']}%"
        lines.append(f"{u['name']:16}{u['baseline']:10.2f}{u['candidate']:11.2f}{limit:>9}"
                     f"{'  FAIL' if u['failed'] else ''}")
    if summary["worse"]:
        lines.append("\nCases that got worse:")
        lines += [f"  {w['case']} ({w['scorer']}): {w['baseline']:.0f}% -> {w['candidate']:.0f}%"
                  for w in summary["worse"]]
    lines.append("\nFAILED: " + "; ".join(summary["failures"]) if summary["failures"] else "\nPASSED")
    return "\n".join(lines)


def save(path: Path, baseline: str, candidate: str, summary: dict) -> list[tuple]:
    """Stores this run and returns the latest ten."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, ran_at TEXT, baseline TEXT, "
                   "candidate TEXT, passed INTEGER, summary TEXT)")
        db.execute("INSERT INTO runs (ran_at, baseline, candidate, passed, summary) VALUES (?, ?, ?, ?, ?)",
                   (datetime.now(timezone.utc).isoformat(timespec="seconds"), baseline, candidate,
                    not summary["failures"], json.dumps(summary)))
        return db.execute("SELECT ran_at, baseline, candidate, passed FROM runs ORDER BY id DESC LIMIT 10").fetchall()


def _table(headers: list[str], rows: list[list]) -> str:
    # Model replies are untrusted. Escaping stops one from running as code in the browser.
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def html(summary: dict, history: list[tuple]) -> str:
    verdict = "Failed: " + "; ".join(summary["failures"]) if summary["failures"] else "Passed"
    parts = [
        "<h2>Quality</h2>", _table(
            ["Category", "Baseline", "Candidate", "Allowed drop", "Baseline noise", "Could be chance", "Result"],
            [[q["category"], f"{q['baseline']:.1f}%", f"{q['candidate']:.1f}%", q["limit"], f"{q['noise']:.1f}", _chance(q),
              "FAIL" if q["failed"] else "ok"] for q in summary["quality"]]),
        "<h2>By language</h2>", _table(
            ["Language", "Category", "Baseline", "Candidate"],
            [[x["lang"], x["category"], f"{x['baseline']:.1f}%", f"{x['candidate']:.1f}%"]
             for x in summary["languages"]]),
        "<h2>Cost and speed</h2>", _table(
            ["Measure", "Baseline", "Candidate", "Change", "Result"],
            [[u["name"], f"{u['baseline']:.2f}", f"{u['candidate']:.2f}", f"{u['percent']:+.0f}%",
              "FAIL" if u["failed"] else "ok"] for u in summary["usage"]]),
        "<h2>Cases that got worse</h2>", _table(
            ["Case", "Check", "Baseline", "Candidate", "Example reply"],
            [[w["case"], w["scorer"], f"{w['baseline']:.0f}%", f"{w['candidate']:.0f}%", w["example"][:500]]
             for w in summary["worse"]]),
        "<h2>Recent runs</h2>", _table(
            ["When (UTC)", "Baseline", "Candidate", "Result"],
            [[when, a, b, "passed" if ok else "FAILED"] for when, a, b, ok in history]),
    ]
    return ("<!doctype html><html lang='en'><meta charset='utf-8'><title>Regression report</title>"
            "<style>body{font:16px system-ui;max-width:1000px;margin:2rem auto;padding:0 1rem}"
            "table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:.4rem;text-align:left;"
            f"vertical-align:top;overflow-wrap:anywhere}}</style><h1>{escape(verdict)}</h1>{''.join(parts)}</html>\n")
