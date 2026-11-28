#!/usr/bin/env python3
"""Usage: freshness.py <catalog.json address> <maximum age in seconds>

Fails when the published catalog was built longer ago than the maximum age, or cannot be read.
"""

import json
import sys
import time
import urllib.request


def age_error(catalog, now, max_age):
    built = catalog.get("sequence") if isinstance(catalog, dict) else None
    if not isinstance(built, int):
        return "no build time in the catalog"
    if now - built > max_age:
        hours = (now - built) // 3600
        return f"catalog built {hours} h ago, more than {max_age // 3600} h: publication has stopped"
    return None


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    request = urllib.request.Request(sys.argv[1], headers={"User-Agent": "bonk-catalog"})
    with urllib.request.urlopen(request, timeout=60) as response:
        catalog = json.load(response)
    error = age_error(catalog, int(time.time()), int(sys.argv[2]))
    if error:
        sys.exit(f"ERROR {error}")
    print("OK catalog is fresh")


if __name__ == "__main__":
    main()
