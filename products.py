"""Write the TCGplayer products the app names: market page and Deck Exclusives.

Both come from TCGCSV (https://tcgcsv.com), once a week, by its usage
guidelines (named User-Agent, 100 ms between requests, about 700 requests):

- market-products.json: {"date": day, "markets": {"en" | "ja": {set name:
  {product id: name}}}}, the singles of every group the latest saved
  TCGplayer day prices (tcgplayer/), which the market page ranks;
- deck-exclusives.json: {"date": day, "cards": [...]}, the cards of the
  Deck Exclusives group (1840) as TCGdex-like records, Pokédex numbers
  from TCGdex's cards-database.

The app reads them from the public repository (marketProductsUri and
deckExclusivesUri in lib/market_price_feeds.dart) and falls back to its
bundled copies. A file whose content did not change is left as it is.

    python3 products.py cards-database
"""
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
import sys
import tarfile
import time
import urllib.request

TCGCSV = "https://tcgcsv.com"
AGENT = "PokePokePrices/1.0 (+https://github.com/pamatechapps-png/pokepoke-prices)"
MARKETS = {"3": "en", "85": "ja"}


def download(path):
    request = urllib.request.Request(TCGCSV + path, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    finally:
        time.sleep(0.1)


def get(path):
    return json.loads(download(path))


def plain(value):
    return html.unescape(re.sub(r"<[^>]*>", " ", value)).strip()


def market_products(root):
    latest = max(Path(root, "tcgplayer").glob("*/prices-*.tar.gz"))
    with tarfile.open(latest) as archive:
        groups = sorted({tuple(member.name.split("/")[1:3]) for member in archive
                         if member.name.endswith("/prices")})
    names = {category: {str(group["groupId"]): group["name"]
                        for group in get(f"/tcgplayer/{category}/groups")["results"]}
             for category in MARKETS}
    result = {market: {} for market in MARKETS.values()}
    for category, group in groups:
        if category not in MARKETS:
            continue
        products = get(f"/tcgplayer/{category}/{group}/products")["results"]
        singles = result[MARKETS[category]].setdefault(names[category].get(group, ""), {})
        for product in products:
            if any(field["name"] == "Number" and field.get("value")
                   for field in product.get("extendedData", [])):
                singles[str(product["productId"])] = product["name"]
    return {market: {name: sets for name, sets in markets.items() if sets}
            for market, markets in result.items()}


def pokedex(checkout):
    """English card name → Pokédex number, from cards with one number."""
    found = {}
    for card in Path(checkout, "data").glob("*/*/*.ts"):
        source = card.read_text(encoding="utf-8")
        dex = re.search(r"^\tdexId:\s*\[(\d+)\]", source, re.M)
        name = re.search(r'^\tname:\s*\{[^}]*\ben:\s*"([^"]+)"', source, re.M)
        if dex and name:
            found.setdefault(name.group(1).casefold(), int(dex.group(1)))
    return found


def deck_exclusives(checkout):
    updated = download("/last-updated.txt").decode().strip()
    group = "/tcgplayer/3/1840/"
    products = get(group + "products")["results"]
    prices = get(group + "prices")["results"]
    prices_by_id = {}
    for price in prices:
        prices_by_id.setdefault(price["productId"], []).append(price)
    ids = pokedex(checkout)
    cards = []
    for product in products:
        fields = {field["name"]: field["value"] for field in product["extendedData"]}
        number = fields.get("Number", "").strip()
        if not number:
            continue
        printed, _, total = number.partition("/")
        product_id = product["productId"]
        card_name = re.split(r"\s+-\s+\d", product["name"], maxsplit=1)[0].strip()
        variant = re.search(r"\(([^()]+)\)$", product["name"])
        variant_name = variant.group(1).strip() if variant else None
        card_type = fields.get("Card Type")
        stage = fields.get("Stage")
        if "HP" in fields:
            category = "Pokémon"
        elif card_type and "energy" in card_type.lower():
            category = "Energy"
        else:
            category = "Trainer"
        card = {
            "id": f"deckex-{product_id}",
            "localId": printed,
            "name": card_name,
            "image": product["imageUrl"],
            "imageHigh": product["imageUrl"].replace("_200w.jpg", "_in_1000x1000.jpg"),
            "set": {"id": "deckex", "name": "Deck Exclusives"},
            "dataSource": "TCGCSV",
            "thirdParty": {"tcgplayer": product_id},
            "category": category,
        }
        illustrator = fields.get("Illustrator") or fields.get("Artist")
        if product_id == 189761 and not illustrator:
            # Credited on the exact printing in the TCGplayer product image.
            illustrator = "Kagemaru Himeno"
        if illustrator:
            card["illustrator"] = illustrator
        if total:
            card["printedNumber"] = number
        if stage:
            card["stage"] = stage
        if "HP" in fields:
            card["hp"] = fields["HP"]
        if card_type and category == "Pokémon":
            card["types"] = [card_type]
        if "Rarity" in fields:
            card["rarity"] = fields["Rarity"]
        if "RetreatCost" in fields:
            card["retreat"] = fields["RetreatCost"]
        if "CardText" in fields:
            card["effect"] = plain(fields["CardText"])
        for src, dst in (("Weakness", "weaknesses"), ("Resistance", "resistances")):
            if src in fields:
                card[dst] = [{"value": fields[src]}]
        attacks = [plain(fields[key]) for key in ["Attack 1", "Attack 2", "Attack 3"] if key in fields]
        if attacks:
            card["attacks"] = [{"name": "Attacco", "effect": attack} for attack in attacks]
        dex = ids.get(card_name.casefold())
        if dex:
            card["dexId"] = [dex]
        tcg = {"unit": "USD", "updated": updated[:10]}
        for price in prices_by_id.get(product_id, []):
            finish = price.get("subTypeName") or "Normal"
            bucket = {
                "Normal": "normal",
                "Holofoil": "holofoil",
                "Reverse Holofoil": "reverse-holofoil",
            }.get(finish, finish)
            tcg[bucket] = {key: value for key, value in price.items() if key != "subTypeName"}
        if variant_name:
            card["printingTitle"] = variant_name
            card["variants_detailed"] = [{
                "type": variant_name,
                "variantId": f"tcgplayer-{product_id}",
                "pricing": {"tcgplayer": tcg},
            }]
        else:
            card["variants"] = {"normal": "normal" in tcg, "holo": "holofoil" in tcg,
                                "reverse": "reverse-holofoil" in tcg}
            card["pricing"] = {"tcgplayer": tcg}
        cards.append(card)
    return cards


def save(path, key, value):
    if path.exists() and json.loads(path.read_text()).get(key) == value:
        print(f"{path.name}: unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    path.write_text(json.dumps({"date": day, key: value}, ensure_ascii=False,
                               separators=(",", ":"), sort_keys=True) + "\n")
    print(f"{path.name}: {day}")


def main(checkout, root="."):
    cards = deck_exclusives(checkout)
    if len(cards) < 400:
        raise SystemExit(f"only {len(cards)} Deck Exclusives")
    save(Path(root, "deck-exclusives.json"), "cards", cards)
    markets = market_products(root)
    if sum(map(len, markets["en"].values())) < 10000:
        raise SystemExit("too few English singles")
    save(Path(root, "market-products.json"), "markets", markets)


if __name__ == "__main__":
    main(*sys.argv[1:])
