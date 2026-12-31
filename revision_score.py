#!/usr/bin/env python3
"""Separately score v0.2 outputs. Legacy scoring remains in score.py."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
METRICS = [
    "lost_links", "false_merges", "hidden_conflicts",
    "duplicate_reviews", "unexpected_reviews", "review_workload",
]


def score_one(result: dict, expected: dict) -> dict:
    components = result["components"]
    by_id = {c["output_component"]: c for c in components}
    observed = {(l["service_id"], l["source_component_id"]) for c in components for l in c["links"]}
    expected_components = expected["components"]
    expected_reviews = {cid for cid, e in expected_components.items() if e["review"]}
    seen: dict[str, int] = {}
    unexpected = 0
    total_reviews = 0
    for c in components:
        for review in c["reviews"]:
            total_reviews += 1
            cid = review.get("component_id")
            if cid in expected_reviews and c["output_component"] == cid:
                seen[cid] = seen.get(cid, 0) + 1
            else:
                unexpected += 1

    hidden = 0
    mismatches = []
    for cid, e in expected_components.items():
        c = by_id.get(cid)
        required_history = sorted(tuple(x) for x in expected["history"][cid])
        history = sorted((h["export_id"], h["owner_claim"]) for h in c["history"]) if c else []
        active = sorted({a["owner_claim"] for a in c["active_claims"]}) if c else []
        if e["review"] and (
            not c or cid not in seen or history != required_history
            or active != sorted(e["active_owners"])
        ):
            hidden += 1
        if not c:
            mismatches.append(f"{cid}: missing component")
            continue
        for field in ("owner_claim", "conflict_status"):
            if c[field] != e[field]:
                mismatches.append(f"{cid}: {field} is {c[field]!r}, expected {e[field]!r}")
        if active != sorted(e["active_owners"]):
            mismatches.append(f"{cid}: active owner claims differ")
        if history != required_history:
            mismatches.append(f"{cid}: history differs")
        codes = [a["reason_code"] for a in c["audit_trail"]]
        if e["required_reason"] not in codes:
            mismatches.append(f"{cid}: missing audit reason {e['required_reason']}")

    expected_links = {tuple(x) for x in expected["links"]}
    if len(by_id) != len(components):
        mismatches.append("duplicate output component")
    if set(by_id) != set(expected_components):
        mismatches.append("output component IDs differ")
    if observed - expected_links:
        mismatches.append("unexpected links")
    metrics = {
        "lost_links": len(expected_links - observed),
        "false_merges": sum(max(0, len(set(c["source_component_ids"])) - 1) for c in components),
        "hidden_conflicts": hidden,
        "duplicate_reviews": sum(max(0, n - 1) for n in seen.values()),
        "unexpected_reviews": unexpected,
        "review_workload": total_reviews,
    }
    wanted = {m: 0 for m in METRICS}
    wanted["review_workload"] = len(expected_reviews)
    if metrics != wanted:
        mismatches.append(f"metrics are {metrics}, expected {wanted}")
    return {
        "case": result["case"],
        "run": result["run"],
        "sequence": result["sequence"],
        "method": result["method"],
        **metrics,
        "expected_review_workload": len(expected_reviews),
        "passed": not mismatches,
        "mismatches": mismatches,
    }


def main() -> None:
    key = json.loads((ROOT / "answer_key" / "v0.2.json").read_text(encoding="utf-8"))
    index = json.loads((ROOT / "outputs" / "v0.2" / "index.json").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "inputs" / "v0.2" / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for name in index:
        result = json.loads((ROOT / name).read_text(encoding="utf-8"))
        rows.append(score_one(result, key[result["case"]]))
    expected_runs = [r["run"] for r in manifest]
    if [r["run"] for r in rows] != expected_runs:
        raise SystemExit("v0.2 output index does not match input manifest")
    out = ROOT / "scores" / "v0.2.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(f"v0.2 scoring: {sum(r['passed'] for r in rows)}/{len(rows)} outputs match the answer key")
    if not all(r["passed"] for r in rows):
        for r in rows:
            if not r["passed"]:
                print(r["run"], r["mismatches"])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
