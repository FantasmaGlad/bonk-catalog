#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import report_issue

DOWN = {"id": "a", "error": "HTTP Error 404: Not Found"}
DIFFERS = {"id": "b", "error": "https://b/b.iso: does not match the publisher's sha256"}
UNSIGNED = {"id": "c", "error": "hash file not signed by ABCD"}


class Issues(unittest.TestCase):
    def test_a_hash_mismatch_goes_to_its_own_issue(self):
        self.assertEqual(
            report_issue.issues_of([DOWN, DIFFERS, UNSIGNED], report_issue.TITLE),
            {report_issue.TITLE: [DOWN], report_issue.MISMATCH_TITLE: [DIFFERS, UNSIGNED]},
        )

    def test_another_report_keeps_one_issue(self):
        update = {"family": "midnightbsd", "version": "4.1.0", "where": "https://m/"}
        self.assertEqual(report_issue.issues_of([update], "New versions"), {"New versions": [update]})

    def test_an_open_issue_is_edited_created_or_closed(self):
        for items, open_issues, expected in (
            ([DOWN], [{"number": 7, "title": "T", "body": "- `a` : HTTP Error 503"}], ["issue", "edit", "7"]),
            ([DOWN], [{"number": 7, "title": "T longer", "body": ""}], ["issue", "create", "--title", "T"]),
            ([], [{"number": 7, "title": "T", "body": ""}], ["issue", "close", "7"]),
        ):
            calls = []

            def gh(*args, stdin=None):
                calls.append(list(args))
                return json.dumps(open_issues) if args[:2] == ("issue", "list") else ""

            with mock.patch.object(report_issue, "gh", side_effect=gh):
                report_issue.sync("T", items)
            self.assertEqual(calls[-1][: len(expected)], expected)

    def synced(self, items, body=None):
        calls = []

        def gh(*args, stdin=None):
            calls.append((args[:3], stdin))
            found = [{"number": 7, "title": "T", "body": body}] if body is not None else []
            return json.dumps(found) if args[:2] == ("issue", "list") else ""

        with mock.patch.object(report_issue, "gh", side_effect=gh):
            report_issue.sync("T", items)
        return calls[1:]

    def test_a_new_failure_adds_a_comment_to_the_open_issue(self):
        self.assertEqual(
            self.synced([DOWN, DIFFERS], report_issue.body_of([DOWN])),
            [(("issue", "edit", "7"), report_issue.body_of([DOWN, DIFFERS])),
             (("issue", "comment", "7"), report_issue.body_of([DIFFERS]))],
        )

    def test_a_known_failure_is_updated_without_a_comment(self):
        later = dict(DOWN, error="HTTP Error 410: Gone")
        self.assertEqual(self.synced([later], report_issue.body_of([DOWN, DIFFERS])), [(("issue", "edit", "7"), report_issue.body_of([later]))])
        self.assertEqual(self.synced([DOWN], report_issue.body_of([DOWN]) + "\r\n"), [])

    def test_a_new_version_adds_a_comment(self):
        old, new = ({"family": "m", "version": v, "where": "https://m/"} for v in ("4.1", "4.2"))
        self.assertEqual(self.synced([old, new], report_issue.body_of([old]))[-1], (("issue", "comment", "7"), report_issue.body_of([new])))

    def test_a_report_too_long_for_an_issue_is_cut_and_says_so(self):
        many = [dict(DOWN, id=f"image-{n}", error="x" * 300) for n in range(500)]
        body = report_issue.body_of(many)
        shown = len(report_issue.names_in(body))
        self.assertLessEqual(len(body), 65536)
        self.assertGreater(shown, 150)
        self.assertTrue(body.endswith(f"\n{500 - shown} more, not shown: an issue holds 65536 characters."), body[-80:])
        self.assertEqual([call for call, _ in self.synced(many, body)], [])
        self.assertEqual(self.synced(many, "")[-1], (("issue", "comment", "7"), body.rsplit("\n", 1)[0]))
        self.assertLessEqual(len(report_issue.body_of([dict(DOWN, error="y" * 10**6), DIFFERS])), 65536)
        self.assertEqual(report_issue.names_in(report_issue.body_of([dict(DOWN, error="y" * 10**6), DIFFERS])), {"a", "b"})

    def test_a_publisher_out_of_reach_is_reported_from_the_third_day(self):
        items = [dict(DOWN, id=str(days), unreachable_days=days) for days in (0, 2, 3, 12)]
        self.assertEqual([item["id"] for item in report_issue.to_act_on(items + [DIFFERS])], ["3", "12", "b"])

    def test_an_outage_alone_opens_nothing_and_closes_what_was_repaired(self):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder, "failures.json")
            report.write_text(json.dumps([dict(DOWN, unreachable_days=1)]))
            with mock.patch.object(report_issue, "sync") as sync, mock.patch("sys.argv", ["report_issue.py", str(report)]):
                report_issue.main()
        self.assertEqual(sync.call_args_list, [mock.call(report_issue.TITLE, []), mock.call(report_issue.MISMATCH_TITLE, [])])

    def test_nothing_is_called_without_items_or_issue(self):
        with mock.patch.object(report_issue, "gh", return_value="[]") as gh:
            report_issue.sync("T", [])
        self.assertEqual(gh.call_count, 1)


if __name__ == "__main__":
    unittest.main()
