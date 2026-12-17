"""Exercise the offline comparator CLI with synthetic reports."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().with_name("compare_reports.py")
HASH_A = "a" * 64
HASH_B = "b" * 64


def row(id_, status, group="literal_copy", digest=None):
    result = {"id": id_, "group": group, "status": status}
    if digest:
        result["definition_sha256"] = digest
    return result


class CompareTests(unittest.TestCase):
    def cli(self, baseline, candidate, *flags):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root) / f"contract-{i}.json" for i in range(2)]
            for path, rows in zip(paths, (baseline, candidate)):
                path.write_text(rows if isinstance(rows, str) else json.dumps({
                    "cases": rows,
                    "unknown_metadata": "sensitive-sentinel-not-for-output",
                    "totals": {"pass": 999},
                }), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(SCRIPT), *map(str, paths), *flags],
                capture_output=True, text=True, timeout=10,
            )

    def test_legacy_report_regression_and_improvement_exit_one(self):
        result = self.cli(
            [row("a", "pass"), row("b", "fail")],
            [row("b", "pass"), row("a", "fail")], "--json",
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["counts"], {
            "regression": 1, "improvement": 1, "unchanged": 0,
            "api_error": 0, "noncomparable": 0,
        })
        self.assertEqual(report["unverified_definitions"], 2)
        self.assertEqual(report["cases"]["regression"], [
            {"id": "a", "before": "pass", "after": "fail"},
        ])
        self.assertNotIn("sensitive-sentinel", result.stdout + result.stderr)
        self.assertNotIn("999", result.stdout)

    def test_error_and_coverage_are_not_regressions(self):
        before = [
            row("error", "pass"), row("gone", "fail"),
            row("hash", "pass", digest=HASH_A), row("group", "pass"),
            row("regression", "pass"),
        ]
        after = [
            row("error", "error"), row("added", "pass"),
            row("hash", "fail", digest=HASH_B), row("group", "fail", group="small_arithmetic"),
            row("regression", "fail"),
        ]
        result = self.cli(before, after, "--json")
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["counts"]["api_error"], 1)
        self.assertEqual(report["counts"]["regression"], 1)
        self.assertEqual(report["cases"]["noncomparable"], [
            {"id": "added", "reason": "missing_baseline"},
            {"id": "gone", "reason": "missing_candidate"},
            {"id": "group", "reason": "group_changed"},
            {"id": "hash", "reason": "definition_changed"},
        ])

    def test_matching_optional_digests_do_not_warn(self):
        result = self.cli(
            [row("a", "fail", digest=HASH_A), row("b", "pass", digest=HASH_B)],
            [row("a", "pass", digest=HASH_A), row("b", "pass", digest=HASH_B)],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1 improvement", result.stdout)
        self.assertNotIn("could not be verified", result.stdout)

    def test_reads_legacy_json_and_warns_in_human_output(self):
        result = self.cli([row("a", "pass")], [row("a", "pass")])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Use reports from the same fixture revision.", result.stdout)

    def test_strict_refuses_legacy_cases_without_digests(self):
        result = self.cli(
            [row("a", "pass"), row("b", "pass", digest=HASH_B)],
            [row("a", "fail", digest=HASH_A), row("b", "pass", digest=HASH_B)],
            "--strict", "--json",
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["unverified_definitions"], 1)
        self.assertEqual(report["counts"]["regression"], 0)
        self.assertEqual(report["counts"]["unchanged"], 1)
        self.assertEqual(report["cases"]["noncomparable"], [
            {"id": "a", "reason": "definition_unverified"},
        ])

    def test_invalid_input_does_not_print_report_values_or_paths(self):
        for candidate in (
            "this report contains sensitive-sentinel",
            '{"cases":[{"id":"a","id":"b","group":"x","status":"pass"}]}',
            [row("a", "pass"), row("a", "fail")],
            [row("a", "unknown-sensitive-sentinel")],
            [row("malicious\nsensitive-sentinel", "pass")],
            [row("a", "pass", digest="sensitive-sentinel")],
        ):
            with self.subTest(candidate=candidate):
                result = self.cli([row("a", "pass")], candidate)
                self.assertEqual(result.returncode, 2)
                self.assertIn("candidate report is unreadable or invalid", result.stderr)
                self.assertNotIn("sensitive-sentinel", result.stderr)
                self.assertNotIn("contract-1.json", result.stderr)


if __name__ == "__main__":
    unittest.main()
