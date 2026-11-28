"""Image sources: one file per family in sources/images/, named after it, read in the order of families.json."""

import json
from pathlib import Path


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
        for image in json.loads(path.read_text()) if path.exists() else []:
            if "family" in image:
                raise ValueError(f"{path.name}: {image.get('id')} names its family, given by the file name")
            images.append(dict(image, family=family))
    return images
