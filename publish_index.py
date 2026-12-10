#!/usr/bin/env python3
"""Write index.json: what the mirror publishes, for the app to download only
what changed (lib/market_price_feeds.dart).

    {"files": {name: sha256}, "days": {archive: last day}}

The single JSON files at the root by SHA-256; the dated archives
(tcgplayer, history, cardmarket) by their last day, since a saved day never
changes. Derived from the files alone, so every workflow can write it again
after pulling the others' work (publish.sh): none overwrites another's.

    python3 publish_index.py
"""
import hashlib
import json
from pathlib import Path
import re

ARCHIVES = ("tcgplayer", "history", "cardmarket")
DAY = re.compile(r"(\d{4}-\d{2}-\d{2})\.(?:tar|json)\.gz$")


def mirror_index(root):
    root = Path(root)
    files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
             for path in sorted(root.glob("*.json")) if path.name != "index.json"}
    days = {}
    for archive in ARCHIVES:
        found = [match.group(1) for path in (root / archive).glob("*/*.gz")
                 if (match := DAY.search(path.name))]
        if found:
            days[archive] = max(found)
    return {"files": files, "days": days}


if __name__ == "__main__":
    Path("index.json").write_text(json.dumps(mirror_index("."), indent=1, sort_keys=True) + "\n")
