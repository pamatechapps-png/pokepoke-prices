#!/usr/bin/env python3
"""Build PokePoke's scan packs: visual signatures and perceptual hashes of a
region's cards. Requires Pillow and NumPy.

A region's languages share their prints' art and TCGdex ids, so one pack
serves them all: an English card matches the Italian hashes (399 of 400 in
a test of 2026-12-10). The international pack holds the Italian cards, then
the English ones Italy never had.

Each card's image comes from TCGdex, or from TCGplayer's product photo when
TCGdex has none (all of Dragon Majesty, for one): the two give the same
signature, 0.99 apart at most. A card with neither takes CardCorpus's
picture of its print (card-prints.json, tool/cardcorpus): 159 cards on
2026-12-11, SV-P promos and trainer kits mostly. Of 80 cards with a TCGdex
image too, the signatures scored 0.88 at least (0.999 median, the scanner
takes 0.70) and the pHashes were 36 bits apart at most (8 median), another
card's 84 at least. TCGdex has images for 4,010 of its 13,361 Japanese
cards: the others' products are TCGdex's own links (data-asia of a
cards-database checkout), then TCGplayer's Japanese singles of the same set
and number (TCGCSV's category 85, about 460 requests), 12,872 cards in all
on 2026-12-10.

Only TCGdex's cards are in the packs: the scanner offers catalog cards. On
2026-12-14 TCGdex had neither Pokémon TCG Classic (CLC, 003/034) nor
Legendary Collection's box toppers (S1-S4, CardCorpus's lc s1): framed, they
match their nearest reprint (#52).

Writes <output>/<region>.tsv.gz (id, signature) and <region>.hash.tsv.gz
(id, 256-bit pHash as 64 hex digits). The packs already there are kept:
only cards they lack are downloaded. --manifest lists each file's size and
SHA-256 for the app (scanPacksUri in lib/market_price_feeds.dart).

    python3 build_scan_index.py intl ja --output packs --cache /tmp/scan-cache \
        --manifest scan-packs.json --cards-database cards-database
"""
import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timezone
from functools import cache
import gzip
import hashlib
from io import BytesIO
import json
import re
from pathlib import Path
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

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
CARD_PRINTS = "https://raw.githubusercontent.com/pamatechapps-png/pokepoke-prices/main/card-prints.json"
CARDCORPUS = "https://img.cardcorpus.com/"
# CardCorpus lets us hash its pictures (email of 2026-12-11), a few at a time.
CARDCORPUS_SLOTS = threading.Semaphore(2)


def image_urls(row):
    """The card's images, the first source first."""
    source = row.get("image")
    if source and source.startswith("https://assets.tcgdex.net/"):
        yield f"{source}/low.webp"
        yield f"{source}/low.png"
    if product := row.get("tcgplayer"):
        yield f"https://tcgplayer-cdn.tcgplayer.com/product/{product}_in_400x400.jpg"
    if picture := row.get("cardcorpus"):
        yield f"{CARDCORPUS}s1/480/{picture}.avif"


def load_card(row):
    card_id = row["id"]
    for url in image_urls(row):
        try:
            with CARDCORPUS_SLOTS if url.startswith(CARDCORPUS) else nullcontext():
                with urlopen(Request(url, headers={"User-Agent": AGENT}), timeout=8) as response:
                    body = response.read(400_000)
            with Image.open(BytesIO(body)) as image:
                return card_id, f"{signature(image)}\t{phash256(phash_grid(image))}"
        except HTTPError as error:
            if error.code == 429:
                time.sleep(2)
        except (URLError, OSError):
            pass
    return card_id, None


def printed_cards(language, card_index=None, cards_database=None):
    """TCGdex's cards with an image of their own, a TCGplayer product or a
    CardCorpus picture, but TCG Pocket's (digital only). card_index:
    card-index.json, read from the public repository when it is not a local
    file. The Japanese cards' products come from cards_database's data-asia
    and TCGCSV instead."""
    pocket = re.compile(r"^(?:A[0-9]+[a-z]?|B[0-9]+[a-z]?|P-[AB])$")
    rows = [row for row in json_response(f"https://api.tcgdex.net/v2/{language}/cards")
            if not pocket.fullmatch(row["id"].rsplit("-", 1)[0])]
    if language == "ja":
        return linked_cards(rows, asia_products(cards_database), japan_products(japan_groups()),
                            card_pictures("data-asia"))
    path = Path(card_index or "card-index.json")
    index = json.loads(path.read_text()) if path.exists() else json_response(CARD_INDEX)
    return linked_cards(rows, {card_id: card.get("thirdParty", {}).get("tcgplayer")
                               for card_id, card in index["cards"].items()}, {}, card_pictures("data"))


@cache  # the intl pack's two languages share a folder
def card_pictures(folder, card_prints="card-prints.json"):
    """{TCGdex id: CardCorpus picture id} of a TCGdex folder's cards ("data",
    "data-asia"), from card-prints.json, read from the public repository when
    it is not a local file."""
    path = Path(card_prints)
    prints = json.loads(path.read_text()) if path.exists() else json_response(CARD_PRINTS)
    pictures = {}
    for card_id, (group, place) in prints["cards"][folder].items():
        _, _, picture, *_ = prints["groups"][group][place]
        if picture:
            pictures[card_id] = picture
    return pictures


def linked_cards(rows, linked, numbered, pictures):
    """The rows with their TCGplayer product (linked: {card id: product}, else
    numbered: {(set code, number): product}) and CardCorpus picture (pictures:
    {card id: picture id}), but those with neither an image, a product nor a
    picture."""
    cards = []
    for row in rows:
        set_id = row["id"].rsplit("-", 1)[0].lower()
        product = linked.get(row["id"]) or numbered.get((set_id, card_number(row.get("localId", ""))))
        picture = pictures.get(row["id"])
        if row.get("image") or product or picture:
            cards.append({**row, "tcgplayer": product, "cardcorpus": picture})
    return cards


TCGCSV = "https://tcgcsv.com"
AGENT = "PokePokePrices/1.0 (+https://github.com/pamatechapps-png/pokepoke-prices)"


def tcgcsv(path):
    """TCGCSV's JSON results, by its usage guidelines: a named User-Agent,
    100 ms between requests."""
    request = Request(TCGCSV + path, headers={"User-Agent": AGENT})
    try:
        with urlopen(request, timeout=60) as response:
            return json.load(response)["results"]
    finally:
        time.sleep(0.1)


def japan_groups():
    """[(group, products)] of TCGplayer's Japanese category, about 460."""
    def products(group):
        try:
            return tcgcsv(f"/tcgplayer/85/{group['groupId']}/products")
        except HTTPError as error:
            if error.code != 404:  # a group without products
                raise
            return []
    return [(group, products(group)) for group in tcgcsv("/tcgplayer/85/groups")]


def asia_products(checkout):
    """{card id: TCGplayer product} of TCGdex's Asian cards (data-asia of a
    cards-database checkout), the first variant's; {} without a checkout."""
    found = {}
    for set_file in Path(checkout).glob("data-asia/*/*.ts") if checkout else ():
        set_id = re.search(r"""\bid:\s*["']([^"']+)["']""", set_file.read_text(encoding="utf-8"))
        folder = set_file.with_suffix("")
        if not set_id or not folder.is_dir():
            continue
        for card_file in folder.glob("*.ts"):
            if product := re.search(r"\btcgplayer:\s*(\d+)", card_file.read_text(encoding="utf-8")):
                found[f"{set_id.group(1)}-{card_file.stem}"] = int(product.group(1))
    return found


# TCGplayer's Japanese groups whose name has no set code, by TCGdex set id.
# The neo and PMCG sets' products have no number: TCGdex's own link or none.
OLD_SETS = {
    "Pokemon VS": "VS1", "Pokemon Web": "web1", "ADV Expansion Pack": "ADV1",
    "Base Expansion Pack": "E1", "The Town on No Map": "E2", "Wind from the Sea": "E3",
    "Split Earth": "E4", "Mysterious Mountains": "E5",
    "Flight of Legends": "PCG1", "Clash of the Blue Sky": "PCG2",
    "Rocket Gang Strikes Back": "PCG3", "Golden Sky, Silvery Ocean": "PCG4",
    "Mirage Forest": "PCG5", "Holon Research Tower": "PCG6", "Holon Phantom": "PCG7",
    "Miracle Crystal": "PCG8", "Offense and Defense of the Furthest Ends": "PCG9",
}


def japan_products(groups):
    """{(set code, number): product id} of TCGplayer's Japanese singles, from
    [(group, products)] of TCGCSV's category 85: the set code is the group
    name's prefix ("SV8a: Terastal Fest ex", "SM4+" for TCGdex's "SM4p"),
    OLD_SETS, or the promos' number's suffix ("097/SV-P"). Of a number's
    prints, the base one: in the group's most common numbering ("001/742",
    not a deck's "001/023"), then without a pattern in its name ("(Master
    Ball Pattern)"). Other totals still count, TCGplayer mistypes some
    ("037/080" in an 83-card set)."""
    found = {}
    for group, products in groups:
        prefix, colon, _ = group["name"].partition(":")
        code = OLD_SETS.get(group["name"]) or (prefix.replace("+", "p") if colon else None)
        singles = []
        for product in products:
            number = next((field["value"] for field in product.get("extendedData", ())
                           if field["name"] == "Number"), "")
            number, _, total = number.partition("/")
            if number:
                singles.append((product, number, total.lstrip("0")))
        if not singles:
            continue
        common = Counter(total for _, _, total in singles).most_common(1)[0][0]
        # ponytail: a deck card whose number has no set print still gets a key;
        # none does on 2026-12-10. Drop such totals if one turns up wrong.
        for product, number, total in sorted(singles, key=lambda single: (
                single[2] != common, "(" in single[0]["name"], single[0]["productId"])):
            if total and not total.isdigit():
                found.setdefault((total.lower(), card_number(number)), product["productId"])
            elif code:
                found.setdefault((code.lower(), card_number(number)), product["productId"])
    return found


def card_number(text):
    """A number as TCGdex and TCGplayer both write it: "001" and "1" alike."""
    return int(text) if text.isdigit() else text.upper()


# The card languages of each pack, the first one's print first.
REGIONS = {"intl": ("it", "en"), "ja": ("ja",)}
# Fewer cards means last week's pack was not found and TCGdex's images
# were down, or (ja) TCGCSV or --cards-database was missing: such a pack is
# not written.
MIN_CARDS = {"intl": 20000, "ja": 10000}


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
    """Each pack file's size and SHA-256; the date moves only when one changes.
    The app takes a manifest only when its date is later than its own: a UTC
    time too, so a second run on the same day counts. A day without a time
    (before 2026-12-10) is written again."""
    files = {}
    for region in regions:
        for name in (f"{region}.tsv.gz", f"{region}.hash.tsv.gz"):
            body = (output / name).read_bytes()
            files[name] = {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    previous = json.loads(path.read_text()) if path.exists() else {}
    packs = {**previous.get("packs", {}), **files}
    if packs == previous.get("packs") and "T" in previous.get("date", ""):
        print("manifest unchanged")
        return
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path.write_text(json.dumps({"date": now, "packs": packs}, indent=1, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regions", nargs="+", choices=REGIONS)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--output", type=Path, default=Path("packs"))
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--cards-database", type=Path,
                        help="a TCGdex cards-database checkout: its Japanese cards' TCGplayer links")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    for region in args.regions:
        cards = region_cards(*(printed_cards(code, cards_database=args.cards_database)
                                for code in REGIONS[region]))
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
