#!/usr/bin/env python3
"""Usage: bonk_sources.py <owner/name of Bonk> <output file>

Reads the vault families at the tag of Bonk's latest release: the catalog serves the families that
release knows, and no copy of them is kept in this repository.
"""

import json
import sys
from pathlib import Path

from catalogue.reseau import fetch_bytes

FAMILIES = "crates/bonk-core/src/vault/families.json"


def latest_tag(repository):
    return json.loads(fetch_bytes(f"https://api.github.com/repos/{repository}/releases/latest"))["tag_name"]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    repository, output = sys.argv[1], Path(sys.argv[2])
    tag = latest_tag(repository)
    families = json.loads(fetch_bytes(f"https://raw.githubusercontent.com/{repository}/{tag}/{FAMILIES}"))
    if not isinstance(families, list) or not families:
        sys.exit(f"ERROR Bonk {tag}: {FAMILIES} holds no family")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(families, indent=1) + "\n")
    print(f"Bonk {tag}: {len(families)} vault families")


if __name__ == "__main__":
    main()
