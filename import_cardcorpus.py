"""Backfill September–December 2026 Cardmarket prices from CardCorpus once.

Run only after CardCorpus has agreed to the download and republication (#46).
"""
import argparse
from datetime import date, timedelta
import gzip
import json
import math
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zipfile import ZipFile

INDEX = "https://pokemon.cardcorpus.com/v1/index.json"
USER_AGENT = "PokePokePrices/1.0"
FIRST_DAY = date(2026, 9, 9)
GUIDE_FIRST_DAY = date(2026, 12, 9)
SHARDS = 4


def write_new(target, payload):
    """Publish a complete file and leave any existing copy in place."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as pending:
        temporary = Path(pending.name)
    try:
        encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
        temporary.write_bytes(gzip.compress(encoded, mtime=0))
        try:
            os.link(temporary, target)
        except FileExistsError:
            return False
        return True
    finally:
        temporary.unlink()


def marketplace_sets(snapshot):
    with ZipFile(snapshot) as archive:
        prefix = next(name for name in archive.namelist() if name.endswith("/v1/index.json"))
        prefix = prefix.removesuffix("index.json")
        for set_id in json.loads(archive.read(prefix + "marketplaces.json"))["sets"]:
            cards = json.loads(archive.read(f"{prefix}marketplaces/{set_id}.json"))["cards"]
            yield set_id, cards


def cardmarket_variants(card):
    return {
        variant_id: (str(link["product"]), "foil" if link.get("reverseHolo") else "normal")
        for variant_id, markets in card.get("variants", {}).items()
        if (link := markets.get("cardmarket"))
    }


def import_history(snapshot, root, load_history):
    """Read marketplace mappings and fill the mirror's missing daily files."""
    root = Path(root)
    destinations = {}
    for offset in range((GUIDE_FIRST_DAY - FIRST_DAY).days):
        day = (FIRST_DAY + timedelta(days=offset)).isoformat()
        target = root / "cardmarket" / day[:4] / f"{day}.json.gz"
        if not target.exists():
            destinations[day] = target
    if not destinations:
        return

    daily = {day: {} for day in destinations}
    for set_id, cards in marketplace_sets(snapshot):
        for card_id, card in cards.items():
            variants = cardmarket_variants(card)
            if variants and (history := load_history(set_id, card_id)) is not None:
                collect(daily, variants, history)
        print(f"{set_id}: processed", flush=True)

    conflicts = 0
    for day, entries in daily.items():
        prices = {}
        for (product, printing), cents in entries.items():
            if cents is None:
                conflicts += 1
            else:
                prices.setdefault(product, {})[printing] = cents
        if prices and write_new(destinations[day], prices):
            print(f"{day}: {len(prices)} products")
    if conflicts:
        print(f"Skipped {conflicts} daily product prices with conflicting values")


def collect(daily, variants, history):
    for variant, key in variants.items():
        series = history["copies"].get(variant, {}).get("cardmarket")
        if series is None:
            continue
        for day, value in zip(history["days"], series, strict=True):
            if day not in daily or value is None or value <= 0:
                continue
            cents = round(value * 100)
            if cents <= 0:
                continue
            entries = daily[day]
            # A product can price several cards. Equal observations agree;
            # if they differ, leave that product and printing absent.
            if entries.setdefault(key, cents) != cents:
                entries[key] = None


def fetch_json(url):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def download_history(url, pause):
    delays = (pause, max(pause, 5), max(pause, 15))
    for attempt, delay in enumerate(delays, start=1):
        time.sleep(delay)
        try:
            return fetch_json(url)
        except (URLError, TimeoutError, ConnectionError) as error:
            if isinstance(error, HTTPError):
                if error.code == 404:
                    return None
                if error.code < 500:
                    raise
            if attempt == len(delays):
                raise


def cardmarket_history(history):
    """Keep the Cardmarket series for the authorized dates in shared caches."""
    if history is None:
        return None
    first, end = FIRST_DAY.isoformat(), GUIDE_FIRST_DAY.isoformat()
    days = history["days"]
    indexes = [index for index, day in enumerate(days) if first <= day < end]
    copies = {}
    for variant, prices in history["copies"].items():
        if (series := prices.get("cardmarket")) is not None:
            if len(series) != len(days):
                raise ValueError(f"{variant}: Cardmarket series and days have different lengths")
            retained = [series[index] for index in indexes]
            if any(price is not None for price in retained):
                copies[variant] = {"cardmarket": retained}
    return {"days": [days[index] for index in indexes], "copies": copies}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True, help="Mirrored CardCorpus dataset zip")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Price mirror repository root")
    parser.add_argument("--cache", type=Path, required=True, help="Local history cache for resuming")
    parser.add_argument("--pause", type=float, help="Seconds between uncached requests")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--download-shard", type=int, choices=range(SHARDS),
                      help="Download one shard to the cache")
    mode.add_argument("--offline", action="store_true", help="Build days from the complete cache")
    args = parser.parse_args()
    if not args.offline and (args.pause is None or not math.isfinite(args.pause) or args.pause <= 0):
        parser.error("--pause must be a positive number of seconds")

    template = None if args.offline else fetch_json(INDEX)["prices"]["history"]

    def load_history(set_id, card_id):
        cached = args.cache / quote(set_id, safe="") / (quote(card_id, safe="") + ".json.gz")
        if cached.exists():
            with gzip.open(cached, "rt") as source:
                return json.load(source)
        if args.offline:
            raise FileNotFoundError(f"Missing history for {set_id}/{card_id}: {cached}")
        url = template.format(set=quote(set_id, safe="/"), card=quote(card_id, safe=""))
        history = cardmarket_history(download_history(url, args.pause))
        write_new(cached, history)
        return history

    if args.download_shard is None:
        import_history(args.snapshot, args.root, load_history)
    else:
        cards = ((set_id, card_id) for set_id, rows in marketplace_sets(args.snapshot)
                 for card_id, card in rows.items() if cardmarket_variants(card))
        count = 0
        for index, (set_id, card_id) in enumerate(cards):
            if index % SHARDS == args.download_shard:
                load_history(set_id, card_id)
                count += 1
                if count % 500 == 0:
                    print(f"Shard {args.download_shard}: {count} histories", flush=True)
        print(f"Shard {args.download_shard}: {count} histories")


if __name__ == "__main__":
    main()
