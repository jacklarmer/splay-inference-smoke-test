#!/usr/bin/env python3
"""Compare two SPLAY smoke-test reports locally, without calling a model."""

import argparse
import json
from pathlib import Path
import re
import sys


VALID_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
VALID_SHA = re.compile(r"[0-9a-f]{64}")
STATUSES = ("pass", "fail", "error")
CATEGORIES = ("regression", "improvement", "unchanged", "api_error", "noncomparable")


def no_duplicate_keys(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def read_report(path):
    with path.open(encoding="utf-8") as handle:
        report = json.load(handle, object_pairs_hook=no_duplicate_keys)
    cases = report["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError
    indexed = {}
    for case in cases:
        id_, group, status = (case[key] for key in ("id", "group", "status"))
        definition = case.get("definition_sha256")
        if (
            not isinstance(id_, str) or not VALID_ID.fullmatch(id_) or id_ in indexed
            or not isinstance(group, str) or not group or status not in STATUSES
            or (definition is not None
                and (not isinstance(definition, str) or not VALID_SHA.fullmatch(definition)))
        ):
            raise ValueError
        indexed[id_] = (group, status, definition)
    return indexed


def compare(before, after, strict=False):
    result = {name: [] for name in CATEGORIES}
    unverified = 0
    for case_id in sorted(before.keys() | after.keys()):
        old, new = before.get(case_id), after.get(case_id)
        details = {"id": case_id}
        if old is None or new is None:
            category = "noncomparable"
            details["reason"] = "missing_baseline" if old is None else "missing_candidate"
        elif old[0] != new[0]:
            category = "noncomparable"
            details["reason"] = "group_changed"
        elif old[2] and new[2] and old[2] != new[2]:
            category = "noncomparable"
            details["reason"] = "definition_changed"
        elif strict and not (old[2] and new[2]):
            unverified += 1
            category = "noncomparable"
            details["reason"] = "definition_unverified"
        else:
            old_status, new_status = old[1], new[1]
            details.update(before=old_status, after=new_status)
            if not (old[2] and new[2]):
                unverified += 1
            if "error" in (old_status, new_status):
                category = "api_error"
            elif old_status == new_status:
                category = "unchanged"
            else:
                category = "regression" if old_status == "pass" else "improvement"
        result[category].append(details)
    return {
        "counts": {name: len(result[name]) for name in CATEGORIES},
        "unverified_definitions": unverified,
        "cases": result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--json", action="store_true", help="write structured summary to stdout")
    parser.add_argument("--strict", action="store_true",
                        help="require matching definition fingerprints for every compared case")
    args = parser.parse_args()

    before, after = None, None
    try:
        before = read_report(args.baseline)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        parser.error("baseline report is unreadable or invalid")
    try:
        after = read_report(args.candidate)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        parser.error("candidate report is unreadable or invalid")

    result = compare(before, after, strict=args.strict)
    counts = result["counts"]
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(", ".join(f"{counts[name]} {name.replace('_', ' ')}" for name in CATEGORIES))
        for category in CATEGORIES:
            if category != "unchanged":
                for detail in result["cases"][category]:
                    context = detail.get("reason") or f"{detail['before']} -> {detail['after']}"
                    print(f"  {category}: {detail['id']} ({context})")
        if result["unverified_definitions"]:
            print(
                f"Note: {result['unverified_definitions']} case definitions could not be verified. "
                + ("Regenerate both reports with a fingerprinting runner." if args.strict else
                   "Use reports from the same fixture revision.")
            )

    if counts["api_error"] or counts["noncomparable"]:
        return 2
    return int(counts["regression"] > 0)


if __name__ == "__main__":
    sys.exit(main())
