"""Compact the saved TCGplayer days into the price history the app reads.

Each day of tcgplayer/ (collect.py) is a 1 MB archive of every field of
every product. The app's history keeps only the market price, so this
writes, from the day after the app's bundled archive:

- history/YYYY/YYYY-MM-DD.json.gz: {product: {printing: cents}}, about
  300 KB;
- history/YYYY/YYYY-MM.json.gz once a month is over: {"days": [...],
  "first": the first day, "changes": [{product: {printing: cents or
  null}} for each next day]}, a month in about 3 MB instead of 30 days.

Days missing from tcgplayer/ come from a third-party mirror of TCGCSV's
archive. Files already written are left as they are. Printings follow
printingKey in lib/price_archive.dart; one listed twice with different
prices is dropped, as the app does, and so is a market price far from the
day's listings (listed()).
"""
from datetime import date, timedelta
import gzip
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import urllib.error
import urllib.request

# The day after the app's bundled archive (assets/price-history).
FIRST = date(2026, 12, 4)
MIRROR = "https://raw.githubusercontent.com/landonrroy/pokefolio-data/main/data"
AGENT = "PokePokePrices/1.0 (+https://github.com/pamatechapps-png/pokepoke-prices)"


def printing(value):
    key = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return {
        "holo": "holofoil",
        "reverse": "reverse-holofoil",
        "reverse-holo": "reverse-holofoil",
        "first-edition": "1st-edition",
        "first-edition-holofoil": "1st-edition-holofoil",
    }.get(key, key)


def archive(root, day):
    """The day's archive: ours, else the third-party mirror's; None when
    neither has it."""
    ours = Path(root, "tcgplayer", str(day.year), f"prices-{day}.tar.gz")
    if ours.exists():
        return ours.read_bytes()
    request = urllib.request.Request(
        f"{MIRROR}/{day.year}/prices-{day}.tar.gz", headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def listed(row):
    """Whether the market price agrees with the day's listings: not under a
    third of the cheapest nor over one and a half times the dearest (a stale
    or odd sale otherwise). Same rule as listedMarketPrice in the app's
    lib/price_history.dart."""
    market, low, high = row.get("marketPrice"), row.get("lowPrice"), row.get("highPrice")
    if market is None or low is None or high is None:
        return True
    return low / 3 <= market <= high * 1.5


def prices(data):
    found, ambiguous = {}, set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as files:
        for member in files:
            parts = member.name.strip("/").split("/")
            if (not member.isfile() or len(parts) < 4 or parts[-1] != "prices"
                    or parts[-3] not in ("3", "85")):
                continue
            for row in json.load(files.extractfile(member))["results"]:
                value, subtype = row.get("marketPrice"), row.get("subTypeName")
                if not subtype or not value or value <= 0 or not listed(row):
                    continue
                cents = round(value * 100)
                key = (str(row["productId"]), printing(subtype))
                if cents <= 0 or key in ambiguous:
                    continue
                product = found.setdefault(key[0], {})
                if product.get(key[1], cents) != cents:
                    ambiguous.add(key)
                    del product[key[1]]
                else:
                    product[key[1]] = cents
    found = {product: values for product, values in found.items() if values}
    if not found:
        raise ValueError("no prices")
    return found


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode(), mtime=0))


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def changes(before, after):
    found = {}
    for product in before.keys() | after.keys():
        old, new = before.get(product, {}), after.get(product, {})
        diff = {key: new.get(key) for key in old.keys() | new.keys()
                if old.get(key) != new.get(key)}
        if diff:
            found[product] = diff
    return found


def month(root, first):
    """The month file of a month that is over, from its saved days."""
    target = Path(root, "history", str(first.year), f"{first:%Y-%m}.json.gz")
    if target.exists():
        return
    days, day = [], first
    while day.month == first.month:
        path = Path(root, "history", str(day.year), f"{day}.json.gz")
        if path.exists():
            days.append((str(day), read(path)))
        day += timedelta(days=1)
    if not days:
        return
    write(target, {
        "days": [day for day, _ in days],
        "first": days[0][1],
        "changes": [changes(a, b) for (_, a), (_, b) in zip(days, days[1:])],
    })
    print(f"{first:%Y-%m}: {len(days)} days")


def main(root=".", today=None):
    today = date.fromisoformat(today) if today else date.today()
    day = FIRST
    while day <= today:
        target = Path(root, "history", str(day.year), f"{day}.json.gz")
        if not target.exists() and (data := archive(root, day)):
            write(target, prices(data))
            print(f"{day}: saved")
        if day.day == 1 and day > FIRST:
            month(root, (day - timedelta(days=1)).replace(day=1))
        day += timedelta(days=1)


if __name__ == "__main__":
    main(*sys.argv[1:])
