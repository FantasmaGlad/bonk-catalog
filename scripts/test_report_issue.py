#!/usr/bin/env python3
import json
import unittest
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
            ([DOWN], [{"number": 7, "title": "T"}], ["issue", "edit", "7"]),
            ([DOWN], [{"number": 7, "title": "T longer"}], ["issue", "create", "--title", "T"]),
            ([], [{"number": 7, "title": "T"}], ["issue", "close", "7"]),
        ):
            calls = []

            def gh(*args, stdin=None):
                calls.append(list(args))
                return json.dumps(open_issues) if args[:2] == ("issue", "list") else ""

            with mock.patch.object(report_issue, "gh", side_effect=gh):
                report_issue.sync("T", items)
            self.assertEqual(calls[-1][: len(expected)], expected)

    def test_nothing_is_called_without_items_or_issue(self):
        with mock.patch.object(report_issue, "gh", return_value="[]") as gh:
            report_issue.sync("T", [])
        self.assertEqual(gh.call_count, 1)


if __name__ == "__main__":
    unittest.main()
