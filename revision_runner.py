#!/usr/bin/env python3
"""Prototype v0.2: explicit, revision-aware reconciliation of fictional inventory.

The v0.1 runner and its methods remain unchanged. This module never reads the
answer key. Python standard library only; local CPU; no network.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INPUTS = ROOT / "inputs" / "v0.2"
OUTPUTS = ROOT / "outputs" / "v0.2"
FIELDS = [
    "export_id", "source_id", "revision", "exported_at", "replaces",
    "service_id", "component_id", "display_name", "owner_claim",
]
LEGACY_FIELDS = ["export_id", "service_id", "component_id", "display_name", "owner_claim"]
TIME_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)"
)


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def normalize(row: dict[str, str]) -> dict[str, str]:
    if set(row) - set(FIELDS):
        raise ValueError(f"unknown input fields: {sorted(set(row) - set(FIELDS))}")
    out = {}
    for field in FIELDS:
        value = row.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"{field} must be a string")
        out[field] = value
    for field in ("export_id", "service_id", "component_id", "display_name", "owner_claim"):
        if not out[field].strip():
            raise ValueError(f"{field} is required")
    if out["revision"] and not re.fullmatch(r"[1-9][0-9]*", out["revision"]):
        raise ValueError(f"invalid revision for {out['export_id']}: {out['revision']!r}")
    if out["exported_at"]:
        if not TIME_RE.fullmatch(out["exported_at"]):
            raise ValueError(f"invalid timezone-aware timestamp for {out['export_id']}")
        try:
            dt = instant(out["exported_at"]).astimezone(timezone.utc)
        except ValueError as exc:
            raise ValueError(f"invalid timestamp for {out['export_id']}") from exc
        out["exported_at"] = dt.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return out


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames not in (FIELDS, LEGACY_FIELDS):
            raise ValueError(f"unexpected CSV header in {path.name}")
        rows = []
        for number, row in enumerate(reader, start=2):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"malformed CSV row {number} in {path.name}")
            rows.append(normalize(row))
        return rows


def order_key(row: dict[str, str]) -> tuple:
    """Stable ordering only. Ordering never grants authority to override a claim."""
    return (
        row["exported_at"],
        row["export_id"],
        int(row["revision"] or 0),
        canonical(row),
    )


def ref(row: dict[str, str]) -> dict[str, str]:
    return {
        "export_id": row["export_id"],
        "source_id": row["source_id"],
        "revision": row["revision"],
        "exported_at": row["exported_at"],
        "owner_claim": row["owner_claim"],
        "component_id": row["component_id"],
    }


def reconcile(rows: list[dict[str, str]], *, track_imports: bool = False) -> dict:
    arrival = [normalize(row) for row in rows]
    distinct: dict[str, dict[str, str]] = {}
    for row in arrival:
        distinct[canonical(row)] = row
    unique = sorted(distinct.values(), key=order_key)

    by_export: dict[str, list[dict[str, str]]] = {}
    for row in unique:
        by_export.setdefault(row["export_id"], []).append(row)
    collisions = {eid for eid, group in by_export.items() if len(group) > 1}

    groups: dict[str, list[dict[str, str]]] = {}
    for row in unique:
        groups.setdefault(row["component_id"], []).append(row)

    components = []
    superseded_keys: set[str] = set()
    for cid in sorted(groups):
        records = groups[cid]
        audit: list[dict] = []
        problems: list[str] = []

        def log(code: str, message: str, related: list[str], problem: bool = False, **extra) -> None:
            audit.append({
                "reason_code": code,
                "message": message,
                "export_ids": related,
                "requires_review": problem,
                **extra,
            })
            if problem and code not in problems:
                problems.append(code)

        blocked: set[str] = set()
        for eid in sorted({r["export_id"] for r in records} & collisions):
            log(
                "EXPORT_ID_CONFLICT",
                f"Export {eid} was imported with different contents. All versions are preserved; "
                "exports with this ID cannot supersede or be superseded.",
                [eid], True,
            )
        for r in records:
            if r["export_id"] in collisions:
                blocked.add(canonical(r))

        revision_groups: dict[tuple[str, str], list[dict[str, str]]] = {}
        for r in records:
            if r["source_id"] and r["revision"]:
                revision_groups.setdefault((r["source_id"], r["revision"]), []).append(r)
        for (source, revision), group in sorted(revision_groups.items()):
            if len(group) > 1:
                equal_time = len({r["exported_at"] for r in group if r["exported_at"]}) < len(group)
                ids = [r["export_id"] for r in group]
                log(
                    "REVISION_NUMBER_CONFLICT",
                    f"Source {source} has multiple different records for revision {revision} on {cid}. "
                    "No revision is chosen automatically."
                    + (" At least two share the same timestamp." if equal_time else ""),
                    ids, True,
                    deterministic_order=ids,
                    equal_timestamp=equal_time,
                )
                if equal_time:
                    if "EQUAL_TIMESTAMP_CONFLICT" not in problems:
                        problems.append("EQUAL_TIMESTAMP_CONFLICT")
                for r in group:
                    blocked.add(canonical(r))

        candidates: dict[str, list[tuple[dict[str, str], dict[str, str]]]] = {}
        for new in records:
            target_id = new["replaces"]
            if not target_id:
                continue
            targets = by_export.get(target_id, [])
            base = [new["export_id"], target_id]
            if not targets:
                log(
                    "MISSING_PREDECESSOR",
                    f"{new['export_id']} says it replaces {target_id}, but {target_id} has not been imported. "
                    "The replacement cannot be verified; review is required.",
                    base, True,
                )
                continue
            if cid not in {t["component_id"] for t in targets}:
                log(
                    "CROSS_COMPONENT_SUPERSESSION",
                    f"{new['export_id']} on {cid} names {target_id}, which belongs to another component. "
                    "The claims remain separate.",
                    base, True,
                )
                continue
            old = targets[0]
            if canonical(new) in blocked or canonical(old) in blocked:
                log(
                    "AMBIGUOUS_SUPERSESSION",
                    f"{new['export_id']} cannot automatically replace {target_id} because an export ID "
                    "or revision number is ambiguous.",
                    base, True,
                )
                continue
            if (
                not new["source_id"] or not old["source_id"]
                or new["source_id"] != old["source_id"]
                or not new["revision"] or not old["revision"]
                or not new["exported_at"] or not old["exported_at"]
            ):
                log(
                    "INVALID_SUPERSESSION",
                    f"{new['export_id']} cannot replace {target_id}: both records need the same source, "
                    "a revision number, and an export timestamp.",
                    base, True,
                )
                continue
            if int(new["revision"]) <= int(old["revision"]):
                log(
                    "INVALID_SUPERSESSION",
                    f"{new['export_id']} (revision {new['revision']}) cannot replace {target_id} "
                    f"(revision {old['revision']}): the replacing revision must be higher.",
                    base, True,
                )
                continue
            new_time, old_time = instant(new["exported_at"]), instant(old["exported_at"])
            if new_time == old_time:
                ordered = [r["export_id"] for r in sorted([new, old], key=order_key)]
                log(
                    "EQUAL_TIMESTAMP_CONFLICT",
                    f"{new['export_id']} and {target_id} have the same export time. "
                    f"The requested replacement is not applied, and review is required. "
                    f"Deterministic display order: {', '.join(ordered)}; this order does not resolve the conflict.",
                    base, True, deterministic_order=ordered,
                )
                continue
            if new_time < old_time:
                log(
                    "INVALID_SUPERSESSION",
                    f"{new['export_id']} claims to replace {target_id} but was exported earlier. "
                    "The replacement is not applied.",
                    base, True,
                )
                continue
            candidates.setdefault(canonical(old), []).append((new, old))

        superseded_by: dict[str, str] = {}
        for target_key, group in candidates.items():
            group = sorted(group, key=lambda pair: order_key(pair[0]))
            old = distinct[target_key]
            if len(group) > 1:
                ids = [new["export_id"] for new, _ in group]
                times = [new["exported_at"] for new, _ in group]
                equal = len(set(times)) < len(times)
                log(
                    "BRANCHING_SUPERSESSION",
                    f"Multiple exports ({', '.join(ids)}) claim to replace {old['export_id']}. "
                    "None is applied automatically; review is required."
                    + (" At least two competing exports have the same timestamp." if equal else ""),
                    ids + [old["export_id"]], True,
                    deterministic_order=ids, equal_timestamp=equal,
                )
                if equal and "EQUAL_TIMESTAMP_CONFLICT" not in problems:
                    problems.append("EQUAL_TIMESTAMP_CONFLICT")
                continue
            new = group[0][0]
            superseded_by[target_key] = new["export_id"]
            superseded_keys.add(target_key)

        active = []
        superseded = []
        history = []
        for r in records:
            entry = {**ref(r), "replaces": r["replaces"], "service_id": r["service_id"]}
            if canonical(r) in superseded_by:
                winner = superseded_by[canonical(r)]
                entry.update(state="superseded", superseded_by=winner)
                superseded.append(dict(entry))
            else:
                entry["state"] = "active"
                active.append(dict(entry))
            history.append(entry)

        # Emit applied supersessions in the same deterministic record order.
        for r in records:
            if r["replaces"]:
                for target_key, winner in superseded_by.items():
                    old = distinct[target_key]
                    if old["export_id"] == r["replaces"] and winner == r["export_id"]:
                        log(
                            "SUPERSEDED_BY_EXPLICIT_REVISION",
                            f"{r['export_id']} from source {r['source_id']}, revision {r['revision']}, "
                            f"explicitly replaces {old['export_id']}, revision {old['revision']}, on {cid}. "
                            f"Owner claim changes from {old['owner_claim']} to {r['owner_claim']}. "
                            "The earlier claim and its service link remain in the record.",
                            [r["export_id"], old["export_id"]],
                        )

        active_owners = sorted({r["owner_claim"] for r in active})
        historical_owners = sorted({r["owner_claim"] for r in records})
        if len(active_owners) > 1:
            ids = [r["export_id"] for r in active]
            times: dict[str, set[str]] = {}
            for r in active:
                if r["exported_at"]:
                    times.setdefault(r["exported_at"], set()).add(r["owner_claim"])
            tied = {t: owners for t, owners in times.items() if len(owners) > 1}
            if not superseded:
                log(
                    "CONFLICT_WITHOUT_EFFECTIVE_SUPERSESSION",
                    f"Active exports on {cid} disagree about the owner: {', '.join(active_owners)}. "
                    "No effective supersession settles this disagreement.",
                    ids, True, deterministic_order=ids,
                )
            else:
                log(
                    "ACTIVE_OWNER_CONFLICT",
                    f"Active exports on {cid} still disagree about the owner: {', '.join(active_owners)}. "
                    "Earlier replacements do not override independent or conflicting active claims.",
                    ids, True, deterministic_order=ids,
                )
            if tied:
                tied_ids = [
                    r["export_id"] for r in active
                    if r["exported_at"] in tied
                ]
                log(
                    "EQUAL_TIMESTAMP_CONFLICT",
                    f"Active exports on {cid} with the same timestamp name different owners. "
                    f"Display order is {', '.join(tied_ids)}; no claim is given authority by sorting.",
                    tied_ids, True, deterministic_order=tied_ids,
                )

        unresolved = bool(problems)
        if unresolved:
            status = "unresolved"
            owner = None
            log(
                "REVIEW_REQUIRED",
                f"Ownership of {cid} remains unresolved. One review lists all reasons.",
                [r["export_id"] for r in records], True,
            )
        elif superseded:
            status = "resolved"
            owner = active_owners[0]
            log(
                "RESOLVED_BY_EXPLICIT_REVISION",
                f"All active exports on {cid} name {owner}. Earlier owner claims were explicitly superseded "
                "and remain traceable in history.",
                [r["export_id"] for r in records],
            )
        else:
            status = "none"
            owner = active_owners[0]
            log(
                "NO_ACTIVE_CONFLICT",
                f"All exports on {cid} name {owner}; no supersession was applied.",
                [r["export_id"] for r in records],
            )

        links = sorted({(r["service_id"], r["component_id"]) for r in records})
        comp = {
            "output_component": cid,
            "join_key": "component_id",
            "join_value": cid,
            "source_component_ids": [cid],
            "links": [{"service_id": s, "source_component_id": c} for s, c in links],
            "contributing_export_ids": sorted({r["export_id"] for r in records}),
            "owner_claim": owner,
            "conflict_status": status,
            "active_claims": active,
            "superseded_claims": superseded,
            "history": history,
            "distinct_active_owner_claims": active_owners,
            "distinct_historical_owner_claims": historical_owners,
            "reviews": [{
                "component_id": cid,
                "status": "unresolved",
                "reason_codes": problems,
                "reason": "; ".join(a["message"] for a in audit if a["requires_review"] and a["reason_code"] != "REVIEW_REQUIRED"),
            }] if unresolved else [],
            "audit_trail": [{"step": i, **entry} for i, entry in enumerate(audit, start=1)],
        }
        if track_imports:
            counts: dict[str, int] = {}
            for r in arrival:
                if r["component_id"] == cid:
                    counts[r["export_id"]] = counts.get(r["export_id"], 0) + 1
            comp["import_occurrences"] = dict(sorted(counts.items()))
            comp["total_import_occurrences"] = sum(counts.values())
        components.append(comp)

    result = {"method": "revision_aware", "components": components}
    if track_imports:
        seen: set[str] = set()
        import_log = []
        for position, r in enumerate(arrival, start=1):
            key = canonical(r)
            duplicate = key in seen
            seen.add(key)
            old = key in superseded_keys
            if old:
                code = "SUPERSEDED_IMPORT_RETAINED_IN_HISTORY"
                message = (
                    f"Import {position}: {r['export_id']} is superseded in the final reconciled set. "
                    "Its claim remains historical and cannot restore the older owner."
                )
            elif duplicate:
                code = "DUPLICATE_IMPORT_DEDUPLICATED"
                message = f"Import {position}: identical repeat of {r['export_id']} adds no claim or review."
            else:
                code = "IMPORT_RECORDED"
                message = f"Import {position}: recorded {r['export_id']} for {r['component_id']}."
            import_log.append({
                "position": position,
                "export_id": r["export_id"],
                "component_id": r["component_id"],
                "duplicate": duplicate,
                "reason_code": code,
                "message": message,
            })
        result["import_log"] = import_log
    return result


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="reconcile one CSV in the order its rows appear")
    parser.add_argument("--track-imports", action="store_true", help="include optional import counts and arrival log")
    args = parser.parse_args()
    if args.input:
        print(json.dumps(reconcile(load_csv(args.input), track_imports=args.track_imports), indent=2, sort_keys=True))
        return
    manifest = json.loads((INPUTS / "manifest.json").read_text(encoding="utf-8"))
    index = []
    for run in manifest:
        rows = load_csv(INPUTS / run["input"])
        by_id: dict[str, list[dict[str, str]]] = {}
        for row in rows:
            by_id.setdefault(row["export_id"], []).append(row)
        sequence = []
        for eid in run["sequence"]:
            if len(by_id.get(eid, [])) != 1:
                raise ValueError(f"manifest needs one unique row for {eid} in {run['input']}")
            sequence.append(by_id[eid][0])
        result = reconcile(sequence, track_imports=True)
        result.update(
            case=run["case"],
            run=run["run"],
            sequence="+".join(run["sequence"]),
            input_file="inputs/v0.2/" + run["input"],
        )
        out = OUTPUTS / f"{run['run']}.json"
        write_json(out, result)
        index.append(str(out.relative_to(ROOT)))
    write_json(OUTPUTS / "index.json", index)
    print(f"wrote {len(index)} v0.2 revision-aware outputs")


if __name__ == "__main__":
    main()
