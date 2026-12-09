"""Write the Cardmarket and TCGplayer product of every TCGdex card.

The app prices the cards of a search from the day's Cardmarket and
TCGplayer guides, which it downloads anyway, and needs only each card's
product: without this table it asks TCGdex for every card's details, one
request each. The products come from TCGdex's own data (cards-database,
MIT), the thirdParty block of a card or of its variants: the first
Cardmarket and the first TCGplayer product, the ones TCGdex prices the
card with.

Writes product-links.json: {"date": day, "cards": {card id: [Cardmarket
product or null, TCGplayer product or null]}}, read by the app from the
public repository (productLinksUri in lib/market_price_feeds.dart).

    git clone --depth 1 https://github.com/tcgdex/cards-database
    python3 links.py cards-database
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys


def first(blocks, key):
    for block in blocks:
        if found := re.search(rf"\b{key}:\s*(\d+)", block):
            return int(found.group(1))
    return None


def links(checkout):
    found = {}
    for set_file in Path(checkout, "data").glob("*/*.ts"):
        set_id = re.search(r'\bid:\s*"([^"]+)"', set_file.read_text(encoding="utf-8"))
        folder = set_file.with_suffix("")
        if not set_id or not folder.is_dir():
            continue
        for card_file in folder.glob("*.ts"):
            blocks = re.findall(r"thirdParty:\s*\{([^}]*)\}",
                                card_file.read_text(encoding="utf-8"))
            products = [first(blocks, "cardmarket"), first(blocks, "tcgplayer")]
            if any(products):
                found[f"{set_id.group(1)}-{card_file.stem}"] = products
    return found


def main(checkout, target="product-links.json"):
    cards = dict(sorted(links(checkout).items()))
    if len(cards) < 10000:
        raise SystemExit(f"only {len(cards)} cards: not a cards-database checkout?")
    assert cards.get("sv03.5-006") == [733601, 502558], cards.get("sv03.5-006")
    if Path(target).exists() and json.loads(Path(target).read_text())["cards"] == cards:
        print("unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    Path(target).write_text(json.dumps(
        {"date": day, "cards": cards},
        separators=(",", ":")) + "\n")
    print(f"{day}: {len(cards)} cards")


if __name__ == "__main__":
    main(*sys.argv[1:])
