#!/usr/bin/env python3
import json
import subprocess
import sys

TITLE = "Catalog sources failing"
MISMATCH_TITLE = "Catalog hashes not matching the publisher"
MISMATCH = ("does not match", "not signed by")


def gh(*args, stdin=None):
    return subprocess.run(
        ["gh", *args], input=stdin, text=True, capture_output=True, check=True
    ).stdout


def body_of(items):
    return "\n".join(
        f"- `{item['id']}` : {item['error']}" if "error" in item
        else f"- `{item['family']} {item['version']}` : {item['where']}"
        for item in items
    )


def issues_of(items, title):
    if title != TITLE:
        return {title: items}
    mismatch = [item for item in items if any(word in item.get("error", "") for word in MISMATCH)]
    return {TITLE: [item for item in items if item not in mismatch], MISMATCH_TITLE: mismatch}


def sync(title, items):
    found = json.loads(
        gh("issue", "list", "--state", "open", "--search", f'in:title "{title}"', "--json", "number,title")
    )
    issue = next((item["number"] for item in found if item["title"] == title), None)
    if items and issue:
        gh("issue", "edit", str(issue), "--body-file", "-", stdin=body_of(items))
    elif items:
        gh("issue", "create", "--title", title, "--body-file", "-", stdin=body_of(items))
    elif issue:
        gh("issue", "close", str(issue))


def main():
    with open(sys.argv[1], encoding="utf-8") as report:
        items = json.load(report)
    for title, group in issues_of(items, sys.argv[2] if len(sys.argv) > 2 else TITLE).items():
        sync(title, group)


if __name__ == "__main__":
    main()
