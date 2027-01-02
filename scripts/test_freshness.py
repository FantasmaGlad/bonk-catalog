#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest

from freshness import age_error

DAY = 24 * 3600


class Freshness(unittest.TestCase):
    def test_age_against_the_limit(self):
        cases = [
            ({"sequence": 1000}, 1000 + DAY, 2 * DAY, False),
            ({"sequence": 1000}, 1000 + 2 * DAY, 2 * DAY, False),
            ({"sequence": 1000}, 1001 + 2 * DAY, 2 * DAY, True),
            ({}, 0, 2 * DAY, True),
            ({"sequence": "1000"}, 0, 2 * DAY, True),
            ([], 0, 2 * DAY, True),
        ]
        for catalog, now, max_age, stale in cases:
            self.assertEqual(age_error(catalog, now, max_age) is not None, stale, (catalog, now))


if __name__ == "__main__":
    unittest.main()
