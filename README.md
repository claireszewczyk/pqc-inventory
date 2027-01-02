# pqc-inventory

`pqc-inventory` v0.2 is an offline Python tool for reconciling inventory exports while preparing for a migration to post-quantum cryptography. It keeps track of which services depend on which components, preserves ownership conflicts for review, and records why an explicit correction resolved a conflict.

It runs locally with the Python standard library, with no dependencies, accounts, or network access. It was tested with Python 3.13. This is an experimental research prototype built for fictional CSV tables. It does not scan systems or discover existing cryptography.

## Quick start

Download or clone this repository and run the following commands from its root directory.

Two exports disagree about who owns component `C1`:

```csv
export_id,source_id,revision,exported_at,replaces,service_id,component_id,display_name,owner_claim
A,A,1,2026-01-01T10:00:00Z,,S1,C1,Quartz,Lee
B1,B,1,2026-01-01T10:05:00Z,,S2,C1,Quartz,Pat
```

Without a correction, the conflict remains open:

```bash
python3 revision_runner.py --input inputs/v0.2/no_revision_evidence.csv
```

The JSON output has `conflict_status` set to `unresolved`, `owner_claim` set to `null`, and a review item listing both claims. Both service dependencies, `S1` and `S2`, are retained.

Now add an explicit correction. The last row below says that `B2` replaces `B1` and names `Lee` as the owner:

```csv
export_id,source_id,revision,exported_at,replaces,service_id,component_id,display_name,owner_claim
A,A,1,2026-01-01T10:00:00Z,,S1,C1,Quartz,Lee
B1,B,1,2026-01-01T10:05:00Z,,S2,C1,Quartz,Pat
B2,B,2,2026-01-01T10:10:00Z,B1,S2,C1,Quartz,Lee
```

```bash
python3 revision_runner.py --input inputs/v0.2/correction.csv
```

The result is now `resolved`, with `owner_claim` set to `Lee`. The earlier claim naming `Pat` stays in the history, both service dependencies remain, and `audit_trail` explains the decision in plain language. This holds regardless of the order in which the rows arrive.

To also see how many times each export appeared, including repeated imports:

```bash
python3 revision_runner.py --input inputs/v0.2/correction.csv --track-imports
```

## Input format

Use one CSV row per exported record:

| Column | Meaning |
| --- | --- |
| `export_id` | Unique identifier for this exported record, such as `B1` or `B2` |
| `source_id` | Exporter that issued the record |
| `revision` | Revision number issued by that source |
| `exported_at` | Timestamp with a timezone, normalized to UTC |
| `replaces` | `export_id` of the earlier owner claim being replaced, or empty |
| `service_id` | Identifier of the service that depends on the component |
| `component_id` | Stable identifier used to match components |
| `display_name` | Human-readable component name; never used to merge components |
| `owner_claim` | Owner claimed by this export |

`revision_runner.py` also accepts the earlier five-column format (`export_id,service_id,component_id,display_name,owner_claim`) as unversioned input. See [inputs/shared.csv](inputs/shared.csv). Malformed structural input raises a `ValueError`.

## How decisions are made

- Records are joined only on `component_id`. Different components with the same display name stay separate.
- An owner claim is superseded only by an explicit replacement from the same source for the same component. The replacement must have a higher revision number and a strictly later timestamp.
- Neither arrival order nor a newer timestamp alone replaces a claim.
- Earlier claims remain in the history, and all service links are retained. Identical repeated imports are deduplicated.
- Ambiguous evidence, such as equal-time conflicts, competing replacements, or a missing earlier record, is left for review.
- Each component includes an audit trail with reason codes, plain-language explanations, and related export IDs.

See [README.txt](README.txt) for the full rules and the list of reason codes.

## Reproduce the benchmark

The following commands regenerate the bundled benchmark files in `outputs/` and `scores/`:

```bash
python3 runner.py
python3 score.py
python3 revision_runner.py
python3 revision_score.py
```

Run the test suite without changing the bundled files:

```bash
python3 -B -m unittest discover -s tests -v
```

The 26 tests regenerate both versions in a temporary directory and compare the results with the included files. The original benchmark compares three merging methods. In its shared-component case, the conflict-preserving method retains both owners' claims and opens one review, while the baseline hides the conflict. The version 0.2 benchmark includes 20 import sequences across 12 synthetic cases. All 20 outputs match the separate answer key.

Scoring measures `lost_links`, `false_merges`, `hidden_conflicts`, `duplicate_reviews`, `unexpected_reviews`, and `review_workload`. The reconciliation code never reads the answer key; only the scoring scripts and tests use it.

## Files

- `revision_runner.py`: current reconciliation tool.
- `runner.py`: original benchmark methods, retained for comparison.
- `score.py`, `revision_score.py`: separate benchmark scoring.
- `inputs/`: fictional CSV inputs and the benchmark manifest.
- `outputs/`: generated benchmark results.
- `answer_key/` and `scores/`: expected answers and scoring results.
- `tests/`: regression and revision tests.

## Limitations

The tool has been evaluated only on small fictional tables. It assumes that each exporter identifies its own revisions honestly and consistently. It does not verify inventory data, assess cryptographic algorithms, or decide which system should be migrated first. Reconciling competing branches of corrections remains a topic for a future version.

If this saves you an afternoon, leaving a star helps other people find the repo.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
