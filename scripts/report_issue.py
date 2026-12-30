#!/usr/bin/env python3
import json
import re
import subprocess
import sys

TITLE = "Catalog sources failing"
MISMATCH_TITLE = "Catalog hashes not matching the publisher"
MISMATCH = ("does not match", "not signed by")
OUTAGE_DAYS = 3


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


def names_in(body):
    return set(re.findall(r"^- `([^`]*)`", body or "", re.MULTILINE))


def to_act_on(items):
    return [item for item in items if item.get("unreachable_days", OUTAGE_DAYS) >= OUTAGE_DAYS]


def issues_of(items, title):
    if title != TITLE:
        return {title: items}
    mismatch = [item for item in items if any(word in item.get("error", "") for word in MISMATCH)]
    return {TITLE: [item for item in items if item not in mismatch], MISMATCH_TITLE: mismatch}


def sync(title, items):
    found = json.loads(
        gh("issue", "list", "--state", "open", "--search", f'in:title "{title}"', "--json", "number,title,body")
    )
    issue = next((one for one in found if one["title"] == title), None)
    if items and issue:
        update(str(issue["number"]), issue["body"], items)
    elif items:
        gh("issue", "create", "--title", title, "--body-file", "-", stdin=body_of(items))
    elif issue:
        gh("issue", "close", str(issue["number"]))


def update(number, body, items):
    if (body or "").replace("\r\n", "\n").strip() != body_of(items):
        gh("issue", "edit", number, "--body-file", "-", stdin=body_of(items))
    known = names_in(body)
    added = [item for item in items if not names_in(body_of([item])) <= known]
    if added:
        gh("issue", "comment", number, "--body-file", "-", stdin=body_of(added))


def main():
    with open(sys.argv[1], encoding="utf-8") as report:
        items = json.load(report)
    for title, group in issues_of(to_act_on(items), sys.argv[2] if len(sys.argv) > 2 else TITLE).items():
        sync(title, group)


if __name__ == "__main__":
    main()
