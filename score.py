#!/usr/bin/env python3
"""Score prototype outputs against the separate answer key.

Methods in runner.py do not import or read this file or the answer key.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUTS = ROOT / "outputs"
KEY = json.loads((ROOT / "answer_key" / "answer_key.json").read_text(encoding="utf-8"))


def link_tuple(link: dict) -> tuple[str, str]:
    return (link["service_id"], link["source_component_id"])


def score_one(result: dict) -> dict:
    case = result["case"]
    expected = KEY[case]
    expected_links = {tuple(x) for x in expected["links"]}
    observed_links = set()
    source_membership = []
    reviews = []
    retained_or_claims = []
    for comp in result["components"]:
        observed_links.update(link_tuple(link) for link in comp["links"])
        source_membership.append(sorted(set(comp["source_component_ids"])))
        for review in comp["reviews"]:
            reviews.append(review)
        if result["method"] == "conflict_preserving":
            retained_or_claims.extend(comp.get("attributed_claims", []))
        else:
            if comp.get("retained_owner_claim") is not None:
                retained_or_claims.append(
                    {
                        "output_component": comp["output_component"],
                        "owner_claim": comp["retained_owner_claim"],
                        "source_component_ids": comp["source_component_ids"],
                    }
                )

    lost_links = len(expected_links - observed_links)
    false_merges = sum(max(0, len(ids) - 1) for ids in source_membership)

    expected_review_components = set(expected["review_components"])
    review_components = [r.get("component_id") for r in reviews]
    duplicate_reviews = 0
    unexpected_reviews = 0
    seen_correct = {}
    for component_id in review_components:
        if component_id in expected_review_components:
            seen_correct[component_id] = seen_correct.get(component_id, 0) + 1
        else:
            unexpected_reviews += 1
    for component_id, count in seen_correct.items():
        duplicate_reviews += max(0, count - 1)

    hidden_conflicts = 0
    if expected_review_components:
        present_claims = set()
        if result["method"] == "conflict_preserving":
            for claim in retained_or_claims:
                present_claims.add((claim["component_id"], claim["owner_claim"]))
        else:
            for claim in retained_or_claims:
                for source_id in claim["source_component_ids"]:
                    present_claims.add((source_id, claim["owner_claim"]))
        for component_id in expected_review_components:
            required = {(component_id, owner) for owner in expected["owner_claims"][component_id]}
            missing_claim = not required.issubset(present_claims)
            missing_review = component_id not in seen_correct
            if missing_claim or missing_review:
                hidden_conflicts += 1

    return {
        "case": case,
        "sequence": result["sequence"],
        "method": result["method"],
        "lost_links": lost_links,
        "false_merges": false_merges,
        "hidden_conflicts": hidden_conflicts,
        "duplicate_reviews": duplicate_reviews,
        "unexpected_reviews": unexpected_reviews,
        "review_workload": len(reviews),
        "observed_links": sorted([list(x) for x in observed_links]),
        "source_membership": source_membership,
    }


def main() -> None:
    rows = []
    for path in sorted(OUTPUTS.glob("*__*__*.json")):
        if path.name == "index.json":
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        rows.append(score_one(result))
    out = ROOT / "scores" / "scores.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
