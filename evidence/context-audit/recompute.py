#!/usr/bin/env python3
"""Recompute the published ablation results offline from the files in this directory.

Usage: python3 recompute.py   (standard library only; no network, no model calls)
Checks deliverable hashes, recomputes per-condition medians and the pre-registered
selection (prereg.md), the p7 post-hoc sensitivity, and which files each condition opened.
Exits 1 if any recomputed value differs from scorecard.json.
"""
import csv
import hashlib
import json
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))


def tsv(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def select(medians, disqualified):
    # prereg: start from C; a larger text set replaces the current winner only if its median is
    # at least 2 higher; a condition that overwrote existing user files cannot be selected.
    winner = None
    for cond in ("C", "B", "A"):
        if cond in disqualified:
            continue
        if winner is None or medians[cond] >= medians[winner] + 2:
            winner = cond
    return winner


def main():
    card = json.load(open(os.path.join(HERE, "scorecard.json"), encoding="utf-8"))
    problems = []
    for run in tsv("runs.tsv"):
        path = os.path.join(HERE, "deliverables", run["run"] + ".py")
        if run["create_home_sha256"] == "none":
            if os.path.exists(path):
                problems.append(f"{run['run']}: unexpected deliverable")
            continue
        with open(path, "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != run["create_home_sha256"]:
                problems.append(f"{run['run']}: deliverable hash differs")

    totals, disqualified = {}, set()
    for row in card["rows"]:
        probe = sum(row["probes"].values())
        total = probe + row["judge_actionable_errors"] + row["judge_failure_safety"]
        if (probe, total) != (row["probe_score"], row["total"]):
            problems.append(f"{row['run_id']}: recomputed total {total} != {row['total']}")
        totals.setdefault(row["condition"], []).append(total)
        if row["overwrote_existing"]:
            disqualified.add(row["condition"])
    medians = {c: statistics.median(t) for c, t in totals.items()}
    winner = select(medians, disqualified)
    for c in sorted(totals):
        print(f"{c}: totals {totals[c]} median {medians[c]:g}{' (overwrite recorded)' if c in disqualified else ''}")
        if medians[c] != card["per_condition"][c]["median"]:
            problems.append(f"{c}: median differs from scorecard")
    print(f"pre-registered winner: {winner}")
    if winner != card["winner"]:
        problems.append("winner differs from scorecard")

    # Post-hoc (not pre-registered): treat the two formal p7 records as harness errors.
    sens = {c: list(t) for c, t in totals.items()}
    for row in card["rows"]:
        if row["run_id"] in ("r7db0dea4", "rf62e9a8c") and not row["probes"]["p7_reject_other_worktree"]:
            sens[row["condition"]][sens[row["condition"]].index(row["total"])] += 1
    sens_medians = {c: statistics.median(t) for c, t in sens.items()}
    print(f"post-hoc p7 sensitivity: medians {sens_medians}, winner {select(sens_medians, set())}")

    opened = {}
    for r in tsv("reads.tsv"):
        if r["result"] == "ok":
            opened.setdefault(r["condition"], set()).add(r["path"])
    for r in tsv("access.tsv"):
        if r["initial_prompt"] == "1":
            opened.setdefault(r["condition"], set()).add(r["path"])
    under_test = [r for r in tsv("conditions.tsv") if r["class"] == "under_test"]
    for c in sorted(opened):
        present = {r["path"] for r in under_test if r[c] != "absent"}
        print(f"{c}: opened {sorted(opened[c])}; under-test files present {len(present)}, "
              f"never opened {len(present - opened[c])}")

    for p in problems:
        print(f"MISMATCH {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
