"""Mirror today's public Cardmarket Pokémon price guide.

Cardmarket publishes only the current day. When its createdAt changes, this
writes the whole guide gzipped as cardmarket-guide.json.gz, for the workflow
to upload as the cardmarket-latest release asset the app reads
(lib/market_price_feeds.dart), and cardmarket-guide.json with its createdAt
and SHA-256: committed, it puts the guide in index.json.

It also saves the trend of every product as cardmarket/YYYY/YYYY-MM-DD.json.gz
({product: {printing: cents}}, printings 'normal' from trend and 'foil' from
trend-holo), the format the app reads in lib/price_history.dart. A day already
saved is left as it is.
"""
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import urllib.request

GUIDE = ("https://downloads.s3.cardmarket.com/productCatalog/priceGuide/"
         "price_guide_6.json")


def publish(raw, root="."):
    """Writes the files of guide [raw] in [root]; whether it is a new one."""
    root = Path(root)
    guide = json.loads(raw)
    created = guide["createdAt"]
    day = datetime.strptime(created, "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc).date().isoformat()
    prices = {}
    for row in guide["priceGuides"]:
        printings = {
            printing: round(row[field] * 100)
            for field, printing in (("trend", "normal"), ("trend-holo", "foil"))
            if isinstance(row.get(field), (int, float)) and row[field] > 0
        }
        if printings:
            prices[str(row["idProduct"])] = printings
    if not prices:
        raise SystemExit("Empty Cardmarket guide")
    target = root / "cardmarket" / day[:4] / f"{day}.json.gz"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(prices, separators=(",", ":"), sort_keys=True).encode()
        target.write_bytes(gzip.compress(encoded, mtime=0))
        print(f"{day}: {len(prices)} products")
    meta = root / "cardmarket-guide.json"
    if meta.exists() and json.loads(meta.read_text()).get("createdAt") == created:
        print(f"{created} already published")
        return False
    asset = gzip.compress(raw, mtime=0)
    (root / "cardmarket-guide.json.gz").write_bytes(asset)
    meta.write_text(json.dumps({"createdAt": created, "sha256": hashlib.sha256(asset).hexdigest()},
                               indent=1, sort_keys=True) + "\n")
    print(f"{created} published")
    return True


def main():
    request = urllib.request.Request(GUIDE, headers={"User-Agent": "PokePokePrices/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response:
        publish(response.read())


if __name__ == "__main__":
    main()
