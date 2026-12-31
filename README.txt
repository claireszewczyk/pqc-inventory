PQC defensive inventory reconciliation — prototype v0.2
Author: Claire Szewczyk
Date: 31 Dec 2026
Design: paper design v0.3
SHA-256 of design v0.3: c3a94e292fef3a6cffc50148bf4f993f0a24f82b62fa57b987c5f09fbfd7a64c
Previous package: PQC-inventory-prototype-v0.1-Grok.zip
SHA-256 of v0.1: 04e35b27267ef7bfe1c6d2f048f52ee45f5400190cc77f5e19ffa93232ec86a5

Scope: defensive reconciliation of fictional inert tables only. Local CPU.
Python standard library; tested with Python 3.13.5. No network, paid APIs,
external dependencies, or personal data. Methods do not read answer_key/.
Scoring reads the answer key separately.

Run from this directory:
  python3 runner.py
  python3 score.py
  python3 revision_runner.py
  python3 revision_score.py
  python3 -B -m unittest discover -s tests -v

Reconcile a custom fictional CSV in its row order:
  python3 revision_runner.py --input inputs/v0.2/correction.csv
  python3 revision_runner.py --input inputs/v0.2/correction.csv --track-imports

Compatibility
runner.py, score.py, and all original input, output, score, and answer-key files
are byte-identical to v0.1. The original three methods retain their exact behavior.
tests/v0.1-sha256.json records those files. Tests regenerate both versions in a
temporary copy and compare the results.

Layout
- inputs/: original v0.1 CSVs; inputs/v0.2/: 12 new synthetic cases and manifest.json,
  which defines 20 import sequences.
- outputs/: original 18 method outputs; outputs/v0.2/: 20 revision-aware outputs.
- answer_key/: separate expected answers, used only for scoring and tests.
- scores/scores.json: original 18 score rows; scores/v0.2.json: 20 new score rows.
- tests/test_prototype.py: regression and revision tests.

v0.2 input
One CSV row per export:
export_id,source_id,revision,exported_at,replaces,service_id,component_id,display_name,owner_claim

Each export revision has its own export_id (B1, B2). source_id identifies the
exporter that issued it. The replaces field names the export_id of the earlier
owner claim being replaced. Timestamps must include a timezone and are normalized
to UTC. The original five-column v0.1 CSV is also accepted by the new runner as
unversioned input. Malformed structural input raises ValueError.

v0.2 rules
1. Join strictly on component_id. Display names never merge components.
2. Only an explicit replacement can supersede an owner claim. Both records must
   have the same component and source, the replacing revision must be numerically
   higher, and its export timestamp must be strictly later.
3. Arrival order and a newer timestamp alone never supersede a claim.
4. Superseded owner claims remain in history. All service links, including links
   from superseded records, are retained. Identical replays are deduplicated.
5. Equal timestamps, competing replacements, duplicate revision numbers,
   conflicting reuse of an export ID, missing predecessors, and invalid
   replacements leave an unresolved review. A conflict with no effective revision
   evidence also remains unresolved.
6. Canonical ordering is by UTC timestamp, export ID, numeric revision, and then
   the full record. This makes results and audit trails independent of arrival
   order. It is only a display and processing order: the first item never wins
   a conflict. Unresolved components have owner_claim null and one review.
7. Each component has an audit_trail with reason_code, a plain-language message,
   related export IDs, and whether the event requires review.

Reason codes
- SUPERSEDED_BY_EXPLICIT_REVISION: an explicit valid replacement was applied.
- RESOLVED_BY_EXPLICIT_REVISION: active owners agree after one or more replacements.
- NO_ACTIVE_CONFLICT: all claims agree and no replacement was applied.
- CONFLICT_WITHOUT_EFFECTIVE_SUPERSESSION / ACTIVE_OWNER_CONFLICT: active owners disagree.
- EQUAL_TIMESTAMP_CONFLICT: equal-time replacement or disagreeing equal-time claims.
- BRANCHING_SUPERSESSION: multiple exports claim to replace the same record.
- REVISION_NUMBER_CONFLICT: one source has different records for the same revision.
- EXPORT_ID_CONFLICT: the same export ID has different contents.
- AMBIGUOUS_SUPERSESSION: replacement involves an ambiguous export ID or revision.
- MISSING_PREDECESSOR: the named earlier export is absent.
- CROSS_COMPONENT_SUPERSESSION: the named earlier export belongs to another component.
- INVALID_SUPERSESSION: source, revision, or time does not support the replacement.
- REVIEW_REQUIRED: one unresolved review was opened.

Optional replay counts
Calling reconcile(..., track_imports=True), or using --track-imports, adds
import_occurrences and total_import_occurrences beside the deduplicated
contributing_export_ids, plus an import_log. These fields are off by default in
the library and custom CLI. The bundled v0.2 demonstration enables them. The
import log describes each import relative to the final reconciled set; arrival
order naturally affects that log and the counts, but not the canonical owner
decision. Original v0.1 outputs are unchanged, including the baseline rule that
discarded history remains unavailable.

Scoring
Both versions report six metrics: lost_links, false_merges, hidden_conflicts,
duplicate_reviews, unexpected_reviews, and review_workload. The original metric
definitions are unchanged. For v0.2, a required review is hidden if the review is
missing or the active claims or history do not match the answer key. The v0.2
scorer also checks the resulting owner, status, history, and required audit reason.

Observed local results
- v0.1 shared ID, primary baseline and display-name join: lost_links 0,
  false_merges 0, hidden_conflicts 1, review_workload 0. Retained owner is Pat for
  A+B, Lee for B+A and A+B+A.
- v0.1 shared ID, conflict-preserving: lost_links 0, false_merges 0,
  hidden_conflicts 0, review_workload 1. A+B+A keeps Lee from A and Pat from B.
- v0.1 control, primary baseline and conflict-preserving: all error counts 0.
- v0.1 control, display-name join: false_merges 1, lost_links 0, reviews 0.
- Original link pairs (S1, C1) and (S2, C2) remain available for scoring.
- v0.2: 20/20 outputs from 12 cases match the separate answer key. Across these
  outputs, lost_links, false_merges, hidden_conflicts, duplicate_reviews, and
  unexpected_reviews are all 0. There are 14 expected review items: one in each
  of 14 unresolved runs. Five runs are resolved by explicit revisions; one
  separate-component control run has no conflict.
- Full suite: 26 tests passed.

Review notes
What changed for a reviewer: an explicit correction resolves a dispute regardless
of arrival order, while the earlier disagreement remains readable.
Uncertainty: these are small fictional tables; the prototype assumes exporters
honestly and consistently identify their own revisions. It does not discover or
verify real inventory data.
Possible next question: should a later explicit revision be able to settle two
competing branches, and what evidence would a reviewer require?

Distribution
Licensed under the Apache License, Version 2.0. See LICENSE.
No third-party dependencies.
