"""Write what the app needs to list any TCGdex card without its details.

A list of cards from TCGdex holds only names and images: rarity, HP, types
and the Cardmarket and TCGplayer products (which the day's guides price)
come with each card's details, one request per card. card-index.json holds
them for every card, from TCGdex's own data (cards-database, MIT), with
TCGdex's Italian translations of the values and the Cardmarket products
TCGdex links wrongly (cardmarket_fixes.py).

    {"date": day,
     "cards": {card id: {"thirdParty": {"cardmarket", "tcgplayer"},
                         "category", "rarity", "hp", "types", "stage",
                         "suffix", "trainerType", "energyType",
                         "illustrator", "dexId"}},
     "sets": {set id: release date},
     "translations": {"it": {field: {English value: Italian value}}},
     "cardmarketFixes": {card id: [wrong product, right product or null],
                         card id/variantId: [TCGdex's product or null,
                                             right product]},
     "tcgplayerFixes": {card id/variantId: [TCGdex's product or null,
                                            right product]},
     "ja": {"cardmarketFixes", "tcgplayerFixes"}}

The products are the first of the card or its variants, the ones TCGdex
prices the card with. A variant's fix (cardmarket_fixes.variant_fixes) is
the product CardCorpus prices it with, where TCGdex links none or another.
"ja" holds the products of the Japanese cards TCGdex links to none, by card
id and card id/variantId (cardmarket_fixes.japanese_fixes): their ids are
also international cards', which all the rest is about.
The app reads the file from the public repository
(cardIndexUri in lib/market_price_feeds.dart).

    git clone --depth 1 https://github.com/tcgdex/cards-database
    python3 card_index.py cards-database --snapshot cardcorpus-dataset.zip
"""
from datetime import datetime, timezone
import argparse
import json
from pathlib import Path
import re

from cardmarket_fixes import download_catalog, fixes, japanese_fixes, variant_fixes

TEXT = ("category", "rarity", "stage", "suffix", "trainerType", "energyType",
        "illustrator")


def first(blocks, key):
    for block in blocks:
        if found := re.search(rf"\b{key}:\s*(\d+)", block):
            return int(found.group(1))
    return None


def card(source):
    """The fields of a card file: top-level ones, one tab deep."""
    blocks = re.findall(r"thirdParty:\s*\{([^}]*)\}", source)
    found = {"thirdParty": {
        key: value for key in ("cardmarket", "tcgplayer")
        if (value := first(blocks, key))
    }}
    for key in TEXT:
        if value := re.search(rf'^\t{key}:\s*"([^"]+)"', source, re.M):
            found[key] = value.group(1)
    if hp := re.search(r"^\thp:\s*(\d+)", source, re.M):
        found["hp"] = int(hp.group(1))
    if types := re.search(r"^\ttypes:\s*\[([^\]]*)\]", source, re.M):
        found["types"] = re.findall(r'"([^"]+)"', types.group(1))
    if dex := re.search(r"^\tdexId:\s*\[([^\]]*)\]", source, re.M):
        found["dexId"] = [int(value) for value in re.findall(r"\d+", dex.group(1))]
    return found


def cards(checkout):
    found = {}
    for set_file in Path(checkout, "data").glob("*/*.ts"):
        set_id = re.search(r'\bid:\s*"([^"]+)"', set_file.read_text(encoding="utf-8"))
        folder = set_file.with_suffix("")
        if not set_id or not folder.is_dir():
            continue
        for card_file in folder.glob("*.ts"):
            found[f"{set_id.group(1)}-{card_file.stem}"] = card(
                card_file.read_text(encoding="utf-8"))
    return dict(sorted(found.items()))


def release_dates(checkout):
    """Set id: release date, so the app lists a set's cards in time."""
    found = {}
    for set_file in Path(checkout, "data").glob("*/*.ts"):
        source = set_file.read_text(encoding="utf-8")
        set_id = re.search(r'\bid:\s*"([^"]+)"', source)
        date = re.search(r'^\treleaseDate:\s*"(\d{4}-\d\d-\d\d)"', source, re.M)
        if set_id and date:
            found[set_id.group(1)] = date.group(1)
    return dict(sorted(found.items()))


def translations(checkout):
    italian = json.loads(Path(checkout, "meta/translations/it.json").read_text())
    return {"it": {field: italian[field] for field in (*TEXT, "types")
                   if field in italian}}


def main(checkout, target="card-index.json", catalog=None, snapshot=None):
    if not snapshot:
        raise ValueError("a CardCorpus snapshot is required to build the card index")
    catalog = json.loads(Path(catalog).read_text()) if catalog else download_catalog()
    cardmarket, tcgplayer = variant_fixes(checkout, catalog, snapshot)
    japanese = japanese_fixes(checkout, catalog, snapshot)
    index = {
        "cards": cards(checkout),
        "sets": release_dates(checkout),
        "translations": translations(checkout),
        "cardmarketFixes": dict(sorted({**fixes(checkout, catalog, snapshot)[0], **cardmarket}.items())),
        "tcgplayerFixes": dict(sorted(tcgplayer.items())),
        "ja": {field: dict(sorted(found.items()))
               for field, found in zip(("cardmarketFixes", "tcgplayerFixes"), japanese)},
    }
    found = index["cards"]
    if len(found) < 20000:
        raise SystemExit(f"only {len(found)} cards: not a cards-database checkout?")
    charizard = found.get("sv03.5-006", {})
    assert charizard.get("thirdParty") == {"cardmarket": 733601, "tcgplayer": 502558}, charizard
    assert charizard.get("hp") == 330 and charizard.get("types") == ["Fire"], charizard
    assert charizard.get("illustrator") == "PLANETA Mochizuki", charizard
    assert charizard.get("dexId") == [6] and index["sets"].get("sv03.5") == "2023-09-22"
    assert index["cardmarketFixes"].get("swsh1-140", [None])[0] == 427236
    path = Path(target)
    if path.exists() and {**json.loads(path.read_text()), "date": None} == {**index, "date": None}:
        print("unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    path.write_text(json.dumps({"date": day, **index}, ensure_ascii=False,
                               separators=(",", ":")) + "\n")
    print(f"{day}: {len(found)} cards, {len(index['cardmarketFixes'])} Cardmarket fixes, "
          f"{len(index['tcgplayerFixes'])} TCGplayer fixes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("checkout")
    parser.add_argument("target", nargs="?", default="card-index.json")
    parser.add_argument("catalog", nargs="?")
    parser.add_argument("--snapshot", required=True)
    args = parser.parse_args()
    main(args.checkout, args.target, args.catalog, args.snapshot)
