"""Keep a copy of today's public Cardmarket Pokémon price guide.

Cardmarket publishes only the current day. This saves the trend of every
product as cardmarket/YYYY/YYYY-MM-DD.json.gz ({product: {printing: cents}},
printings 'normal' from trend and 'foil' from trend-holo), the format the
app reads in lib/price_history.dart. A day already saved is left as it is.
"""
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import urllib.request

GUIDE = ("https://downloads.s3.cardmarket.com/productCatalog/priceGuide/"
         "price_guide_6.json")


def main():
    request = urllib.request.Request(GUIDE, headers={"User-Agent": "PokePokePrices/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response:
        guide = json.load(response)
    created = datetime.strptime(guide["createdAt"], "%Y-%m-%dT%H:%M:%S%z")
    day = created.astimezone(timezone.utc).date().isoformat()
    target = Path("cardmarket") / day[:4] / f"{day}.json.gz"
    if target.exists():
        print(f"{day} already saved")
        return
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
    target.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(prices, separators=(",", ":"), sort_keys=True).encode()
    target.write_bytes(gzip.compress(encoded, mtime=0))
    print(f"{day}: {len(prices)} products")


if __name__ == "__main__":
    main()
