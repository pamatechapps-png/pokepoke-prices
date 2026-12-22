"""Find TCGdex cards linked to another card's Cardmarket product.

TCGdex links a card to the first Cardmarket product of its expansion whose
name starts with the card's name, so Snorlax (swsh1-140) gets Snorlax VMAX
and same-name cards swap or share products. This compares every card of a
cards-database checkout with Cardmarket's public product catalog: a
Pokémon whose attacks and abilities share none with the product's (the
names in brackets) is mislinked. The right product is the one of the
expansion with the card's name and one of its attacks; when there is none
and the linked product is another Pokémon, the card gets none. Trainers,
energies and same-name products without a shared attack (often only a
different translation) are left as they are.

card_index.py publishes them in card-index.json as {card id: [wrong
product, right product or null]}, which the app applies only while TCGdex
still returns the wrong product. A card TCGdex has not linked yet (new
promos, weeks after Cardmarket lists them) gets [None, product]: the
product of its set's expansion with its name and the most of its attacks.
Run alone, this prints what it finds:

    git clone --depth 1 https://github.com/tcgdex/cards-database
    python3 cardmarket_fixes.py cards-database
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cardcorpus"))
from cardcorpus import (MARKETS, match_cards, number as card_number, pair_variants,
                        tcgdex_variants, variant_id)

CATALOG = ("https://downloads.s3.cardmarket.com/productCatalog/productList/"
           "products_singles_6.json")


def norm(text):
    text = text.lower().replace("é", "e").replace("♂", "m").replace("♀", "f")
    return re.sub(r"[^a-z0-9]", "", text)


def english(block):
    found = re.search(r'\ben:\s*"((?:[^"\\]|\\.)*)"', block)
    return found.group(1) if found else None


def english_names(source):
    """The card's English name, the top-level name block wherever it sits,
    then those of its attacks, abilities and effects (nested deeper); None
    for a block without English."""
    card = re.search(r"^\tname:\s*\{([^}]*)\}", source, re.M)
    if card is None:
        return []
    return [english(card.group(1))] + [
        english(block.group(1))
        for block in re.finditer(r"\bname:\s*\{([^}]*)\}", source)
        if block.start(1) != card.start(1)
    ]


def number(block, key):
    match = re.search(rf"\b{key}:\s*(\d+)", block)
    return int(match.group(1)) if match else None


def cards(checkout):
    """(card id, set id, name, attack names, Cardmarket product or None,
    variants) of every card with at most one card-level product."""
    for set_file in Path(checkout, "data").glob("*/*.ts"):
        source = set_file.read_text(encoding="utf-8")
        set_id = re.search(r'\bid:\s*"([^"]+)"', source)
        folder = set_file.with_suffix("")
        if not set_id or not folder.is_dir():
            continue
        for card_file in folder.glob("*.ts"):
            text = card_file.read_text(encoding="utf-8")
            blocks = re.findall(r"thirdParty:\s*\{([^}]*)\}", text)
            names = english_names(text)
            # Several blocks are per-variant links, out of scope here.
            # A card without an English name cannot be compared.
            if len(blocks) > 1 or not names or names[0] is None:
                continue
            yield (f"{set_id.group(1)}-{card_file.stem}", set_id.group(1), names[0],
                   {norm(name) for name in names[1:] if name},
                   number(blocks[0], "cardmarket") if blocks else None,
                   tcgdex_variants(text))


def split(product_name):
    # The last brackets hold the attacks: "Nidoran [M] [Horn Hazard]".
    name, _, rest = product_name.rpartition(" [")
    if not name:
        return product_name, set()
    return name, {norm(part) for part in rest.rstrip("]").split(" | ") if rest}


def names(product, name):
    """Whether a Cardmarket product is of the card named [name]: Cardmarket
    adds "Lv.43", "LV.X", "δ Delta Species" or "[4]" to names."""
    return norm(split(product["name"])[0]).startswith(norm(name))


def in_order(card_id):
    """Sorts card ids by set, then number (13 before 107), whatever the
    order the disk lists their files in."""
    set_id, _, local_id = card_id.rpartition("-")
    digits = re.search(r"\d+", local_id)
    return set_id, int(digits.group()) if digits else 0, local_id


def corpus_products(checkout, products, snapshot):
    """{card id: its one Cardmarket product in CardCorpus}."""
    archive, _, _, _, marketplaces, matched, _ = match_cards(snapshot, checkout)
    archive.close()
    found = {}
    for (set_id, local_id), (corpus_set, corpus_id) in matched["data"].items():
        candidates = {p for p in marketplaces.get(corpus_set, {}).get(corpus_id, {}).get("cardmarket", [])
                      if p in products}
        if card_number(local_id) == card_number(corpus_id) and len(candidates) == 1:
            found[f"{set_id}-{local_id}"] = candidates.pop()
    return found


def fixes(checkout, catalog, snapshot=None):
    products = {p["idProduct"]: p for p in catalog["products"]}
    corpus = corpus_products(checkout, products, snapshot) if snapshot else {}
    owners = {product: card_id for card_id, product in corpus.items()}
    by_expansion = defaultdict(list)
    for p in products.values():
        by_expansion[p["idExpansion"]].append(p)
    found, reasons = {}, Counter()
    rows = sorted(cards(checkout), key=lambda row: in_order(row[0]))
    # A set's Cardmarket expansion: the one most of its linked cards are in.
    expansions = defaultdict(Counter)
    for _, set_id, _, _, linked, _ in rows:
        if linked in products:
            expansions[set_id][products[linked]["idExpansion"]] += 1
    taken = {linked for *_, linked, _ in rows}
    for card_id, set_id, name, attacks, linked, variants in rows:
        if linked is None:
            # TCGdex lists new cards (promos above all) weeks before it links
            # them: the expansion's product with the card's name and attack
            # that no other card has.
            if not attacks or not expansions[set_id]:
                continue
            # The most attacks in common: every Unown shares Hidden Power.
            shared = {
                p["idProduct"]: len(attacks & split(p["name"])[1])
                for p in by_expansion[expansions[set_id].most_common(1)[0][0]]
                if p["idProduct"] not in taken and names(p, name)
            }
            best = max(shared.values(), default=0)
            tied = [p for p, count in shared.items() if count == best]
            # CardCorpus tells same-attack versions (full arts) apart: its
            # product for the card, never one it gives another card.
            tied = ([p for p in tied if owners.get(p) == card_id]
                    or [p for p in tied if p not in owners])
            if best and tied:
                # ponytail: versions CardCorpus does not know either cannot
                # be told apart: the first listed goes to the first number.
                right = min(tied)
                found[card_id] = [None, right]
                # The scanner and the card page price a print from its own
                # pricing: the plain prints are the card's product.
                for variant in variants:
                    if not (variant["subtype"] or variant["stamp"] or variant["foil"]
                            or (variant["size"] or "standard") != "standard"
                            or variant["thirdParty"].get("cardmarket")):
                        found[f"{card_id}/{variant_id(variant)}"] = [None, right]
                taken.add(right)
                reasons["unlinked" if len(tied) == 1
                        else "unlinked, first version"] += 1
            continue
        product = products.get(linked)
        # Trainers and energies have no attacks to compare: left as they are.
        if product is None or not attacks:
            continue
        product_name, product_attacks = split(product["name"])
        # A LEGEND's top half: Cardmarket names no attacks, only "[Top]".
        if attacks & product_attacks or product_attacks == {"top"}:
            continue
        candidates = [
            p for p in by_expansion[product["idExpansion"]]
            if names(p, name) and attacks & split(p["name"])[1]
        ]
        if candidates:
            # ponytail: several versions of the right card (stamps, full
            # art) cannot be told apart by name; the first listed stands in.
            right = min(p["idProduct"] for p in candidates)
            reasons["fixed" if len(candidates) == 1 else "fixed, first version"] += 1
        elif product_attacks and not norm(product_name).startswith(norm(name)):
            right = None  # another Pokémon, and the right one is not listed
            reasons["hidden"] += 1
        else:
            # Same name, attacks translated differently: likely right.
            continue
        found[card_id] = [linked, right]
    if snapshot:
        # Include the same first-variant product that card_index.py publishes.
        from card_index import cards as indexed_cards
        indexed = indexed_cards(checkout)
        counts = Counter(card["thirdParty"].get("cardmarket") for card in indexed.values())
        corpus_fixes(found, reasons, counts, {
            card_id: (linked, right) for card_id, right in corpus.items()
            if (linked := indexed[card_id]["thirdParty"].get("cardmarket"))})
    return found, reasons


def corpus_fixes(found, reasons, counts, corpus):
    """Correct from CardCorpus ({card id: (linked, its one product)}) the
    cards whose product is shared, or taken by a fix from the card TCGdex
    gave it to: when TCGdex swaps two products, only one of them is shared,
    and fixing it alone leaves both cards with the other's. Elsewhere
    CardCorpus is not trusted over TCGdex (its 30th-c products are wrong)."""
    done = set()
    while True:
        taken = {right for _, right in found.values() if right}
        todo = [card_id for card_id, (linked, _) in corpus.items()
                if card_id not in done and (counts[linked] > 1 or linked in taken)]
        if not todo:
            return
        for card_id in todo:
            done.add(card_id)
            linked, right = corpus[card_id]
            if right != linked:
                found[card_id] = [linked, right]
                reasons["cardcorpus"] += 1
            else:
                found.pop(card_id, None)


def variant_fixes(checkout, catalog, snapshot):
    """The products CardCorpus prices TCGdex's variants with where TCGdex
    links none or another: {card id/variant id: [TCGdex's product or None,
    CardCorpus's]} of Cardmarket, then of TCGplayer. The variant id is
    TCGdex's variantId. A variant whose CardCorpus Cardmarket product is not
    named as the card is left as it is: CardCorpus's 30th-c products are
    other cards'."""
    products = {p["idProduct"]: p for p in catalog["products"]}
    # ponytail: matches the cards again after fixes() (about 15 s a week);
    # pass match_cards' result to both if the weekly run gets slow.
    archive, _, _, sets, marketplaces, matched, _ = match_cards(snapshot, checkout)
    archive.close()
    corpus = {(set_id, card["id"]): card.get("variants") or []
              for set_id, data in sets.items() for card in data["cards"]}
    files = {}
    for set_file in Path(checkout, "data").glob("*/*.ts"):
        set_id = re.search(r'\bid:\s*"([^"]+)"', set_file.read_text(encoding="utf-8"))
        if set_id and set_file.with_suffix("").is_dir():
            for card_file in set_file.with_suffix("").glob("*.ts"):
                files[set_id.group(1), card_file.stem] = card_file
    found = {market: {} for market in MARKETS}
    for (set_id, local_id), (corpus_set, corpus_id) in sorted(matched["data"].items()):
        if (set_id, local_id) not in files:
            continue
        source = files[set_id, local_id].read_text(encoding="utf-8")
        name = (english_names(source) or [None])[0]
        ours = tcgdex_variants(source)
        priced = marketplaces.get(corpus_set, {}).get(corpus_id, {}).get("variants", {})
        for variant, theirs in zip(ours, pair_variants(ours, corpus[corpus_set, corpus_id])):
            row = priced.get(theirs) or {}
            named = products.get((row.get("cardmarket") or {}).get("product"))
            if row.get("cardmarket") and not (name and named and names(named, name)):
                continue
            for market in MARKETS:
                right = (row.get(market) or {}).get("product")
                wrong = variant["thirdParty"].get(market)
                if right and right != wrong:
                    found[market][f"{set_id}-{local_id}/{variant_id(variant)}"] = [wrong, right]
    return found["cardmarket"], found["tcgplayer"]


def plain(variant):
    """Whether a TCGdex variant is only a finish, in any edition."""
    return (not variant["foil"] and (variant["size"] or "standard") == "standard"
            and variant["subtype"] in (None, "unlimited")
            and all(re.fullmatch(r"1st.edition", stamp) for stamp in variant["stamp"] or []))


def one_price(sold, product, card):
    """Whether the app reads one TCGplayer price for a variant of [product]:
    it tells normal, holofoil and reverse apart, not 1st Edition from
    Unlimited (old Japanese sets sell both as one product)."""
    kinds = {row.get("subtype") for row in sold if row["product"] == product}
    return (len(kinds) == 1 or bool(kinds) and kinds <= {"normal", "holofoil", "reverse-holofoil"}
            or not kinds and len(card.get("variants") or []) == 1)


def japanese_fixes(checkout, catalog, snapshot):
    """The products CardCorpus gives the Japanese cards TCGdex links to none
    of a market (all of neo's): {card id and card id/variant id: [None,
    product]} of Cardmarket, then of TCGplayer. Apart from fixes() and
    variant_fixes(): the ids of data-asia are also international cards'. A
    card whose Cardmarket product is not named as it is left without."""
    products = {p["idProduct"]: p for p in catalog["products"]}
    # ponytail: matches the cards once more, as variant_fixes().
    archive, _, _, sets, marketplaces, matched, _ = match_cards(snapshot, checkout)
    archive.close()
    corpus = {(set_id, card["id"]): card for set_id, data in sets.items()
              if set_id.startswith("japanese/") for card in data["cards"]}
    found = {market: {} for market in MARKETS}
    for set_file in sorted(Path(checkout, "data-asia").glob("*/*.ts")):
        set_id = re.search(r"""\bid:\s*['"]([^'"]+)['"]""", set_file.read_text(encoding="utf-8"))
        for card_file in sorted(set_file.with_suffix("").glob("*.ts")) if set_id else ():
            key = matched["data-asia"].get((set_id.group(1), card_file.stem))
            if key not in corpus:
                continue
            source = card_file.read_text(encoding="utf-8")
            theirs, card_id = corpus[key], f"{set_id.group(1)}-{card_file.stem}"
            row = marketplaces.get(key[0], {}).get(key[1], {})
            name = theirs.get("englishName") or theirs.get("name")
            if any(p not in products or not names(products[p], name) for p in row.get("cardmarket", [])):
                continue
            ours = tcgdex_variants(source)
            paired = pair_variants(ours, theirs.get("variants") or [])
            for market in MARKETS:
                if re.search(rf"\b{market}:\s*\d", source) or not row.get(market):
                    continue
                only = row[market][0] if len(row[market]) == 1 else None
                sold = [variant[market] for variant in row.get("variants", {}).values() if variant.get(market)]
                own = [((row.get("variants", {}).get(their) or {}).get(market) or {}).get("product")
                       # A card's only product is every edition's, whatever
                       # finish TCGdex names it with.
                       or (only if len(ours) == 1 or plain(variant) else None)
                       for variant, their in zip(ours, paired)]
                for variant, product in zip(ours, own):
                    if product and (market == "cardmarket" or one_price(sold, product, theirs)):
                        found[market][f"{card_id}/{variant_id(variant)}"] = [None, product]
                if product := only or next(filter(None, own), None):
                    found[market][card_id] = [None, product]
    return found["cardmarket"], found["tcgplayer"]


def download_catalog():
    with urllib.request.urlopen(urllib.request.Request(
            CATALOG, headers={"User-Agent": "PokePokeCatalogBuilder/1.6.0"}),
            timeout=120) as response:
        return json.load(response)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--catalog", help="local copy of products_singles_6.json")
    arguments = parser.parse_args()
    catalog = (json.loads(Path(arguments.catalog).read_text())
               if arguments.catalog else download_catalog())
    found, reasons = fixes(arguments.checkout, catalog)
    print(f"{len(found)} mislinked cards: {dict(reasons)}")
    print("swsh1-140:", found.get("swsh1-140"))
