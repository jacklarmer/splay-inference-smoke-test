#!/usr/bin/env python3
"""Run the SPLAY synthetic cases against a loopback chat-completions API."""

import argparse
from collections import Counter, defaultdict
import hashlib
import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit


MAX_BODY_BYTES = 1_048_576
DATASET = Path(__file__).resolve().parent / "data" / "test.jsonl"
STATUSES = ("pass", "fail", "error")


def strict_json(text):
    def unique_object(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("invalid JSON constant")

    def finite_float(text):
        value = float(text)
        if not math.isfinite(value):
            raise ValueError("non-finite JSON number")
        return value

    return json.loads(
        text, object_pairs_hook=unique_object,
        parse_constant=invalid_constant, parse_float=finite_float,
    )


def same_json(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            same_json(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            same_json(a, b) for a, b in zip(actual, expected)
        )
    return actual == expected


def score(case, output):
    if case["scoring"] == "exact_text":
        return (True, "") if output.strip() == case["expected_output"] else (False, "text_mismatch")
    try:
        parsed = strict_json(output)
    except (ValueError, RecursionError):
        return False, "invalid_json"
    if not isinstance(parsed, dict):
        return False, "not_json_object"
    if not same_json(parsed, case["expected_object"]):
        return False, "json_mismatch"
    return True, ""


def definition_sha256(case):
    # Only scoring-relevant fields contribute. For JSON answers, object key order
    # and formatting are immaterial, while JSON types and list order still matter.
    definition = {
        key: case[key] for key in ("id", "group", "pair_id", "prompt", "scoring")
    }
    definition["expected_output"] = (
        case["expected_object"] if case["scoring"] == "json_object" else case["expected_output"]
    )
    canonical = json.dumps(definition, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(b"splay-smoke-definition-v1\0" + canonical.encode("ascii")).hexdigest()


def load_cases(path):
    required = ("id", "group", "pair_id", "prompt", "expected_output", "scoring")
    cases = []
    seen = set()
    pairs = defaultdict(set)
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = strict_json(line)
            if not isinstance(row, dict) or any(type(row.get(key)) is not str for key in required):
                raise ValueError
            if not all(row[k] for k in ("id", "group", "prompt")) or row["id"] in seen:
                raise ValueError
            if row["scoring"] == "json_object":
                row["expected_object"] = strict_json(row["expected_output"])
                if not isinstance(row["expected_object"], dict):
                    raise ValueError
            elif row["scoring"] != "exact_text":
                raise ValueError
            if row["pair_id"]:
                groups = pairs[row["pair_id"]]
                if row["group"] not in ("lookup_short", "lookup_long") or row["group"] in groups:
                    raise ValueError
                groups.add(row["group"])
            seen.add(row["id"])
            cases.append(row)
        except (ValueError, RecursionError):
            raise ValueError(f"invalid dataset row at line {line_number}") from None
    if not cases or any(len(groups) != 2 for groups in pairs.values()):
        raise ValueError("dataset is empty or has an incomplete lookup pair")
    return cases


def parse_endpoint(url):
    try:
        if any(char.isspace() for char in url):
            raise ValueError
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or "?" in url or "#" in url
            or not parsed.path.endswith("/chat/completions")
        ):
            raise ValueError
        host = parsed.hostname
        if host == "localhost":
            host = "127.0.0.1"
        if "%" in host or not ipaddress.ip_address(host).is_loopback:
            raise ValueError
        port = parsed.port
        if port == 0:
            raise ValueError
    except ValueError:
        raise ValueError("endpoint must be a loopback HTTP(S) URL ending in /chat/completions") from None
    return parsed.scheme, host, port, parsed.path


def complete(endpoint, model, prompt, timeout, max_tokens, api_key):
    scheme, host, port, path = endpoint
    connection_type = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    conn = connection_type(host, port, timeout=timeout)
    request = json.dumps({
        "model": model, "messages": [{"role": "user", "content": prompt}],
        "temperature": 0, "max_tokens": max_tokens, "stream": False,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        conn.request("POST", path, body=request, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            return None, f"http_{response.status}"
        body = response.read(MAX_BODY_BYTES + 1)
        if len(body) > MAX_BODY_BYTES:
            return None, "response_too_large"
    except TimeoutError:
        return None, "timeout"
    except (OSError, http.client.HTTPException):
        return None, "transport_error"
    except (ValueError, UnicodeError):
        return None, "request_error"
    finally:
        conn.close()

    try:
        envelope = json.loads(body)
        content = envelope["choices"][0]["message"]["content"]
    except (ValueError, TypeError, IndexError, KeyError, RecursionError):
        return None, "invalid_api_response"
    if not isinstance(content, str):
        return None, "missing_text_content"
    return content, ""


def run(cases, endpoint, args, api_key):
    results = []
    groups = defaultdict(Counter)
    pairs = defaultdict(dict)
    total = Counter()
    for case in cases:
        content, reason = complete(
            endpoint, args.model, case["prompt"], args.timeout, args.max_tokens, api_key,
        )
        if content is None:
            status = "error"
        else:
            passed, reason = score(case, content)
            status = "pass" if passed else "fail"

        result = {
            "id": case["id"], "group": case["group"], "status": status,
            "definition_sha256": definition_sha256(case),
        }
        if reason:
            result["reason"] = reason
        results.append(result)
        groups[case["group"]][status] += 1
        total[status] += 1
        if case["pair_id"]:
            pairs[case["pair_id"]][case["group"]] = status

    def counts(counter):
        return {status: counter[status] for status in STATUSES}

    return {
        "totals": counts(total),
        "groups": {name: counts(counter) for name, counter in sorted(groups.items())},
        "lookup_pairs": dict(sorted(pairs.items())),
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="model name as configured in the local server")
    parser.add_argument("--endpoint", default="http://127.0.0.1:8000/v1/chat/completions")
    parser.add_argument("--data", type=Path, default=DATASET, help="JSONL cases; use synthetic data only")
    parser.add_argument("--report", type=Path, help="save JSON to a new file; never appends or overwrites")
    parser.add_argument("--timeout", type=float, default=15, help="socket timeout in seconds")
    parser.add_argument("--max-tokens", type=int, default=128, help="requested output token limit")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0 or args.max_tokens <= 0:
        parser.error("timeout and max-tokens must be finite and positive")
    if not args.model.strip():
        parser.error("model name must not be empty")

    try:
        endpoint = parse_endpoint(args.endpoint)
        cases = load_cases(args.data)
    except (OSError, UnicodeError):
        parser.error("cannot read dataset as UTF-8")
    except ValueError as exc:
        parser.error(str(exc))
    api_key = os.environ.get("SPLAY_SMOKE_API_KEY", "")
    if api_key and (not api_key.isascii() or any(not 33 <= ord(c) <= 126 for c in api_key)):
        parser.error("SPLAY_SMOKE_API_KEY contains unsupported characters")

    if args.report is not None and args.report.exists():
        parser.error("report already exists; use a new path")
    report = run(cases, endpoint, args, api_key)
    if args.report is None:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        try:
            with args.report.open("x", encoding="utf-8") as handle:
                json.dump(report, handle, ensure_ascii=True, indent=2)
                handle.write("\n")
        except OSError:
            parser.error("cannot create report file")
        counts = report["totals"]
        print(f"{counts['pass']} passed, {counts['fail']} failed, {counts['error']} errors")
    return 2 if report["totals"]["error"] else int(report["totals"]["fail"] > 0)


if __name__ == "__main__":
    sys.exit(main())
