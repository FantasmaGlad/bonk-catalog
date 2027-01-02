# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
"""Image sources: one file per family in sources/images/, named after it, read in the order of families.json.

A source with `variants` stands for one image per variant: each variant's fields are added to the source, and
`${key}` in any text of the source is replaced by that variant's value. `${` never occurs in a valid pattern.
"""

import json
import re
from pathlib import Path

PLACEHOLDER = re.compile(r"\$\{([a-z_]+)\}")


def fill(value, variant, where):
    if isinstance(value, dict):
        return {key: fill(item, variant, where) for key, item in value.items()}
    if isinstance(value, list):
        return [fill(item, variant, where) for item in value]
    if not isinstance(value, str):
        return value

    def substitute(match):
        if match[1] not in variant:
            raise ValueError(f"{where}: no variant value for ${{{match[1]}}}")
        return str(variant[match[1]])

    return PLACEHOLDER.sub(substitute, value)


def expand(source, where):
    variants = source.get("variants")
    if variants is None:
        return [source]
    if not isinstance(variants, list) or not variants or not all(isinstance(v, dict) for v in variants):
        raise ValueError(f"{where}: variants must be a non-empty list of objects")
    template = {key: value for key, value in source.items() if key != "variants"}
    images = []
    for variant in variants:
        if {"variants", "family"} & variant.keys():
            raise ValueError(f"{where}: a variant cannot set variants or family")
        image = fill(template, variant, where)
        image.update(variant)
        images.append(image)
    return images


def image_sources(root):
    root = Path(root)
    families = [family["id"] for family in json.loads((root / "sources/families.json").read_text())]
    folder = root / "sources/images"
    unknown = sorted({path.stem for path in folder.glob("*.json")} - set(families))
    if unknown:
        raise ValueError(f"sources/images: no family named {', '.join(unknown)}")
    images = []
    for family in families:
        path = folder / f"{family}.json"
        for source in json.loads(path.read_text()) if path.exists() else []:
            if "family" in source:
                raise ValueError(f"{path.name}: {source.get('id')} names its family, given by the file name")
            where = f"{path.name}: {source.get('id')}"
            images += [dict(image, family=family) for image in expand(source, where)]
    return images
