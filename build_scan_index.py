#!/usr/bin/env python3
"""Build PokePoke's scan packs: visual signatures and perceptual hashes of a
region's cards. Requires Pillow and NumPy.

A region's languages share their prints' art and TCGdex ids, so one pack
serves them all: an English card matches the Italian hashes (399 of 400 in
a test of 2026-12-10). The international pack holds the Italian cards, then
the English ones Italy never had.

Each card's image comes from TCGdex, or from TCGplayer's product photo when
TCGdex has none (all of Dragon Majesty, for one): the two give the same
signature, 0.99 apart at most.

Writes <output>/<region>.tsv.gz (id, signature) and <region>.hash.tsv.gz
(id, 256-bit pHash as 64 hex digits). The packs already there are kept:
only cards they lack are downloaded. --manifest lists each file's size and
SHA-256 for the app (scanPacksUri in lib/market_price_feeds.dart).

    python3 build_scan_index.py intl ja --output packs --cache /tmp/scan-cache \
        --manifest scan-packs.json
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import hashlib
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


# The pHash matches CardHash.kt: the top 60% of the card (art and name) on a
# 128x128 grid, its bottom 20% faded to the mean, 4x4 means, a 32x32 DCT-II,
# the 16x16 low frequencies without [0,0] plus [16,0], bits above the median.
HASH_TOP = .6
HASH_GRID = 128
HASH_FADE = round(HASH_GRID * .2)
_n = np.arange(32)
DCT = np.sqrt(2 / 32) * np.cos(np.pi * (2 * _n[None, :] + 1) * _n[:, None] / 64)
DCT[0] /= np.sqrt(2)


def phash_grid(image):
    """The card's top as the grid CardHash.kt samples from the camera."""
    image = image.convert("L")
    return np.asarray(image.resize(
        (HASH_GRID, HASH_GRID), Image.Resampling.BOX,
        box=(0, 0, image.width, image.height * HASH_TOP),
    ), dtype=np.float64)


def phash256(grid):
    grid = np.array(grid, dtype=np.float64)
    mean = grid.mean()
    ramp = np.linspace(1, 0, HASH_FADE)
    grid[-HASH_FADE:] = mean + (grid[-HASH_FADE:] - mean) * ramp[:, None]
    small = grid.reshape(32, 4, 32, 4).mean(axis=(1, 3))
    c = DCT @ small @ DCT.T
    values = np.append(c[:16, :16].ravel()[1:], c[16, 0])
    return np.packbits(values > np.median(values)).tobytes().hex().upper()


def json_response(url):
    with urlopen(url, timeout=20) as response:
        return json.load(response)


CARD_INDEX = "https://raw.githubusercontent.com/pamatechapps-png/pokepoke-prices/main/card-index.json"


def image_urls(row):
    """The card's images, the first source first."""
    source = row.get("image")
    if source and source.startswith("https://assets.tcgdex.net/"):
        yield f"{source}/low.webp"
        yield f"{source}/low.png"
    if product := row.get("tcgplayer"):
        yield f"https://tcgplayer-cdn.tcgplayer.com/product/{product}_in_400x400.jpg"


def load_card(row):
    card_id = row["id"]
    for url in image_urls(row):
        try:
            with urlopen(url, timeout=8) as response:
                with Image.open(BytesIO(response.read(400_000))) as image:
                    return card_id, f"{signature(image)}\t{phash256(phash_grid(image))}"
        except HTTPError as error:
            if error.code == 429:
                time.sleep(2)
        except (URLError, OSError):
            pass
    return card_id, None


def printed_cards(language, card_index=None):
    """TCGdex's cards with an image of their own or a TCGplayer product, but
    TCG Pocket's (digital only). card_index: card-index.json, read from the
    public repository when it is not a local file."""
    pocket = re.compile(r"^(?:A[0-9]+[a-z]?|B[0-9]+[a-z]?|P-[AB])$")
    path = Path(card_index or "card-index.json")
    index = json.loads(path.read_text()) if path.exists() else json_response(CARD_INDEX)
    cards = {}
    for row in json_response(f"https://api.tcgdex.net/v2/{language}/cards"):
        if pocket.fullmatch(row["id"].rsplit("-", 1)[0]):
            continue
        product = index["cards"].get(row["id"], {}).get("thirdParty", {}).get("tcgplayer")
        if row.get("image") or product:
            cards[row["id"]] = {**row, "tcgplayer": product}
    return list(cards.values())


# The card languages of each pack, the first one's print first.
REGIONS = {"intl": ("it", "en"), "ja": ("ja",)}
# Fewer cards means last week's pack was not found and TCGdex's images
# were down: such a pack is not written.
MIN_CARDS = {"intl": 20000, "ja": 3500}


def region_cards(*languages):
    """The cards of lists of rows, each id once, from the first list with it."""
    cards = {}
    for rows in languages:
        for row in rows:
            cards.setdefault(row["id"], row)
    return list(cards.values())


def read_pack(output, region):
    """{card id: "signature\thash"} of the pack already in [output]."""
    def rows(name):
        path = output / name
        if not path.exists():
            return {}
        return dict(line.split("\t") for line in gzip.decompress(path.read_bytes()).decode().splitlines())
    signatures, hashes = rows(f"{region}.tsv.gz"), rows(f"{region}.hash.tsv.gz")
    return {i: f"{signatures[i]}\t{hashes[i]}" for i in signatures.keys() & hashes.keys()}


def write_manifest(path, output, regions):
    """Each pack file's size and SHA-256; the date moves only when one changes."""
    files = {}
    for region in regions:
        for name in (f"{region}.tsv.gz", f"{region}.hash.tsv.gz"):
            body = (output / name).read_bytes()
            files[name] = {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    previous = json.loads(path.read_text()) if path.exists() else {}
    packs = {**previous.get("packs", {}), **files}
    if packs == previous.get("packs"):
        print("manifest unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    path.write_text(json.dumps({"date": day, "packs": packs}, indent=1, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regions", nargs="+", choices=REGIONS)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--output", type=Path, default=Path("packs"))
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    for region in args.regions:
        cards = region_cards(*(printed_cards(code) for code in REGIONS[region]))
        cache = args.cache / f"{region}.tsv"
        # Lines without a hash come from before the pHash: downloaded again.
        known = read_pack(args.output, region)
        if cache.exists():
            known.update((card_id, code) for card_id, code in (line.split("\t", 1) for line in
                         cache.read_text().splitlines()) if "\t" in code)
        pending = [row for row in cards if row["id"] not in known]
        print(f"{region}: {len(known)} known, {len(pending)} to download", flush=True)
        with cache.open("a", buffering=1) as journal, ThreadPoolExecutor(args.workers) as pool:
            for i, (card_id, code) in enumerate(pool.map(load_card, pending), 1):
                if code is not None:
                    known[card_id] = code
                    journal.write(f"{card_id}\t{code}\n")
                if i % 500 == 0:
                    print(f"{region}: {i}/{len(pending)}, {len(known)} signatures", flush=True)
        indexed = [(row["id"], *known[row["id"]].split("\t")) for row in cards if row["id"] in known]
        if len(indexed) < MIN_CARDS.get(region, 0):
            raise SystemExit(f"{region}: only {len(indexed)} cards, {MIN_CARDS[region]} expected")
        for name, column in ((f"{region}.tsv.gz", 1), (f"{region}.hash.tsv.gz", 2)):
            output = args.output / name
            rows = "".join(f"{entry[0]}\t{entry[column]}\n" for entry in indexed)
            output.write_bytes(gzip.compress(rows.encode(), mtime=0))
            print(f"{name}: {len(indexed)} indexed, {output.stat().st_size} bytes", flush=True)
    if args.manifest:
        write_manifest(args.manifest, args.output, args.regions)


if __name__ == "__main__":
    main()
