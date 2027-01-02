#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
"""Usage: bonk_sources.py <owner/name of Bonk> <output directory>

Reads, at the tag of Bonk's latest release, the vault families it knows and the catalog keys it trusts:
vault-families.json and key-<n>.pub.pem in the output directory. No copy of either is kept here.
"""

import json
import re
import sys
from base64 import b64encode
from pathlib import Path

from catalog.network import fetch_bytes

FAMILIES = "crates/bonk-core/src/vault/families.json"
TRUSTED_KEYS = "crates/bonk-catalog/src/manifest/trusted-keys.txt"
ED25519_SPKI = bytes.fromhex("302a300506032b6570032100")
HEX_KEY = re.compile(r"[0-9a-f]{64}")


def trusted_keys(text):
    keys = [line.strip() for line in text.splitlines() if line.strip()]
    if not keys or not all(HEX_KEY.fullmatch(key) for key in keys):
        raise ValueError("trusted-keys.txt: one key of 64 lowercase hexadecimal digits per line")
    return keys


def pem_of(hex_key):
    body = b64encode(ED25519_SPKI + bytes.fromhex(hex_key)).decode()
    return f"-----BEGIN PUBLIC KEY-----\n{body}\n-----END PUBLIC KEY-----\n"


def key_files(folder):
    return sorted(Path(folder).glob("key-*.pub.pem"))


def latest_tag(repository):
    return json.loads(fetch_bytes(f"https://api.github.com/repos/{repository}/releases/latest"))["tag_name"]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    repository, output = sys.argv[1], Path(sys.argv[2])
    tag = latest_tag(repository)
    raw = f"https://raw.githubusercontent.com/{repository}/{tag}/"
    families = json.loads(fetch_bytes(raw + FAMILIES))
    if not isinstance(families, list) or not families:
        sys.exit(f"ERROR Bonk {tag}: {FAMILIES} holds no family")
    keys = trusted_keys(fetch_bytes(raw + TRUSTED_KEYS).decode())
    output.mkdir(parents=True, exist_ok=True)
    (output / "vault-families.json").write_text(json.dumps(families, indent=1) + "\n")
    for index, key in enumerate(keys):
        (output / f"key-{index}.pub.pem").write_text(pem_of(key))
    print(f"Bonk {tag}: {len(families)} vault families, {len(keys)} trusted keys")


if __name__ == "__main__":
    main()
