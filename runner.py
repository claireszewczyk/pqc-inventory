#!/usr/bin/env python3
"""PQC defensive inventory reconciliation, prototype v0.1.

Implements locked paper design v0.3 on fictional inert tables only.
Local CPU, Python stdlib, no network. Methods never read the answer key.
The answer key is loaded only by score.py.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INPUTS = ROOT / "inputs"
OUTPUTS = ROOT / "outputs"

SEQUENCES = {
    "A+B": ["A", "B"],
    "B+A": ["B", "A"],
    "A+B+A": ["A", "B", "A"],
}
CASES = {
    "shared": "shared.csv",
    "control": "control.csv",
}


def load_exports(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    by_id = {}
    for row in rows:
        by_id[row["export_id"]] = row
    return by_id


def replay(exports: dict[str, dict[str, str]], sequence: list[str]) -> list[dict[str, str]]:
    return [dict(exports[export_id]) for export_id in sequence]


def baseline(rows: list[dict[str, str]]) -> dict:
    components: dict[str, dict] = {}
    for row in rows:
        key = row["component_id"]
        comp = components.setdefault(
            key,
            {
                "output_component": key,
                "join_key": "component_id",
                "join_value": key,
                "source_component_ids": [],
                "links": [],
                "contributing_export_ids": [],
                "retained_owner_claim": None,
                "discarded_history": "unavailable",
                "reviews": [],
            },
        )
        if row["component_id"] not in comp["source_component_ids"]:
            comp["source_component_ids"].append(row["component_id"])
        link = {"service_id": row["service_id"], "source_component_id": row["component_id"]}
        if link not in comp["links"]:
            comp["links"].append(link)
        if row["export_id"] not in comp["contributing_export_ids"]:
            comp["contributing_export_ids"].append(row["export_id"])
        comp["retained_owner_claim"] = row["owner_claim"]
    return package("primary_baseline", components)


def display_name_join(rows: list[dict[str, str]]) -> dict:
    components: dict[str, dict] = {}
    for row in rows:
        key = row["display_name"]
        comp = components.setdefault(
            key,
            {
                "output_component": "display:" + key,
                "join_key": "display_name",
                "join_value": key,
                "source_component_ids": [],
                "links": [],
                "contributing_export_ids": [],
                "retained_owner_claim": None,
                "discarded_history": "unavailable",
                "reviews": [],
            },
        )
        if row["component_id"] not in comp["source_component_ids"]:
            comp["source_component_ids"].append(row["component_id"])
        link = {"service_id": row["service_id"], "source_component_id": row["component_id"]}
        if link not in comp["links"]:
            comp["links"].append(link)
        if row["export_id"] not in comp["contributing_export_ids"]:
            comp["contributing_export_ids"].append(row["export_id"])
        comp["retained_owner_claim"] = row["owner_claim"]
    return package("display_name_join", components)


def conflict_preserving(rows: list[dict[str, str]]) -> dict:
    components: dict[str, dict] = {}
    for row in rows:
        key = row["component_id"]
        comp = components.setdefault(
            key,
            {
                "output_component": key,
                "join_key": "component_id",
                "join_value": key,
                "source_component_ids": [],
                "links": [],
                "contributing_export_ids": [],
                "attributed_claims": [],
                "reviews": [],
            },
        )
        if row["component_id"] not in comp["source_component_ids"]:
            comp["source_component_ids"].append(row["component_id"])
        link = {"service_id": row["service_id"], "source_component_id": row["component_id"]}
        if link not in comp["links"]:
            comp["links"].append(link)
        if row["export_id"] not in comp["contributing_export_ids"]:
            comp["contributing_export_ids"].append(row["export_id"])
        claim = {
            "component_id": row["component_id"],
            "owner_claim": row["owner_claim"],
            "export_id": row["export_id"],
        }
        if claim not in comp["attributed_claims"]:
            comp["attributed_claims"].append(claim)
    for comp in components.values():
        owners = {c["owner_claim"] for c in comp["attributed_claims"]}
        if len(owners) > 1:
            comp["reviews"] = [
                {
                    "component_id": comp["output_component"],
                    "status": "unresolved",
                    "reason": "more than one distinct owner claim",
                }
            ]
        distinct = sorted(owners)
        comp["conflict_status"] = "unresolved" if len(owners) > 1 else "none"
        comp["distinct_owner_claims"] = distinct
    return package("conflict_preserving", components)


def package(method: str, components: dict[str, dict]) -> dict:
    ordered = [components[k] for k in sorted(components)]
    for comp in ordered:
        if "conflict_status" not in comp:
            comp["conflict_status"] = "not_reviewed"
        comp["source_component_ids"] = sorted(comp["source_component_ids"])
        comp["links"] = sorted(comp["links"], key=lambda x: (x["service_id"], x["source_component_id"]))
        comp["contributing_export_ids"] = sorted(comp["contributing_export_ids"])
    return {"method": method, "components": ordered}


METHODS = {
    "primary_baseline": baseline,
    "display_name_join": display_name_join,
    "conflict_preserving": conflict_preserving,
}


def main() -> None:
    OUTPUTS.mkdir(exist_ok=True)
    index = []
    for case, filename in CASES.items():
        exports = load_exports(INPUTS / filename)
        for seq_name, seq in SEQUENCES.items():
            rows = replay(exports, seq)
            for method, fn in METHODS.items():
                result = fn(rows)
                result["case"] = case
                result["sequence"] = seq_name
                result["input_file"] = "inputs/" + filename
                out = OUTPUTS / f"{case}__{seq_name.replace('+', '_')}__{method}.json"
                out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                index.append(str(out.relative_to(ROOT)))
    (OUTPUTS / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(index)} method outputs")


if __name__ == "__main__":
    main()
