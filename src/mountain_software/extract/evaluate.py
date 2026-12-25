"""How often each extraction method is right: a hand-check sample and precision (P6-03, D84).

``sample`` draws facts from each method (``rules``: the P3-02 phrase rules on web reports and
captures; ``llm``: the local model) into a CSV with an empty ``correct`` column. McKinley opens
each link or quote and writes ``y`` when the label is what the text says about wind on snow, or
``n`` when it is not. ``precision`` reads the marked file back and reports, per method, how many
were checked, how many were right, and a Wilson 95 % interval, which stays honest for small
samples (with 10 checked, 9 right is 0.60 to 0.98, not "90 %").

Precision only: a method that finds few facts can still score high. How many facts each method
misses (recall) needs texts read by hand from start to end, which is a later step.
"""

from __future__ import annotations

import csv
import math
import random
import sqlite3
from dataclasses import dataclass
from pathlib import Path

FIELDS = ("method", "kind", "ref", "link", "label", "peak_id", "quote", "correct")


def _rules(conn: sqlite3.Connection) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        """SELECT 'rules' AS method, 'web_report' AS kind, url AS ref, url AS link, label, peak_id, quote
           FROM web_facts""")]
    rows += [dict(r) for r in conn.execute(
        """SELECT 'rules' AS method, 'capture' AS kind, CAST(f.capture_id AS TEXT) AS ref, c.url AS link, f.label,
                  f.peak_id, f.quote FROM capture_facts f JOIN captures c USING (capture_id)""")]
    return rows


def _llm(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """SELECT 'llm' AS method, f.kind, f.ref, CASE WHEN f.kind IN ('web_report', 'min') THEN f.ref ELSE c.url END AS link,
                  f.label, f.peak_id, f.quote
           FROM llm_facts f LEFT JOIN captures c ON f.kind = 'capture' AND c.capture_id = CAST(f.ref AS INTEGER)""")]


def sample(conn: sqlite3.Connection, n_per_method: int = 30, seed: int = 20261220) -> list[dict]:
    """Up to ``n_per_method`` facts from each method, drawn with a fixed seed so the draw is repeatable."""
    rng = random.Random(seed)
    out = []
    for rows in (_rules(conn), _llm(conn)):
        rows.sort(key=lambda r: (r["ref"], r["label"], r["quote"]))
        out += rng.sample(rows, min(n_per_method, len(rows)))
    for r in out:
        r["correct"] = ""
    return out


def write_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


@dataclass(frozen=True)
class Precision:
    method: str
    checked: int
    right: int
    unmarked: int

    @property
    def interval(self) -> tuple[float, float]:
        return wilson(self.right, self.checked)

    def line(self) -> str:
        if not self.checked:
            return f"{self.method:6} no facts marked yet ({self.unmarked} unmarked)"
        lo, hi = self.interval
        return (f"{self.method:6} {self.right} of {self.checked} right = {self.right / self.checked:.2f} "
                f"(95 % interval {lo:.2f} to {hi:.2f}); {self.unmarked} unmarked")


def precision(path: Path) -> list[Precision]:
    counts: dict[str, list[int]] = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            c = counts.setdefault(r["method"], [0, 0, 0])
            mark = (r.get("correct") or "").strip().lower()
            if mark in ("y", "yes", "1", "true"):
                c[0] += 1
                c[1] += 1
            elif mark in ("n", "no", "0", "false"):
                c[1] += 1
            else:
                c[2] += 1
    return [Precision(m, checked, right, unmarked) for m, (right, checked, unmarked) in sorted(counts.items())]


def compare(conn: sqlite3.Connection) -> dict[str, int]:
    """On texts the model has read: facts by label from each method, and texts where both found one."""
    read = conn.execute("SELECT DISTINCT kind, ref FROM llm_reads WHERE status = 'ok'").fetchall()
    out = {"texts_read": len(read), "rules_facts": 0, "llm_facts": 0, "texts_rules_only": 0, "texts_llm_only": 0,
           "texts_both": 0, "texts_neither": 0}
    for kind, ref in read:
        if kind == "web_report":
            r = conn.execute("SELECT COUNT(*) FROM web_facts WHERE url = ?", (ref,)).fetchone()[0]
        elif kind == "min":
            r = conn.execute("""SELECT COUNT(*) FROM label_candidates l JOIN min_submissions m USING (submission_id)
                                WHERE m.url = ?""", (ref,)).fetchone()[0]
        else:
            r = conn.execute("SELECT COUNT(*) FROM capture_facts WHERE capture_id = ?", (int(ref),)).fetchone()[0]
        m = conn.execute("SELECT COUNT(*) FROM llm_facts WHERE kind = ? AND ref = ?", (kind, ref)).fetchone()[0]
        out["rules_facts"] += r
        out["llm_facts"] += m
        key = "texts_both" if r and m else "texts_rules_only" if r else "texts_llm_only" if m else "texts_neither"
        out[key] += 1
    return out
