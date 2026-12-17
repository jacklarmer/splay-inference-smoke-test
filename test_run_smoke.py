"""Exercise the shipped CLI with a synthetic local HTTP server."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest


HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "test.jsonl"
CASES = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines()]
BY_PROMPT = {row["prompt"]: row for row in CASES}


@contextmanager
def mock_server(mixed=False, extra_cases=()):
    requests = []
    by_prompt = dict(BY_PROMPT)
    by_prompt.update({row['prompt']: row for row in extra_cases})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            payload = json.loads(body)
            requests.append((self.path, payload))
            case = by_prompt[payload["messages"][0]["content"]]
            expected = case["expected_output"]
            if mixed:
                replacement = {
                    "copy-04": "cafe\u0301-27",
                    "json-01": '{"ticket":"A-017","count":11,"ready":1}',
                    "json-02": '{"ticket":"B-062","count":22,"count":22,"ready":true}',
                    "json-03": 'Here: {"ticket":"C-103","count":33,"ready":false}',
                    "json-04": '{"ticket":"D-007","count":44,"ready":true,"extra":0}',
                    "json-05": '{"ready":true,"count":55,"ticket":"E-211"}',
                    "json-06": '{"ticket":"F-023","count":66.0,"ready":false}',
                    "json-07": '{"ticket":"G-314","count":NaN,"ready":true}',
                    "json-08": '["H-001",88,true]',
                    "lookup-02-long": "broken",
                }
                expected = replacement.get(case["id"], expected)
                if case["id"] == "calc-01":
                    # If the client follows this redirect, the extra path appears in requests.
                    self.send_response(307)
                    self.send_header("Location", "/unexpected")
                    self.end_headers()
                    return
                if case["id"] == "calc-02":
                    self.send_response(429)
                    self.end_headers()
                    return
                if case["id"] == "calc-03":
                    self.respond(b"not an API payload")
                    return
                if case["id"] == "calc-04":
                    self.respond(b'{"choices":[{"message":{"content":null}}]}')
                    return

            self.respond(json.dumps({
                "choices": [{"message": {"content": " \n" + expected + "\n "}}],
                "private_server_field": "server-metadata-sentinel",
            }).encode("utf-8"))

        def respond(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1/chat/completions", requests
        finally:
            server.shutdown()
            thread.join()


class SmokeTest(unittest.TestCase):
    def cli(self, endpoint, *extra):
        env = os.environ.copy()
        env.pop("SPLAY_SMOKE_API_KEY", None)
        return subprocess.run(
            [sys.executable, str(HERE / "run_smoke.py"), "--model", "model-name-sentinel",
             "--endpoint", endpoint, *extra],
            text=True, capture_output=True, env=env, timeout=20,
        )

    def test_all_passing_and_readable_report(self):
        with mock_server() as (endpoint, requests), tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "results.json"
            result = self.cli(endpoint, "--report", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            raw = path.read_text(encoding="utf-8")
            report = json.loads(raw)
            self.assertEqual(report["totals"], {"pass": 32, "fail": 0, "error": 0})
            self.assertEqual(len(report["groups"]), 5)
            self.assertEqual(len(report["lookup_pairs"]), 4)
            self.assertEqual(len(requests), 32)
            self.assertEqual(result.stdout.strip(), "32 passed, 0 failed, 0 errors")
            for url, payload in requests:
                self.assertEqual(url, "/v1/chat/completions")
                self.assertEqual(payload["model"], "model-name-sentinel")
                self.assertEqual(payload["temperature"], 0)
                self.assertEqual(payload["max_tokens"], 128)
                self.assertIs(payload["stream"], False)
            for example, case in zip(CASES, report["cases"]):
                self.assertEqual(set(case), {"id", "group", "status", "definition_sha256"})
                self.assertEqual(case["id"], example["id"])
                self.assertEqual(case["group"], example["group"])
                self.assertRegex(case["definition_sha256"], r"^[0-9a-f]{64}$")
            for private in ("server-metadata-sentinel", "model-name-sentinel", "127.0.0.1"):
                self.assertNotIn(private, raw)
            self.assertEqual(self.cli(endpoint, "--report", str(path)).returncode, 2)
            self.assertEqual(path.read_text(encoding="utf-8"), raw)
            self.assertEqual(len(requests), 32)

    def test_scoring_and_transport_are_distinct(self):
        with mock_server(mixed=True) as (endpoint, requests):
            result = self.cli(endpoint)
            self.assertEqual(result.returncode, 2, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["totals"], {"pass": 19, "fail": 9, "error": 4})
            rows = {row["id"]: row for row in report["cases"]}
            for example, reason in {
                "copy-04": "text_mismatch",
                "json-01": "json_mismatch",
                "json-02": "invalid_json",
                "json-03": "invalid_json",
                "json-04": "json_mismatch",
                "json-06": "json_mismatch",
                "json-07": "invalid_json",
                "json-08": "not_json_object",
                "calc-01": "http_307",
                "calc-02": "http_429",
                "calc-03": "invalid_api_response",
                "calc-04": "missing_text_content",
            }.items():
                self.assertEqual(rows[example]["reason"], reason)
            self.assertEqual(rows["json-05"]["status"], "pass")
            self.assertEqual(report["lookup_pairs"]["lookup-02"], {
                "lookup_short": "pass", "lookup_long": "fail",
            })
            self.assertEqual(len(requests), 32)
            self.assertTrue(all(path == "/v1/chat/completions" for path, _ in requests))

    def test_scoring_only_exits_one(self):
        with mock_server() as (endpoint, _), tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "case.jsonl"
            case = dict(CASES[0], expected_output="intentionally wrong")
            path.write_text(json.dumps(case) + "\n", encoding="utf-8")
            result = self.cli(endpoint, "--data", str(path))
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(json.loads(result.stdout)["totals"], {"pass": 0, "fail": 1, "error": 0})

    def test_fingerprints_and_strict_comparison_from_runner_reports(self):
        literal = dict(CASES[0])
        changed_prompt = dict(literal, prompt=literal["prompt"] + "\nStill copy it exactly.")
        changed_answer = dict(literal, expected_output="another synthetic answer")
        json_case = next(dict(case) for case in CASES if case["scoring"] == "json_object")
        reordered_literal = dict(reversed(list(literal.items())), description="ignored metadata")
        reordered_json = dict(json_case, expected_output=json.dumps(
            dict(reversed(list(json.loads(json_case["expected_output"]).items()))), indent=2,
        ))
        with mock_server(extra_cases=[changed_prompt]) as (endpoint, _), tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            reports = {}
            for name, rows, expected_exit in (
                ("reference", [literal, json_case], 0),
                ("reordered", [reordered_json, reordered_literal], 0),
                ("prompt", [changed_prompt, json_case], 0),
                ("answer", [changed_answer, json_case], 1),
            ):
                path = root / (name + ".jsonl")
                path.write_text(
                    "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                    encoding="utf-8",
                )
                report = root / (name + ".json")
                outcome = self.cli(endpoint, "--data", str(path), "--report", str(report))
                self.assertEqual(outcome.returncode, expected_exit, outcome.stderr)
                reports[name] = report
            encoded = json.loads(reports["reference"].read_text(encoding="utf-8"))
            self.assertRegex(encoded["cases"][0]["definition_sha256"], r"^[0-9a-f]{64}$")
            for name, expected_exit in (("reordered", 0), ("prompt", 2), ("answer", 2)):
                outcome = subprocess.run(
                    [sys.executable, str(HERE / "compare_reports.py"), str(reports["reference"]),
                     str(reports[name]), "--strict", "--json"],
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(outcome.returncode, expected_exit, outcome.stderr)
                comparison = json.loads(outcome.stdout)
                self.assertEqual(comparison["unverified_definitions"], 0)
                self.assertEqual(comparison["counts"]["regression"], 0)
                self.assertEqual(comparison["cases"]["noncomparable"], (
                    [{"id": literal["id"], "reason": "definition_changed"}] if expected_exit else []
                ))

    def test_non_loopback_credentials_and_query_are_rejected(self):
        for url in (
            "http://example.invalid/v1/chat/completions",
            "http://local:credential@127.0.0.1/v1/chat/completions",
            "http://127.0.0.1/v1/chat/completions?token=fake",
        ):
            with self.subTest(url=url):
                result = self.cli(url)
                self.assertEqual(result.returncode, 2)
                self.assertIn("loopback HTTP(S)", result.stderr)
                self.assertNotIn(url, result.stderr)


if __name__ == "__main__":
    unittest.main()
