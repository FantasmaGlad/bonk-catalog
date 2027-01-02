#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest

from catalog.proofs import checked_coverage, checked_proofs, coverage_errors, proof_errors

REPO = "owner/bonk-catalog"
RUN = f"https://github.com/{REPO}/actions/runs/46006389572"


def proof(**fields):
    base = {"firmware": ["bios", "uefi"], "proved": {"date": "2026-11-27", "bench": RUN}, "route": "raw"}
    return dict(base, **fields)


class Proofs(unittest.TestCase):
    def test_each_proof_shape(self):
        cases = [
            (proof(), True),
            (proof(secure_boot={"microsoft_uefi_ca": ["Microsoft UEFI CA 2023"]}), True),
            (proof(secure_boot="unsigned"), True),
            (proof(secure_boot={"other": "Canonical Ltd. Master CA"}), True),
            ({"firmware": ["uefi"]}, True),
            (proof(firmware=["floppy"]), False),
            (proof(firmware="uefi"), False),
            (proof(proved={"date": "27/11/2026", "bench": RUN}), False),
            (proof(proved={"date": "2026-11-27", "bench": "https://github.com/other/repo/actions/runs/1"}), False),
            (proof(proved={"date": "2026-11-27", "bench": f"{RUN}/../../evil"}), False),
            (proof(route="dd"), False),
            (proof(secure_boot={"microsoft_uefi_ca": []}), False),
            (proof(secure_boot={"microsoft_uefi_ca": ["<script>"]}), False),
            (proof(secure_boot={"trusted": True}), False),
            (proof(extra=1), False),
            ("proved", False),
        ]
        for entry, valid in cases:
            self.assertEqual(not list(proof_errors(entry, REPO)), valid, entry)

    def test_each_coverage_shape(self):
        families = {"anaconda", "casper"}
        cases = [
            ({"family": "anaconda", "checked": "2026-11-27"}, True),
            ({"family": None, "checked": "2026-11-27"}, True),
            ({"family": "invented", "checked": "2026-11-27"}, False),
            ({"family": "casper"}, False),
            ({"family": "casper", "checked": "2026-11-27", "boot": True}, False),
            (["casper"], False),
        ]
        for entry, valid in cases:
            self.assertEqual(not list(coverage_errors(entry, families)), valid, entry)

    def test_a_bad_entry_is_left_out_and_reported(self):
        good, failures = checked_proofs({"a": proof(), "b": proof(route="dd")}, REPO)
        self.assertEqual(list(good), ["a"])
        self.assertEqual([failure["id"] for failure in failures], ["boot proof b"])

    def test_a_file_that_is_not_an_object_keeps_nothing(self):
        for data in ([], "x", None):
            good, failures = checked_coverage(data, {"casper"})
            self.assertEqual(good, {})
            self.assertEqual(len(failures), 1)


if __name__ == "__main__":
    unittest.main()
