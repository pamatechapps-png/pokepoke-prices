#!/usr/bin/env python3
"""Build PokePoke visual signatures from TCGdex images. Requires Pillow and NumPy."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import gzip
from io import BytesIO
import json
import re
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import numpy as np
from PIL import Image

# The sampling windows and normalization match lib/scan_visual.dart.
SIDE = 12
WINDOWS = ((.06, .06, .94, .94), (.12, .16, .88, .53))


def signature(image):
    image = image.convert("L")
    words = bytearray()
    for left, top, right, bottom in WINDOWS:
        pixels = np.asarray(image.resize(
            (SIDE, SIDE), Image.Resampling.BOX,
            box=(left * image.width, top * image.height,
                 right * image.width, bottom * image.height),
        ), dtype=np.float64)
        centered = pixels - pixels.mean()
        norm = np.linalg.norm(centered)
        values = np.rint(centered * 380 / max(norm, 1)).clip(-127, 127)
        words.extend((values + 128).astype(np.uint8).tobytes())
    return base64.b64encode(words).decode("ascii")


def json_response(url):
    with urlopen(url, timeout=20) as response:
        return json.load(response)


def load_card(row):
    card_id, source = row["id"], row.get("image")
    if not source or not source.startswith("https://assets.tcgdex.net/"):
        return card_id, None
    for extension in ("webp", "png"):
        try:
            with urlopen(f"{source}/low.{extension}", timeout=8) as response:
                with Image.open(BytesIO(response.read(400_000))) as image:
                    return card_id, signature(image)
        except HTTPError as error:
            if error.code == 429:
                time.sleep(2)
        except (URLError, OSError):
            pass
    return card_id, None


def printed_cards(language):
    """TCGdex's cards with an image, but TCG Pocket's (digital only)."""
    pocket = re.compile(r"^(?:A[0-9]+[a-z]?|B[0-9]+[a-z]?|P-[AB])$")
    return list({
        row["id"]: row for row in json_response(f"https://api.tcgdex.net/v2/{language}/cards")
        if row.get("image") and not pocket.fullmatch(row["id"].rsplit("-", 1)[0])
    }.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="+", choices=("it", "en", "ja"))
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--output", type=Path, default=Path("assets/scan-index"))
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    for language in args.languages:
        cards = printed_cards(language)
        cache = args.cache / f"{language}.tsv"
        known = dict(line.split("\t", 1) for line in cache.read_text().splitlines()) if cache.exists() else {}
        pending = [row for row in cards if row["id"] not in known]
        print(f"{language}: {len(known)} cached, {len(pending)} to download", flush=True)
        with cache.open("a", buffering=1) as journal, ThreadPoolExecutor(args.workers) as pool:
            for i, (card_id, code) in enumerate(pool.map(load_card, pending), 1):
                if code is not None:
                    known[card_id] = code
                    journal.write(f"{card_id}\t{code}\n")
                if i % 500 == 0:
                    print(f"{language}: {i}/{len(pending)}, {len(known)} signatures", flush=True)
        output = args.output / f"{language}.tsv.gz"
        rows = [f"{row['id']}\t{known[row['id']]}\n" for row in cards if row["id"] in known]
        output.write_bytes(gzip.compress("".join(rows).encode(), mtime=0))
        print(f"{language}: {len(rows)} indexed, {output.stat().st_size} bytes", flush=True)


if __name__ == "__main__":
    main()
