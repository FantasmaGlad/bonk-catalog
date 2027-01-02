# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
"""Shape of the bench's boot proofs and vault coverage, checked before either enters the signed catalog."""

import re

from catalog.bench import FIRMWARE

DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
RUN = re.compile(r"\d{1,20}")
TEXT = re.compile(r"[A-Za-z0-9 .,()_-]{1,128}")
ROUTES = ("raw", "hybrid", "extract")
PLAIN_SIGNERS = ("windows_production_pca2011", "windows_uefi_ca2023", "unsigned")


def signer_ok(signer):
    if signer is None or signer in PLAIN_SIGNERS:
        return True
    if not isinstance(signer, dict) or len(signer) != 1:
        return False
    names = signer.get("microsoft_uefi_ca")
    if isinstance(names, list):
        return 0 < len(names) <= 8 and all(isinstance(name, str) and TEXT.fullmatch(name) for name in names)
    other = signer.get("other")
    return isinstance(other, str) and bool(TEXT.fullmatch(other))


def bench_run(address, repository):
    prefix = f"https://github.com/{repository}/actions/runs/"
    return isinstance(address, str) and address.startswith(prefix) and bool(RUN.fullmatch(address[len(prefix):]))


def proof_errors(proof, repository):
    if not isinstance(proof, dict) or set(proof) - {"firmware", "proved", "route", "secure_boot"}:
        yield "unknown fields"
        return
    firmware = proof.get("firmware", [])
    if not isinstance(firmware, list) or any(name not in FIRMWARE for name in firmware):
        yield f"firmware must be among {', '.join(FIRMWARE)}"
    proved = proof.get("proved")
    if proved is not None:
        if not isinstance(proved, dict) or not DATE.fullmatch(str(proved.get("date", ""))):
            yield "proved date must be YYYY-MM-DD"
        elif not bench_run(proved.get("bench"), repository):
            yield f"proved bench must be a run of {repository}"
    if proof.get("route") not in (None, *ROUTES):
        yield f"route must be among {', '.join(ROUTES)}"
    if not signer_ok(proof.get("secure_boot")):
        yield "secure boot signer has an unknown shape"


def coverage_errors(entry, vault_families):
    if not isinstance(entry, dict) or set(entry) - {"family", "checked"}:
        yield "unknown fields"
        return
    if entry.get("family") is not None and entry["family"] not in vault_families:
        yield "unknown vault family"
    if not DATE.fullmatch(str(entry.get("checked", ""))):
        yield "checked date must be YYYY-MM-DD"


def kept(entries, errors_of, label):
    """Entries of the right shape; each other one is left out and reported, never signed."""
    if not isinstance(entries, dict):
        return {}, [{"id": label, "error": "not a JSON object: nothing kept"}]
    good, failures = {}, []
    for image_id, entry in entries.items():
        errors = list(errors_of(entry))
        if errors:
            failures.append({"id": f"{label} {image_id}", "error": "; ".join(errors)})
        else:
            good[image_id] = entry
    return good, failures


def checked_proofs(proofs, repository):
    return kept(proofs, lambda proof: proof_errors(proof, repository), "boot proof")


def checked_coverage(coverage, vault_families):
    return kept(coverage, lambda entry: coverage_errors(entry, vault_families), "vault coverage")
