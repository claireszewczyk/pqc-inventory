import ast
import copy
import hashlib
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import runner
import score
import revision_runner as rr
import revision_score as rs

METRICS = ["lost_links", "false_merges", "hidden_conflicts", "duplicate_reviews", "unexpected_reviews", "review_workload"]


def js(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def fixture(name):
    return rr.load_csv(ROOT / "inputs" / "v0.2" / f"{name}.csv")


def codes(comp):
    return [a["reason_code"] for a in comp["audit_trail"]]


class LegacyRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.copy = Path(cls.tmp.name) / "package"
        shutil.copytree(ROOT, cls.copy, ignore=shutil.ignore_patterns("__pycache__"))
        cls.run_outputs = []
        for script in ("runner.py", "score.py", "revision_runner.py", "revision_score.py"):
            result = subprocess.run(
                [sys.executable, "-B", str(cls.copy / script)],
                cwd=cls.tmp.name, text=True, capture_output=True, check=False,
            )
            if result.returncode:
                raise AssertionError(f"{script} failed:\n{result.stdout}\n{result.stderr}")
            cls.run_outputs.append(result.stdout)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_original_v01_files_are_byte_identical(self):
        for name, digest in js("tests/v0.1-sha256.json").items():
            with self.subTest(file=name):
                self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest)

    def test_regenerated_v01_outputs_and_scores_are_byte_identical(self):
        files = [n for n in js("tests/v0.1-sha256.json") if n.startswith(("outputs/", "scores/"))]
        self.assertEqual(len(files), 20)  # 18 outputs, index, and one score file
        for name in files:
            with self.subTest(file=name):
                self.assertEqual((self.copy / name).read_bytes(), (ROOT / name).read_bytes())

    def test_regenerated_v02_outputs_and_scores_are_identical(self):
        index = js("outputs/v0.2/index.json")
        self.assertEqual(len(index), 20)
        for name in index + ["outputs/v0.2/index.json", "scores/v0.2.json"]:
            with self.subTest(file=name):
                self.assertEqual((self.copy / name).read_bytes(), (ROOT / name).read_bytes())

    def test_all_18_legacy_outputs_and_six_metrics(self):
        index = js("outputs/index.json")
        scores = js("scores/scores.json")
        self.assertEqual(len(index), 18)
        self.assertEqual(len(scores), 18)
        score_map = {(s["case"], s["sequence"], s["method"]): s for s in scores}
        self.assertEqual(len(score_map), 18)
        for case in ("shared", "control"):
            exports = runner.load_exports(ROOT / "inputs" / f"{case}.csv")
            for sequence, order in {
                "A+B": ["A", "B"], "B+A": ["B", "A"], "A+B+A": ["A", "B", "A"]
            }.items():
                for method in ("primary_baseline", "display_name_join", "conflict_preserving"):
                    with self.subTest(case=case, sequence=sequence, method=method):
                        name = f"outputs/{case}__{sequence.replace('+', '_')}__{method}.json"
                        self.assertIn(name, index)
                        out = js(name)
                        expected = [0, 0, 0, 0, 0, 0]
                        if case == "shared":
                            if method == "conflict_preserving":
                                expected = [0, 0, 0, 0, 0, 1]
                            else:
                                expected = [0, 0, 1, 0, 0, 0]
                        elif method == "display_name_join":
                            expected = [0, 1, 0, 0, 0, 0]
                        stored = score_map[(case, sequence, method)]
                        self.assertEqual([stored[m] for m in METRICS], expected)
                        self.assertEqual(score.score_one(out), stored)
                        other_cid = "C1" if case == "shared" else "C2"
                        links = sorted(
                            (l["service_id"], l["source_component_id"])
                            for c in out["components"] for l in c["links"]
                        )
                        self.assertEqual(links, [("S1", "C1"), ("S2", other_cid)])
                        separate = case == "control" and method != "display_name_join"
                        self.assertEqual(len(out["components"]), 2 if separate else 1)
                        fresh = runner.METHODS[method](runner.replay(exports, order))
                        self.assertEqual(fresh["components"], out["components"])
                        for c in out["components"]:
                            if method == "conflict_preserving":
                                owners = {x["export_id"]: x["owner_claim"] for x in c["attributed_claims"]}
                                if c["output_component"] == "C1" and case == "control":
                                    self.assertEqual(owners, {"A": "Lee"})
                                elif c["output_component"] == "C2":
                                    self.assertEqual(owners, {"B": "Pat"})
                                elif case == "shared":
                                    self.assertEqual(owners, {"A": "Lee", "B": "Pat"})
                                    self.assertEqual(len(c["attributed_claims"]), 2)
                                self.assertEqual(
                                    c["conflict_status"],
                                    "unresolved" if case == "shared" else "none",
                                )
                            else:
                                expected_owner = "Pat" if sequence == "A+B" else "Lee"
                                if separate:
                                    expected_owner = "Lee" if c["output_component"] == "C1" else "Pat"
                                self.assertEqual(c["retained_owner_claim"], expected_owner)
                                self.assertEqual(c["discarded_history"], "unavailable")
                                self.assertEqual(c["conflict_status"], "not_reviewed")
                                self.assertNotIn("history", c)

    def test_new_method_on_legacy_inputs_keeps_conflicts_and_separate_ids(self):
        shared = rr.reconcile(rr.load_csv(ROOT / "inputs" / "shared.csv"))["components"]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["conflict_status"], "unresolved")
        self.assertEqual(len(shared[0]["reviews"]), 1)
        control = rr.reconcile(rr.load_csv(ROOT / "inputs" / "control.csv"))["components"]
        self.assertEqual([c["output_component"] for c in control], ["C1", "C2"])
        self.assertTrue(all(c["conflict_status"] == "none" for c in control))

    def test_runners_remain_separate_from_scoring_and_network(self):
        for name in ("runner.py", "revision_runner.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            tree = ast.parse(text)
            imports = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module.split(".")[0])
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    # Documentation can describe separation; executable path strings cannot load the key.
                    if node.value.startswith(("answer_key", "scores/")):
                        self.fail(f"{name} references scoring data")
            self.assertFalse(imports & {"score", "revision_score", "socket", "urllib", "http", "requests"})
        self.assertNotIn("answer_key", (ROOT / "runner.py").read_text(encoding="utf-8"))


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.rows = fixture("correction")
        self.a, self.b1, self.b2 = self.rows

    def one(self, rows, **kw):
        result = rr.reconcile(rows, **kw)
        self.assertEqual(len(result["components"]), 1)
        return result["components"][0]

    def assert_unresolved(self, comp, code):
        self.assertEqual(comp["conflict_status"], "unresolved")
        self.assertIsNone(comp["owner_claim"])
        self.assertEqual(len(comp["reviews"]), 1)
        self.assertIn(code, comp["reviews"][0]["reason_codes"])
        self.assertIn(code, codes(comp))

    def test_newer_export_explicitly_supersedes_older_owner(self):
        c = self.one(self.rows)
        self.assertEqual(c["owner_claim"], "Lee")
        self.assertEqual(c["conflict_status"], "resolved")
        self.assertEqual(c["reviews"], [])
        self.assertEqual(len(c["superseded_claims"]), 1)
        old = c["superseded_claims"][0]
        self.assertEqual((old["export_id"], old["owner_claim"], old["superseded_by"]), ("B1", "Pat", "B2"))
        self.assertIn("SUPERSEDED_BY_EXPLICIT_REVISION", codes(c))

    def test_every_arrival_permutation_with_late_replay(self):
        expected = rr.reconcile(self.rows)
        for perm in itertools.permutations(self.rows):
            for extra in ([], [self.b1], [self.a, self.b2, self.b1]):
                with self.subTest(order=[r["export_id"] for r in perm], extra=len(extra)):
                    self.assertEqual(rr.reconcile(list(perm) + extra), expected)
        late = self.one(self.rows + [self.b1], track_imports=True)
        self.assertEqual(late["links"], [
            {"service_id": "S1", "source_component_id": "C1"},
            {"service_id": "S2", "source_component_id": "C1"},
        ])
        self.assertEqual(late["distinct_historical_owner_claims"], ["Lee", "Pat"])

    def test_correction_before_predecessor_resolves_when_predecessor_arrives(self):
        self.assert_unresolved(self.one([self.a, self.b2]), "MISSING_PREDECESSOR")
        self.assertEqual(self.one([self.a, self.b2, self.b1])["conflict_status"], "resolved")

    def test_no_revision_evidence_leaves_conflict_visible(self):
        c = self.one(fixture("no_revision_evidence"))
        self.assert_unresolved(c, "CONFLICT_WITHOUT_EFFECTIVE_SUPERSESSION")
        self.assertEqual(c["distinct_active_owner_claims"], ["Lee", "Pat"])

    def test_newer_timestamp_alone_does_not_supersede(self):
        c = self.one(fixture("newer_without_replacement"))
        self.assert_unresolved(c, "CONFLICT_WITHOUT_EFFECTIVE_SUPERSESSION")
        self.assertEqual(c["superseded_claims"], [])

    def test_equal_timestamp_replacement_is_unresolved_and_deterministic(self):
        rows = fixture("equal_timestamp_replacement")
        first = rr.reconcile(rows)
        c = first["components"][0]
        self.assert_unresolved(c, "EQUAL_TIMESTAMP_CONFLICT")
        self.assertEqual(c["superseded_claims"], [])
        event = next(a for a in c["audit_trail"] if a["reason_code"] == "EQUAL_TIMESTAMP_CONFLICT"
                     and a["export_ids"] == ["B2", "B1"])
        self.assertEqual(event["deterministic_order"], ["B1", "B2"])
        for perm in itertools.permutations(rows):
            self.assertEqual(rr.reconcile(list(perm)), first)

    def test_equivalent_timezones_are_equal_instants(self):
        rows = fixture("equal_timestamp_independent")
        self.assertEqual(rows[0]["exported_at"], rows[1]["exported_at"])
        self.assert_unresolved(self.one(rows), "EQUAL_TIMESTAMP_CONFLICT")
        a = dict(self.a, exported_at="2026-01-01T05:00:00-05:00")
        c = self.one([self.a, a])
        self.assertEqual(len(c["history"]), 1)

    def test_competing_revisions_do_not_choose_a_winner(self):
        rows = fixture("branching_equal_timestamp")
        c = self.one(rows)
        self.assert_unresolved(c, "BRANCHING_SUPERSESSION")
        self.assertIn("EQUAL_TIMESTAMP_CONFLICT", c["reviews"][0]["reason_codes"])
        self.assertEqual(c["superseded_claims"], [])
        self.assertEqual(rr.reconcile(rows), rr.reconcile(list(reversed(rows))))
        rows[-1]["exported_at"] = "2026-01-01T10:20:00Z"
        c2 = self.one(rows)
        self.assert_unresolved(c2, "BRANCHING_SUPERSESSION")

    def test_duplicate_revision_numbers_are_unresolved(self):
        c = self.one(fixture("duplicate_revision"))
        self.assert_unresolved(c, "REVISION_NUMBER_CONFLICT")
        self.assertIn("EQUAL_TIMESTAMP_CONFLICT", codes(c))

    def test_revision_chain_and_numeric_revision_order(self):
        c = self.one(list(reversed(fixture("revision_chain"))))
        self.assertEqual(c["owner_claim"], "Kim")
        self.assertEqual({h["export_id"] for h in c["superseded_claims"]}, {"B1", "B2"})
        b2 = dict(self.b2, revision="9")
        b3 = dict(self.b2, export_id="B10", revision="10", replaces="B2",
                  exported_at="2026-01-01T10:20:00Z", owner_claim="Kim")
        self.assertEqual(self.one([b3, b2, self.b1])["owner_claim"], "Kim")

    def test_distinct_component_ids_with_same_display_name_stay_separate(self):
        result = rr.reconcile(fixture("different_components"))["components"]
        self.assertEqual([c["output_component"] for c in result], ["C1", "C2"])
        self.assertEqual([c["owner_claim"] for c in result], ["Lee", "Pat"])
        self.assertTrue(all(not c["reviews"] for c in result))

    def test_invalid_replacements_are_visible(self):
        cases = [
            (dict(self.b2, revision="1"), "REVISION_NUMBER_CONFLICT"),
            (dict(self.b2, source_id="Other"), "INVALID_SUPERSESSION"),
            (dict(self.b2, exported_at="2026-01-01T10:01:00Z"), "INVALID_SUPERSESSION"),
            (dict(self.b2, exported_at=""), "INVALID_SUPERSESSION"),
            (dict(self.b2, replaces="B2"), "INVALID_SUPERSESSION"),
        ]
        for changed, code in cases:
            with self.subTest(changed=changed):
                c = self.one([self.a, self.b1, changed])
                self.assert_unresolved(c, code)
                self.assertEqual(c["superseded_claims"], [])
        higher = dict(self.b1, revision="3")
        self.assert_unresolved(self.one([self.a, higher, self.b2]), "INVALID_SUPERSESSION")
        cross = rr.reconcile(fixture("cross_component"))["components"]
        self.assert_unresolved(cross[0], "CROSS_COMPONENT_SUPERSESSION")
        self.assertEqual(cross[1]["owner_claim"], "Pat")
        self.assert_unresolved(self.one(fixture("cross_source")), "INVALID_SUPERSESSION")

    def test_conflicting_reuse_of_export_id_preserves_both_records(self):
        changed = dict(self.b1, owner_claim="Kim")
        rows = [self.a, self.b1, self.b2, changed]
        c = self.one(rows)
        self.assert_unresolved(c, "EXPORT_ID_CONFLICT")
        self.assertEqual(len(c["history"]), 4)
        self.assertEqual(rr.reconcile(rows), rr.reconcile(list(reversed(rows))))
        other = dict(changed, component_id="C2")
        result = rr.reconcile([self.b1, other])["components"]
        self.assertEqual(len(result), 2)
        for comp in result:
            self.assert_unresolved(comp, "EXPORT_ID_CONFLICT")

    def test_links_from_superseded_records_are_preserved(self):
        b1 = dict(self.b1, service_id="S3")
        c = self.one([b1, self.b2, self.a])
        self.assertEqual(
            [(l["service_id"], l["source_component_id"]) for l in c["links"]],
            [("S1", "C1"), ("S2", "C1"), ("S3", "C1")],
        )

    def test_optional_import_tracking(self):
        rows = self.rows + [self.b1, self.a]
        plain = rr.reconcile(rows)
        tracked = rr.reconcile(rows, track_imports=True)
        c = tracked["components"][0]
        self.assertNotIn("import_log", plain)
        self.assertNotIn("import_occurrences", plain["components"][0])
        self.assertEqual(c["import_occurrences"], {"A": 2, "B1": 2, "B2": 1})
        self.assertEqual(c["contributing_export_ids"], ["A", "B1", "B2"])
        self.assertEqual(c["total_import_occurrences"], 5)
        self.assertEqual([x["reason_code"] for x in tracked["import_log"]][-2:], [
            "SUPERSEDED_IMPORT_RETAINED_IN_HISTORY", "DUPLICATE_IMPORT_DEDUPLICATED"
        ])
        self.assertEqual(c["reviews"], [])

    def test_input_is_not_mutated_and_empty_input_is_supported(self):
        original = copy.deepcopy(self.rows)
        rr.reconcile(self.rows, track_imports=True)
        self.assertEqual(self.rows, original)
        self.assertEqual(rr.reconcile([]), {"method": "revision_aware", "components": []})

    def test_malformed_records_are_rejected(self):
        bad = [
            dict(self.b1, revision="0"),
            dict(self.b1, revision="-1"),
            dict(self.b1, exported_at="2026-01-01T10:00:00"),
            dict(self.b1, exported_at="2026-02-30T10:00:00Z"),
            dict(self.b1, component_id=""),
            dict(self.b1, unexpected="x"),
        ]
        for row in bad:
            with self.subTest(row=row):
                with self.assertRaises(ValueError):
                    rr.reconcile([row])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(",".join(rr.FIELDS) + "\nA,A\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                rr.load_csv(path)
            path.write_text("wrong,header\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                rr.load_csv(path)

    def test_all_v02_fixture_scores_and_audit_explanations(self):
        manifest = js("inputs/v0.2/manifest.json")
        scores = js("scores/v0.2.json")
        key = js("answer_key/v0.2.json")
        self.assertEqual(len(manifest), 20)
        self.assertEqual(len(key), 12)
        self.assertEqual(len(scores), 20)
        resolved_runs = 0
        unresolved_runs = 0
        for run, stored in zip(manifest, scores):
            with self.subTest(run=run["run"]):
                out = js(f"outputs/v0.2/{run['run']}.json")
                self.assertEqual(stored, rs.score_one(out, key[run["case"]]))
                self.assertTrue(stored["passed"], stored["mismatches"])
                for metric in METRICS[:5]:
                    self.assertEqual(stored[metric], 0)
                states = {c["conflict_status"] for c in out["components"]}
                unresolved = "unresolved" in states
                unresolved_runs += int(unresolved)
                resolved_runs += int("resolved" in states)
                self.assertEqual(stored["review_workload"], int(unresolved))
                for c in out["components"]:
                    self.assertEqual(
                        [a["step"] for a in c["audit_trail"]],
                        list(range(1, len(c["audit_trail"]) + 1)),
                    )
                    for event in c["audit_trail"]:
                        self.assertTrue(event["reason_code"])
                        self.assertTrue(event["message"])
        self.assertEqual(resolved_runs, 5)
        self.assertEqual(unresolved_runs, 14)

    def test_scorer_detects_lost_links_and_hidden_conflicts(self):
        key = js("answer_key/v0.2.json")
        name = "no_revision_evidence__1__A_B1"
        out = js(f"outputs/v0.2/{name}.json")
        c = out["components"][0]
        c["links"].pop()
        c["reviews"] = []
        c["source_component_ids"].append("C2")
        result = rs.score_one(out, key["no_revision_evidence"])
        self.assertFalse(result["passed"])
        self.assertEqual(result["lost_links"], 1)
        self.assertEqual(result["hidden_conflicts"], 1)
        self.assertEqual(result["false_merges"], 1)

    def test_custom_csv_command_line(self):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "revision_runner.py"),
             "--input", str(ROOT / "inputs" / "shared.csv")],
            text=True, capture_output=True, check=True,
        )
        out = json.loads(result.stdout)
        self.assertEqual(out["components"][0]["conflict_status"], "unresolved")
        self.assertNotIn("import_log", out)


if __name__ == "__main__":
    unittest.main()
