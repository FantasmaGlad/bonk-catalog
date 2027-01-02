#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
"""Build the signed image catalog from the official sources.

Each source names where a publisher lists its image: the link and the hash are read there, never typed by
hand. When the publisher gives no SHA-256, it is computed from the file, checked with the signature or the
other hash the publisher gives, if any, and computed again when one of these, the address or the size
changes. A publisher that serves no direct file is listed with its download page.

A source that fails is reported and keeps its last published entry, marked stale, for thirty days at most.
The entry leaves at once when its server answers twice that the file is gone, or serves a file of another
size. An image so changed returns with a new hash, or once its file is proved to give the published one. An
answer under 1 MiB, or under a hundredth of the published size, is a message and not an image: it is never
published, and it removes nothing. A failure of one publisher never stops the reading of the others.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import grub

from bonk_sources import key_files
from catalog.bench import bench_errors
from catalog.build import build, previous_catalog
from catalog.checks import source_errors
from catalog.hashes import hash_url
from catalog.image_sources import image_sources
from catalog.keyring import expiring_keys
from catalog.page import index_page
from catalog.proofs import checked_coverage, checked_proofs
from catalog.provenance import provenance_errors
from catalog.watch import newer_releases


def copy_icons(root, families, output):
    hashes = {}
    (output / "icons").mkdir(parents=True, exist_ok=True)
    for family in families:
        source = root / "sources/icons" / family["icon"]
        hashes[family["icon"]] = hashlib.sha256(source.read_bytes()).hexdigest()
        shutil.copyfile(source, output / "icons" / family["icon"])
    return hashes


def add_grub(catalog, output, previous, failures):
    error = None
    try:
        catalog["grub"], error = grub.prepare(output, previous.get("grub"))
    except (grub.GrubError, OSError, subprocess.CalledProcessError) as failure:
        error = str(failure)
    if error:
        failures.append({"id": "grub", "error": error})
    today = time.strftime("%Y-%m-%d", time.gmtime())
    report = grub.status_report(catalog.get("grub"), output, error, today)
    (output.parent / "grub.json").write_text(json.dumps(report, indent=1) + "\n")


def write_site(root, output, catalog, sources, failures):
    """The catalog in its folder, signed later; the page and the reports at the root."""
    (output / "catalog.json").write_text(json.dumps(catalog, indent=1) + "\n")
    updates = newer_releases(sources, catalog["images"])
    (output / "updates.json").write_text(json.dumps(updates, indent=1) + "\n")
    page = index_page(catalog, updates)
    for target in (output.parent, output):
        (target / "index.html").write_text(page)
    for asset in ("site.css", "logo.png", "share.png", "robots.txt", "sitemap.xml"):
        shutil.copyfile(root / "page" / asset, output.parent / asset)
    (output.parent / "failures.json").write_text(json.dumps(failures, indent=1) + "\n")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("site/v2"))
    parser.add_argument(
        "--previous", action="append", help="address of the catalog published so far; the first that answers"
    )
    parser.add_argument(
        "--no-compute",
        action="store_true",
        help="check links only: do not download images to compute a missing hash",
    )
    parser.add_argument("--grub", action="store_true", help="add GRUB for the vault (built or reused)")
    parser.add_argument("--proofs", type=Path, help="boot proofs written by the weekly bench")
    parser.add_argument("--coverage", type=Path, help="vault families of the ISOs, measured by the weekly bench")
    parser.add_argument(
        "--bonk",
        type=Path,
        required=True,
        help="vault families and trusted keys of Bonk's latest release, written by bonk_sources.py",
    )
    parser.add_argument(
        "--repository",
        default=os.environ.get("GITHUB_REPOSITORY"),
        help="owner/name whose bench runs a boot proof must cite",
    )
    return parser.parse_args()


def bench_data(args, vault_families):
    """Boot proofs and vault coverage of the right shape; the bench branch is not trusted blindly."""
    if args.proofs and not args.repository:
        sys.exit("--proofs needs --repository or GITHUB_REPOSITORY")
    proofs, proof_failures = checked_proofs(json.loads(args.proofs.read_text()), args.repository) if args.proofs else ({}, [])
    families = {family["id"] for family in vault_families}
    coverage, coverage_failures = (
        checked_coverage(json.loads(args.coverage.read_text()), families) if args.coverage else ({}, [])
    )
    return (proofs, coverage), proof_failures + coverage_failures


def invalid(errors):
    for error in errors:
        print(f"INVALID {error}", file=sys.stderr)
    return bool(errors)


def main():
    args = arguments()

    root = Path(__file__).resolve().parent.parent
    sources = image_sources(root)
    families = json.loads((root / "sources/families.json").read_text())
    taxonomy = json.loads((root / "sources/taxonomy.json").read_text())
    bench = json.loads((root / "sources/bench.json").read_text())
    hash_sites = json.loads((root / "sources/hash-sites.json").read_text())
    errors = source_errors(families, sources, taxonomy) + provenance_errors(sources, hash_sites)
    if invalid(errors + list(bench_errors(bench, {source["id"] for source in sources}))):
        return 1
    hashes = copy_icons(root, families, args.output)
    previous = previous_catalog(args.previous, key_files(args.bonk))
    if previous is None:
        print("no previous catalog could be read: its entries and hashes would be lost", file=sys.stderr)
        return 1
    vault_families = json.loads((args.bonk / "vault-families.json").read_text())
    proofs, proof_failures = bench_data(args, vault_families)
    catalog, failures = build(
        sources, families, hashes, previous, int(time.time()),
        (lambda *_, **__: "0" * 64) if args.no_compute else hash_url,
        *proofs,
    )
    failures += proof_failures + expiring_keys()
    catalog["taxonomy"] = taxonomy
    catalog["vault_families"] = vault_families
    if args.grub:
        add_grub(catalog, args.output, previous, failures)
    if not any("url" in image for image in catalog["images"]):
        print("no image could be read: nothing to publish", file=sys.stderr)
        return 1
    write_site(root, args.output, catalog, sources, failures)
    for failure in failures:
        print(f"FAILED {failure['id']}: {failure['error']}", file=sys.stderr)
    print(f"{len(catalog['images'])} images, {len(failures)} failures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
