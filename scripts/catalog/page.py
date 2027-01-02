# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import html
import time
from urllib.parse import unquote

from catalog.build import RUN_HOURS
from catalog.kept import STALE_DAYS
from catalog.checks import UNSUPPORTED
from catalog.coverage import is_iso


KEYS = "https://github.com/FantasmaGlad/Bonk/blob/main/crates/bonk-catalog/src/manifest/trusted-keys.txt"


CHANNEL_LABELS = {
    "lts": "Long-term support",
    "stable": "Current",
    "end_of_life": "End of life",
    "archive": "End of life, archived",
}


def newer_section(updates):
    if not updates:
        return ""
    e = html.escape
    items = "\n".join(
        f'<li>{e(u["family"])} {e(u["version"])}: <a href="{e(u["where"])}">{e(u["where"])}</a></li>'
        for u in updates
    )
    return f"<section>\n<h2>Newer releases at publishers</h2>\n<ul>\n{items}\n</ul>\n</section>"


def size_label(size):
    """Megabytes under a gigabyte: a 17 MB image is not shown as 0.0 GB."""
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{max(1, round(size / 1e6))} MB"


def note(text):
    return f'<span class="note">{html.escape(text)}</span>' if text else ""


def link_state(image):
    state, checked = image.get("status", "unknown"), image.get("checked")
    if state == "online":
        return ""
    return f"{state}, last read {checked}" if checked else state


def channel_cell(image):
    label = CHANNEL_LABELS[image["channel"]]
    return f"<strong>{label}</strong>" if image["channel"] in UNSUPPORTED else label


def system_cell(image):
    e = html.escape
    return f'<a href="{e(image["homepage"])}">{e(image["name"])}</a>{note(image.get("note"))}'


def download_cell(image):
    e = html.escape
    link = image.get("url") or image.get("official_page", "")
    label = unquote(link.rsplit("/", 1)[-1]) or link
    return f'<a href="{e(link)}" title="{e(label)}">{e(label)}</a>{note(link_state(image))}'


def starts_from(image, vault_names):
    if "url" not in image and "media" not in image:
        return "publisher's page only"
    drive = image.get("usb_boot", True) or image.get("hybrid", False)
    family = image.get("vault_family")
    routes = []
    if drive:
        medium = "SD card" if image.get("media") == "sd" else "USB drive"
        routes.append(f"{medium} (hybrid)" if image.get("hybrid") else medium)
    if image.get("media") == "optical" or is_iso(image):
        routes.append("disc")
    if image.get("vault") or (drive and family):
        routes.append(f"vault: {vault_names.get(family, family)}" if family else "vault")
    return ", ".join(routes)


def image_cells(image, vault_names):
    e = html.escape
    return {
        "System": system_cell(image),
        "Version": e(image["version"]),
        "Edition": e(image.get("edition", "")),
        "Architecture": e(image["arch"]),
        "Released": e(image["released"]),
        "Status": channel_cell(image),
        "Size": size_label(image["size_bytes"]) if "size_bytes" in image else "",
        "Starts from": e(starts_from(image, vault_names), quote=False),
        "Download": download_cell(image),
    }


def image_row(image, vault_names):
    cells = image_cells(image, vault_names).items()
    return "<tr>" + "".join(f'<td data-label="{name}">{cell}</td>' for name, cell in cells) + "</tr>"


def base_section(title, images, vault_names):
    head = "".join(f"<th>{name}</th>" for name in image_cells(images[0], vault_names))
    rows = "\n".join(image_row(image, vault_names) for image in images)
    return (
        f"<section>\n<h2>{html.escape(title)}</h2>\n<table>\n<thead><tr>{head}</tr></thead>\n"
        f"<tbody>\n{rows}\n</tbody>\n</table>\n</section>"
    )


def base_sections(catalog):
    """One table per base, in the taxonomy's order, then bases it does not name."""
    names = {family["id"]: family for family in catalog["families"]}
    vault_names = {family["id"]: family["name"] for family in catalog.get("vault_families", [])}
    bases = {base["id"]: base["en"] for base in catalog.get("taxonomy", {}).get("bases", [])}
    present = {family["category"] for family in catalog["families"]}
    sections = []
    for category in [base for base in bases if base in present] + sorted(present - bases.keys()):
        images = [
            image
            for image in catalog["images"]
            if image["family"] in names and names[image["family"]]["category"] == category
        ]
        if images:
            sections.append(base_section(bases.get(category, category), images, vault_names))
    return sections


def summary(catalog):
    """ISOs a vault family starts, and ISOs in the catalog."""
    isos = [image for image in catalog["images"] if is_iso(image)]
    return sum(bool(image.get("vault_family")) for image in isos), len(isos)


def counted(number, one, many):
    return f"{number} {one if number == 1 else many}"


def content(catalog):
    images = catalog["images"]
    files = sum("url" in image for image in images)
    return ", ".join((
        f"{counted(files, 'image', 'images')} to download",
        f"{counted(len(images) - files, 'entry', 'entries')} with the publisher's page only",
        counted(len(catalog["families"]), "system", "systems"),
    ))


def links(catalog):
    states = [image.get("status") for image in catalog["images"]]
    return (
        f"{states.count('online')} online, {states.count('stale')} stale; read every {RUN_HOURS} hours. "
        "A stale image, marked under its link, could not be read at the last run: it keeps its last verified link "
        "and is removed as soon as its publisher no longer serves the same file, "
        f"or removed after {STALE_DAYS} days without a good read"
    )


def facts(catalog):
    day = lambda unix: time.strftime("%Y-%m-%d", time.gmtime(unix))
    recognized, isos = summary(catalog)
    entries = (
        ("Catalog", '<a href="/v2/catalog.json">/v2/catalog.json</a>'),
        ("Updates", '<a href="/v2/updates.json">/v2/updates.json</a> (newer releases at publishers, outside the catalog)'),
        ("Signature", '<a href="/v2/catalog.json.sig">/v2/catalog.json.sig</a> (Ed25519, over the exact bytes)'),
        ("Keys", f'<a href="{KEYS}">trusted-keys.txt</a> (in Bonk)'),
        ("Published", day(catalog["sequence"])),
        ("Expires", day(catalog["expires_unix"])),
        ("Content", content(catalog)),
        ("Status", "Current and Long-term support: offered by the publisher. End of life: support has ended. "
                   "Archived: served by the publisher's archive"),
        ("Starts from", "a USB drive, an SD card, a disc or a Bonk vault, with the family that boots it there. Hybrid: written with --mode hybrid"),
        ("Vault", f"a Bonk vault recognizes the structure of {recognized} of {isos} ISO images, "
                  "read weekly by the published Bonk"),
        ("Links", links(catalog)),
    )
    items = "\n".join(f"<dt>{name}</dt><dd>{text}</dd>" for name, text in entries)
    return f"<section>\n<h2>API</h2>\n<dl>\n{items}\n</dl>\n</section>"


TITLE = "Bonk image catalog"
SUMMARY = "Signed list of bootable images, linked to their publishers or to mirrors the publishers name."
ADDRESS = "https://catalog.bonk-os.app/"
PREVIEW = {
    "og:type": "website",
    "og:site_name": "Bonk",
    "og:title": TITLE,
    "og:description": SUMMARY,
    "og:url": ADDRESS,
    "og:locale": "en_US",
    "og:image": f"{ADDRESS}share.png",
    "og:image:type": "image/png",
    "og:image:width": "1280",
    "og:image:height": "640",
    "og:image:alt": TITLE,
}


def preview_tags():
    return "\n".join(f'<meta property="{name}" content="{html.escape(value)}">' for name, value in PREVIEW.items())


def index_page(catalog, updates=()):
    sections = "\n".join(base_sections(catalog))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title>
<meta name="description" content="{SUMMARY}">
<link rel="canonical" href="{ADDRESS}">
{preview_tags()}
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/logo.png">
<link rel="stylesheet" href="/site.css">
</head>
<body>
<main>
<header>
<h1>Bonk image catalog</h1>
<p class="lead">Signed list of bootable images. Every link points to the publisher or to a mirror the publisher names.</p>
</header>
{facts(catalog)}
{newer_section(updates)}
{sections}
</main>
<footer>
<p><a href="https://bonk-os.app">bonk-os.app</a> · <a href="https://bonk-os.app/images/">Systems</a> · <a href="https://packages.bonk-os.app">packages</a> · <a href="https://security.bonk-os.app">security</a> · <a href="https://discord.bonk-os.app">discord</a> · <a href="https://github.com/FantasmaGlad/bonk-catalog">GitHub</a></p>
</footer>
</body>
</html>
"""
