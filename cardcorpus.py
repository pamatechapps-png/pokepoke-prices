#!/usr/bin/env python3
"""Keep our own copy of CardCorpus and write what the app needs from it.

CardCorpus (https://www.cardcorpus.com, github.com/cardcorpus/pokemon-card-dataset)
is an open dataset of every Pokémon card print in every language, CC BY 4.0:
credit "CardCorpus" with a link. Its pictures are not covered (NOTICE) and
are not in the zip.

    python3 cardcorpus.py mirror
        A new release of theirs is downloaded to snapshot/, checked against
        its SHA256SUMS and published as our release cardcorpus-<tag>. A tag
        already mirrored is downloaded from our release instead.

    python3 cardcorpus.py prints snapshot/<zip> cards-database
        Writes card-prints.json, the other prints of every TCGdex card:

        {"date": snapshot day,
         "sets": [[CardCorpus set id, name as printed, language]],
         "groups": [[[set index, CardCorpus card id, picture id or null,
                      finish of its standard print or null]]],
         "cards": {TCGdex folder: {TCGdex id: [group index, its place in the group]}},
         "variants": {TCGdex card id/variantId or firstEdition:
                      [English picture id or null, Italian one, French one]},
         "logos": {"sets": {TCGdex Asian set id: picture id},
                   "series": {TCGdex Asian series id: picture id},
                   "symbols": {TCGdex Asian set id: picture id}}}

        TCGdex ids are unique within a folder: "data" holds the international
        cards, "data-asia" the Japanese, Chinese, Korean, Thai and Indonesian
        ones.

        A group is one card printed again: in other languages, or reprinted
        (a CardCorpus painting's "cards"); a card printed once is a group of
        its own, for its picture. A TCGdex card is looked for in the
        CardCorpus catalogs of its set's language: by its TCGplayer and
        Cardmarket products (the number settles a product two cards share,
        or one TCGdex links to the card beside it), then by number in the
        set the others were found in, then by the set's code, then by its
        name. Cards their numbers don't pair (Japanese neo, numbered by
        Pokédex) by Pokédex number, name, Unown letter, variant, rarity;
        neo's trainers and energies by hand (NEO).

    python3 cardcorpus.py versions snapshot/<zip> cards-database
        Writes card-versions.json, the versions CardCorpus lists of every
        international card, by language:

        {"date": snapshot day,
         "kinds": [{"name", "finish", "edition", "stamp", "tell"}],
         "cards": {"it" | "en" | "fr": {TCGdex card id: [[code, kind index]]}},
         "sold": {"it" | "en" | "fr": {TCGdex card id: {CardCorpus variant id:
                  [TCGplayer product, its subtype, Cardmarket product,
                   whether its -holo prices]}}},
         "renamed": {"it" | "en" | "fr": {TCGdex card id: {CardCorpus variant id: code}}}}

        The code is the one the app keeps a copy under: print:<variantId>,
        or normal, reverse or holo for a card TCGdex lists no prints of;
        print:corpus-<CardCorpus variant id> for one TCGdex surely lacks, priced
        by what it is "sold" as; null when not sure. "renamed" are the versions
        that had such a code in the card-versions.json already there, and their
        code now. Those no one looks for (UNSOUGHT)
        are left out. A kind leaves out what
        CardCorpus doesn't say; tell is how to recognise it, in English.
"""
from collections import Counter, defaultdict
import hashlib
import itertools
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.request
import zipfile

REPO = "cardcorpus/pokemon-card-dataset"
AGENT = "PokePokePrices/1.0 (+https://github.com/pamatechapps-png/pokepoke-prices)"
MARKETS = ("tcgplayer", "cardmarket")
FOLDERS = ("data", "data-asia")
# The language of a TCGdex set, the first its name is in, and the CardCorpus
# catalogs its cards are in (French McDonald's sets are in TCGdex's data).
CATALOGS = {"en": ("english", "french"), "ja": ("japanese",), "zh-tw": ("zh-hant",),
            "zh-cn": ("zh-hans",), "id": ("indonesian",), "th": ("thai",), "ko": ("korean",)}
# CardCorpus's code of a TCGdex set whose own differs.
CODES = {"vs1": "vs"}
# A neo card's kind, in TCGdex's (machine translated) and CardCorpus's names.
VARIANTS = {"dark": ("ダーク", "暗い", "わるい"), "light": ("ライト", "軽い", "やさしい"),
            "shining": ("輝く", "ひかる")}
# The CardCorpus card of Japanese neo's trainers and energies, whose TCGdex
# names are machine translated from English: by hand, these sets are closed.
# Their Cardmarket products follow TCGdex's numbers. Ruin Wall (neo2) has two
# pictures: Kabuto's puzzle (054) is the English card's, v1; Aerodactyl's v2.
NEO = {
    "neo1": {"073": "berry", "074": "super-rod", "075": "double-gust", "077": "moo-moo-milk",
             "078": "professor-elm", "079": "gold-berry", "080": "card-flip-game", "081": "miracle-berry",
             "082": "new-pokedex", "083": "super-scoop-up", "084": "bill-s-teleporter", "085": "sprout-tower",
             "086": "ecogym", "087": "energy-charge", "088": "focus-band", "089": "mary", "090": "arcade-game",
             "092": "super-energy-retrieval", "093": "pokegear", "094": "darkness-energy",
             "095": "metal-energy", "096": "recycle-energy"},
    "neo2": {"054": "no-000-ruin-wall-v1", "055": "no-000-fossil-egg",
             "056": "no-000-hyper-devolution-spray", "057": "no-000-ruin-wall-v2"},
    "neo3": {"053": "old-rod", "054": "healing-field", "055": "balloon-berry",
             "056": "pokemon-breeder-fields", "057": "rocket-s-hideout"},
    "neo4": {"099": "heal-powder", "100": "mail-from-bill", "102": "energy-amplifier",
             "103": "counterattack-claws", "104": "magnifier", "105": "pokemon-personality-test",
             "106": "lucky-stadium", "107": "team-rocket-s-evil-deeds", "108": "thought-wave-machine",
             "109": "exp-all", "110": "broken-ground-gym", "111": "impostor-professor-oak-s-invention",
             "112": "radio-tower", "113": "miracle-energy"},
}

# CardCorpus's finish of a TCGdex variant's type and foil, and edition of its
# subtype.
TYPES = {"normal": "non_holo", "holo": "holo", "reverse": "reverse_holo"}
FOILS = {"pokeball": "poke_ball", "masterball": "master_ball", "cosmos": "cosmos_holo",
         "energy": "energy_symbol", "cracked-ice": "cracked_ice_holo", "tinsel": "tinsel_holo",
         "mirror": "mirror_holo"}
# TCGdex's name of a CardCorpus finish, the app's for a print.
FINISHES = {theirs: ours for ours, theirs in {**TYPES, **FOILS}.items()}
# TCGdex's other names of a finish, for the versions only: FINISHES is made of
# FOILS.
VERSION_FOILS = {**FOILS, "rainbow": "holo", "gold": "holo", "duskball": "dusk_ball", "loveball": "love_ball",
                 "quickball": "quick_ball", "friendball": "friend_ball"}
# CardCorpus's roles that are no version to look for: the same card with
# another serial code at the bottom, a printing error, a test print, a Jumbo.
UNSOUGHT = ("serial_code", "error", "test", "oversized")
# The roles of the versions of a booster: the others are extras.
MAIN = ("standard", "parallel")
# CardCorpus's name of a TCGdex stamp that stamp_name() doesn't make the same.
# Only the sure ones: a wrong pair would send people looking for another card.
STAMPS = {"25th-celebration": "25thanniversary", "wotc": "w", "comic-con": "sandiegocomiccon",
          "inquest-gamer": "inquest", "horizons": "pokemonhorizons", "build-a-bear": "buildabearworkshop",
          "poke-ball-league": "league", "player-rewards-program": "playpokemon",
          **{f"worlds-{year}": "worldchampionships" for year in range(2004, 2031)}}
# The code of a version TCGdex lacks: CardCorpus's id of it follows, unique in
# its card and never given to another.
OWN = "print:corpus-"
# The app's code of a version of a card TCGdex lists no prints of.
PLAIN = {theirs: ours for ours, theirs in TYPES.items()}
# The languages of the versions and their CardCorpus catalogs.
LANGUAGES = {"it": "italian", "en": "english", "fr": "french"}
EDITIONS = {"unlimited": "unlimited", "shadowless": "shadowless",
            "1999-2000-copyright": "fossil_1999_2000_print", "no-e-reader": "no_e_reader"}


def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def download(url, target):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=600) as response, open(target, "wb") as out:
        shutil.copyfileobj(response, out)


def mirror(folder="snapshot"):
    latest = json.loads(gh("api", f"repos/{REPO}/releases/latest"))
    tag, ours = latest["tag_name"], f"cardcorpus-{latest['tag_name']}"
    urls = {asset["name"]: asset["browser_download_url"] for asset in latest["assets"]}
    name = next(name for name in urls if name.endswith(".zip"))
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    view = subprocess.run(["gh", "release", "view", ours, "--json", "assets"], capture_output=True, text=True)
    mirrored = view.returncode == 0 and {name, "SHA256SUMS"} <= {
        asset["name"] for asset in json.loads(view.stdout)["assets"]}
    if mirrored:
        gh("release", "download", ours, "--dir", str(folder), "--pattern", name,
           "--pattern", "SHA256SUMS", "--clobber")
    else:
        if view.returncode == 0:
            # Left without its files by a failed upload.
            gh("release", "delete", ours, "--yes", "--cleanup-tag")
        for file in (name, "SHA256SUMS"):
            download(urls[file], folder / file)
    sums = {line.split()[-1].lstrip("*"): line.split()[0]
            for line in (folder / "SHA256SUMS").read_text().splitlines() if line.strip()}
    digest = hashlib.sha256()
    with open(folder / name, "rb") as data:
        for block in iter(lambda: data.read(1 << 20), b""):
            digest.update(block)
    if sums.get(name) != digest.hexdigest():
        raise SystemExit(f"{name}: SHA-256 {digest.hexdigest()}, SHA256SUMS says {sums.get(name)}")
    if mirrored:
        print(f"{tag} already mirrored")
        return
    gh("release", "create", ours, str(folder / name), str(folder / "SHA256SUMS"), "--latest=false",
       "--title", f"CardCorpus {tag}",
       "--notes", f"A copy of the CardCorpus dataset release {tag} "
                  f"(https://github.com/{REPO}/releases/tag/{tag}), "
                  "CC BY 4.0, by CardCorpus (https://www.cardcorpus.com).")
    print(f"{tag} mirrored")


def number(card_id):
    return card_id.lower().lstrip("0") or "0"


def norm(name):
    return re.sub(r"[\s.…・、!！]", "", unicodedata.normalize("NFKC", name or "")).lower()


def traits(key, name, rarity, english=""):
    """What tells a card from the others of its set without a number: its
    Pokédex number (else its kind: trainer, energy), name, rarity, Unown
    letter and dark, light or shining kind."""
    letter = re.search(r"[a-z](?=[^a-z]*$)", norm(name).replace("unown", "")) if key == 201 else None
    variant = next((kind for kind, words in VARIANTS.items()
                    if any(word in (name or "") for word in words) or english.lower().startswith(kind)), None)
    return {"key": key, "name": norm(name) or None, "rarity": rarity,
            "letter": letter and letter.group(0), "variant": variant}


def name_in(source, language):
    """The name a TCGdex set or card file gives in a language, None without."""
    names = re.search(r"\bname:\s*\{([^}]*)\}", source)
    name = names and re.search(rf"""['"]?{language}['"]?\s*:\s*(['"])(.+?)\1""", names.group(1))
    return name and name.group(2)


def card_traits(source, language):
    """traits() of a TCGdex card file."""
    def field(pattern):
        found = re.search(pattern, source)
        return found and found.group(1)
    dex = field(r"\bdexId:\s*\[\s*(\d+)")
    return traits(int(dex) if dex else (field(r"""\bcategory:\s*['"](\w+)""") or "").lower(),
                  name_in(source, language), field(r"""\brarity:\s*['"]([^'"]+)"""))


def corpus_traits(card):
    """traits() of a CardCorpus card."""
    species = card.get("species") or [{}]
    return traits(species[0].get("id") or card.get("cardType") or "", card.get("name"), card.get("rarity"),
                  card.get("englishName") or "")


def agree(ours, theirs):
    """False when two cards' Pokédex numbers differ."""
    return not (isinstance(ours["key"], int) and isinstance(theirs["key"], int)) or ours["key"] == theirs["key"]


def pair(ours, theirs):
    """{our card: their card} of a TCGdex set's and its CardCorpus set's
    cards that their numbers did not pair. Trainers and energies by name
    only; Pokémon of the same Pokédex number by name, Unown letter, variant,
    then rarity, else the only one of each left, unless their letters or
    variants differ."""
    found = {}
    groups = defaultdict(lambda: ([], []))
    for card_id, card in ours.items():
        groups[card["key"]][0].append(card_id)
    for card_id, card in theirs.items():
        groups[card["key"]][1].append(card_id)
    for key, (mine, corpus) in groups.items():
        if key == "":
            continue
        pokemon = isinstance(key, int)
        for field in ("name", "letter", "variant", "rarity") if pokemon else ("name",):
            mine = [card for card in mine if card not in found]
            corpus = [card for card in corpus if card not in found.values()]
            for card in mine:
                value = ours[card][field]
                hits = [other for other in corpus if value and theirs[other][field] == value]
                if len(hits) == 1 and [ours[other][field] for other in mine].count(value) == 1:
                    found[card] = hits[0]
        mine = [card for card in mine if card not in found]
        corpus = [card for card in corpus if card not in found.values()]
        if pokemon and len(mine) == len(corpus) == 1 and all(
                None in (ours[mine[0]][field], theirs[corpus[0]][field])
                or ours[mine[0]][field] == theirs[corpus[0]][field] for field in ("letter", "variant")):
            found[mine[0]] = corpus[0]
    return found


def languages(source):
    """The languages a set or card file names it in, as CATALOGS' keys."""
    names = re.search(r"\bname:\s*\{([^}]*)\}", source)
    named = re.findall(r"^\s*'?([a-z]{2}(?:-[a-z]{2})?)'?\s*:", names.group(1), re.M) if names else []
    return [code for code in CATALOGS if code in named]


def tcgdex_sets(checkout):
    """{folder: {set id: (language, codes, name, {card id: (language,
    {products}, traits)})}} of a cards-database checkout. A card is in its
    set's language when its name is, else in the first other one (promo sets
    mix languages)."""
    found = {}
    for folder in FOLDERS:
        found[folder] = {}
        for set_file in sorted(Path(checkout, folder).glob("*/*.ts")):
            source = set_file.read_text(encoding="utf-8")
            set_id = re.search(r"^(?:\t| {4})id:\s*['\"]([^'\"]+)['\"]", source, re.M)
            cards = set_file.with_suffix("")
            if not set_id or not cards.is_dir():
                continue
            set_id = set_id.group(1)
            language = "en" if folder == "data" else next(iter(languages(source)), None)
            if language is None:
                continue
            codes = {code.lower() for code in re.findall(r"\bofficial:\s*['\"]([^'\"]+)['\"]", source)}
            if folder == "data-asia":
                codes.add(CODES.get(set_id.lower(), set_id.lower()))
            name = name_in(source, language)
            products = {}
            for card_file in sorted(cards.glob("*.ts")):
                card = card_file.read_text(encoding="utf-8")
                named = languages(card) if folder == "data-asia" else []
                blocks = re.findall(r"thirdParty:\s*\{([^}]*)\}", card)
                card_language = language if not named or language in named else named[0]
                products[card_file.stem] = (
                    card_language,
                    {(market, int(value)) for block in blocks for market in MARKETS
                     for value in re.findall(rf"\b{market}:\s*(\d+)", block)},
                    card_traits(card, card_language))
            found[folder][set_id] = (language, codes, name and norm(name), products)
    return found


def variant_id(variant):
    """TCGdex's variantId of a variant: a hash of its type, subtype, size,
    stamps and foil in English (server/compiler/utils/variantUtil.ts)."""
    fields = {**variant, "size": variant.get("size") or "standard"}
    text = "|".join("".join(sorted(value)) if isinstance(value, list) else str(value)
                    for key, value in sorted(fields.items())
                    if key in ("type", "subtype", "size", "stamp", "foil") and value is not None)
    code = 0
    for char in text:
        code = code * 31 + ord(char)
    digits = ""
    while True:
        code, digit = divmod(code, 36)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"[digit] + digits
        if not code:
            return digits


def tcgdex_variants(source):
    """The variants of a TCGdex card file, in order: {type, subtype, size,
    stamp, foil, thirdParty: {market: product}}; [] without a list of them."""
    # ponytail: brackets counted in the TypeScript, as the other readers here
    # use regexes; a bracket inside a string or comment of the list would
    # cut it short. A TypeScript parser if TCGdex ever writes one.
    start = re.search(r"^(?:\t| {4})variants:\s*\[", source, re.M)
    if not start:
        return []
    depth, end = 1, start.end()
    while depth and end < len(source):
        depth += {"[": 1, "]": -1}.get(source[end], 0)
        end += 1
    found, depth = [], 0
    for position, char in enumerate(source[start.end():end - 1]):
        if char == "{" and depth == 0:
            begin = position
        depth += {"{": 1, "}": -1}.get(char, 0)
        if char == "}" and depth == 0:
            block = source[start.end() + begin:start.end() + position + 1]

            def text(key):
                value = re.search(rf"""\b{key}:\s*['"]([^'"]+)['"]""", block)
                return value and value.group(1)
            stamps = re.search(r"\bstamp:\s*\[([^\]]*)\]", block)
            products = re.search(r"thirdParty:\s*\{([^}]*)\}", block)
            found.append({
                "type": text("type"), "subtype": text("subtype"), "size": text("size"),
                "stamp": re.findall(r"""['"]([^'"]+)['"]""", stamps.group(1)) if stamps else None,
                "foil": text("foil"),
                "thirdParty": {market: int(value) for market, value in re.findall(
                    r"\b(cardmarket|tcgplayer):\s*(\d+)", products.group(1))} if products else {}})
    return found


def stamp_name(name):
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("stamp", ""))


def edition_of(variant):
    """CardCorpus's edition of a TCGdex variant, None when not said."""
    return "first_edition" if "1st-edition" in (variant["stamp"] or []) else EDITIONS.get(variant["subtype"])


def pair_variants(ours, theirs, foils=FOILS):
    """The CardCorpus variant (its id) of each TCGdex variant of a card: the
    only one left of its finish, edition and stamps, else None. A jumbo, an
    unknown foil or subtype and a stamp CardCorpus names otherwise pair none."""
    used, paired = set(), []
    for variant in ours:
        stamps = [stamp_name(name) for name in variant["stamp"] or [] if name != "1st-edition"]
        finish = foils.get(variant["foil"]) if variant["foil"] else TYPES.get(variant["type"])
        if finish == "cosmos_holo" and variant["type"] == "reverse":
            finish = "reverse_cosmos_holo"
        edition = edition_of(variant)
        known = not variant["subtype"] or variant["subtype"] in EDITIONS
        hits = [their for their in theirs
                if their["id"] not in used and their.get("finish") == finish and their.get("role") != "error"
                and (all(name in stamp_name(their["stamp"]) for name in stamps) if their.get("stamp") and stamps
                     else not their.get("stamp") and not stamps)
                and (their.get("edition") == edition
                     or edition is None and their.get("edition") in (None, "unlimited"))]
        if len(hits) > 1:
            # An unlimited card's edition is not written: the exact one first.
            hits = [their for their in hits if their.get("edition") == edition] or hits
        if finish and known and len(hits) == 1 and (variant["size"] or "standard") == "standard":
            used.add(hits[0]["id"])
            paired.append(hits[0]["id"])
        else:
            paired.append(None)
    return paired


def preferred(candidates, language):
    """The [candidates] of the first catalog of [language] that has any: an
    English card is CardCorpus's English print, not the French one sharing
    its products and number."""
    for catalog in CATALOGS[language]:
        mine = {c for c in candidates if c.split("/")[0] == catalog}
        if mine:
            return mine
    return set()


def match_cards(snapshot, checkout):
    archive = zipfile.ZipFile(snapshot)
    root = next(name for name in archive.namelist() if name.endswith("/v1/index.json"))[:-len("index.json")]
    day = re.search(r"(\d{4}-\d{2}-\d{2})[^/]*/v1/$", root).group(1)

    def load(name):
        return json.loads(archive.read(root + name))

    sets = {}
    for name in archive.namelist():
        if re.fullmatch(re.escape(root) + r"sets/[^/]+/[^/]+\.json", name):
            data = json.loads(archive.read(name))
            sets[data["id"]] = data
    sold = defaultdict(set)
    marketplaces = {}
    for set_id in load("marketplaces.json")["sets"]:
        marketplaces[set_id] = load(f"marketplaces/{set_id}.json")["cards"]
        for card_id, row in marketplaces[set_id].items():
            for market in MARKETS:
                for product in row.get(market, []):
                    sold[(market, product)].add((set_id, card_id))
    by_code, by_name = defaultdict(list), defaultdict(list)
    for set_id, data in sets.items():
        if data.get("code"):
            by_code[(data["id"].split("/")[0], data["code"].lower())].append(set_id)
        by_name[(data["id"].split("/")[0], norm(data.get("name")))].append(set_id)
    cards = {(set_id, card["id"]): corpus_traits(card) for set_id, data in sets.items() for card in data["cards"]}
    # Cards without a number in their set: a Pokédex number (neo) or none.
    unnumbered = defaultdict(list)
    for set_id, data in sets.items():
        unnumbered[set_id] += [card["id"] for card in data["cards"]
                               if ((card.get("number") or {}).get("printed") or "No.").startswith("No.")]

    numbers = defaultdict(lambda: defaultdict(list))
    for set_id, data in sets.items():
        for card in data["cards"]:
            numbers[set_id][number(card["id"])].append(card["id"])

    def by_number(set_id, card_id):
        hits = numbers[set_id].get(number(card_id), [])
        return (set_id, hits[0]) if len(hits) == 1 else None

    found = {folder: {} for folder in FOLDERS}
    methods = defaultdict(Counter)
    for folder, tcgdex in tcgdex_sets(checkout).items():
        for set_id, (language, codes, name, products) in tcgdex.items():
            votes = Counter()
            for card_id, (card_language, owned, looks) in products.items():
                prints_ = {print_ for product in owned for print_ in sold[product]}
                sets_ = preferred({set_id_ for set_id_, _ in prints_}, card_language)
                candidates = {print_ for print_ in prints_ if print_[0] in sets_}
                if len(candidates) > 1:
                    candidates = {c for c in candidates if number(c[1]) == number(card_id)}
                if len(candidates) == 1:
                    theirs = next(iter(candidates))
                    # A product TCGdex links to the card beside it: the number
                    # wins, when it is the same card (a classic collection
                    # numbers its reprints otherwise: 30th-c 001 is 4/102).
                    if number(theirs[1]) != number(card_id):
                        hit = by_number(theirs[0], card_id)
                        same = hit and agree(looks, cards[hit]) and (
                            isinstance(looks["key"], int) == isinstance(cards[hit]["key"], int))
                        theirs = hit if same else theirs
                    found[folder][set_id, card_id] = theirs
                    votes[theirs[0]] += 1
                    methods[card_language]["product"] += 1
            ranked = votes.most_common(2)
            if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
                theirs, method = ranked[0][0], "number"
            else:
                same = preferred({s for catalog in CATALOGS[language] for code in codes
                                  for s in by_code[(catalog, code)]}, language)
                # A set without a code (Japanese neo): by its name.
                named = sorted(preferred({s for catalog in CATALOGS[language]
                                          for s in by_name[(catalog, name)]}, language)) if name else []
                theirs, method = ((same.pop(), "code") if len(same) == 1 and not votes
                                  else (named[0], "name") if len(named) == 1 and not same and not votes
                                  else (None, "none"))
            left = {}
            for card_id, (card_language, _, looks) in products.items():
                if (set_id, card_id) in found[folder]:
                    continue
                if not theirs or theirs.split("/")[0] not in CATALOGS[card_language]:
                    methods[card_language]["none"] += 1
                elif (hit := by_number(theirs, card_id)) and agree(looks, cards[hit]):
                    found[folder][set_id, card_id] = hit
                    methods[card_language][method] += 1
                elif folder == "data-asia" and (hit := (theirs, NEO.get(set_id, {}).get(card_id))) in cards:
                    found[folder][set_id, card_id] = hit
                    methods[card_language]["hand"] += 1
                else:
                    left[card_id] = card_language
            # Numbered otherwise (neo's cards by Pokédex number): by what they show.
            used = {hit[1] for (our_set, _), hit in found[folder].items() if our_set == set_id and hit[0] == theirs}
            paired = pair({card_id: products[card_id][2] for card_id in left},
                          {card_id: cards[theirs, card_id] for card_id in unnumbered[theirs]
                           if card_id not in used}) if left else {}
            for card_id, card_language in left.items():
                if card_id in paired:
                    found[folder][set_id, card_id] = (theirs, paired[card_id])
                methods[card_language]["traits" if card_id in paired else "none"] += 1

    return archive, root, day, sets, marketplaces, found, methods


def logos(checkout, sets, found):
    """The pictures of TCGdex's Asian sets and series, which TCGdex has none
    of: a set has the logo (else the symbol) of the CardCorpus set most of
    its cards were found in, else of the Japanese one with its id as code,
    else with its Japanese name; a series the one of its first expansion
    (else set) with one. A set's symbol too, when CardCorpus has it."""
    votes = defaultdict(Counter)
    for (set_id, _), (corpus_set, _) in found["data-asia"].items():
        votes[set_id][corpus_set] += 1
    by_code = defaultdict(list)
    for corpus_set, data in sets.items():
        if data.get("code") and corpus_set.startswith("japanese/"):
            by_code[data["code"].lower()].append(corpus_set)

    def logo(corpus_set):
        return sets[corpus_set].get("logo") or sets[corpus_set].get("symbol")

    by_name = defaultdict(list)
    for corpus_set, data in sets.items():
        if corpus_set.startswith("japanese/"):
            by_name[norm(data.get("name"))].append(corpus_set)

    def top_id(path):
        found_id = re.search(r"^(?:\t| {4})id:\s*['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8"), re.M)
        return found_id and found_id.group(1)

    def japanese(path):
        name = re.search(r"\bja:\s*['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8"))
        return norm(name and name.group(1))

    set_files = {serie_file: sorted(serie_file.with_suffix("").glob("*.ts"))
                 for serie_file in sorted(Path(checkout, "data-asia").glob("*.ts"))}
    # A name TCGdex gives several sets (by mistake) tells none of them.
    names = Counter(japanese(set_file) for files in set_files.values() for set_file in files)
    result = {"sets": {}, "series": {}, "symbols": {}, "western": {}}
    # TCGdex's English sets, by the CardCorpus set most of their cards were
    # found in: the app shows the logo of one TCGdex has none of yet.
    english = defaultdict(Counter)
    for (set_id, _), (corpus_set, _) in found["data"].items():
        english[set_id][corpus_set] += 1
    for set_id, counted in sorted(english.items()):
        corpus_set = counted.most_common(1)[0][0]
        if sets.get(corpus_set, {}).get("logo"):
            result["western"][set_id] = sets[corpus_set]["logo"]
    for serie_file, files in set_files.items():
        serie = top_id(serie_file)
        own = []
        for set_file in files:
            set_id = top_id(set_file)
            coded = by_code.get((set_id or "").lower(), [])
            named = by_name.get(japanese(set_file), []) if names[japanese(set_file)] == 1 else []
            corpus_set = (votes[set_id].most_common(1)[0][0] if votes[set_id]
                          else coded[0] if len(coded) == 1
                          else named[0] if len(named) == 1 else None)
            if corpus_set and logo(corpus_set):
                result["sets"][set_id] = logo(corpus_set)
                own.append(corpus_set)
            if corpus_set and sets[corpus_set].get("symbol"):
                result["symbols"][set_id] = sets[corpus_set]["symbol"]
        if serie and serie != "null" and own:
            # An expansion first: a series' promos come out before it.
            first = min(own, key=lambda corpus_set: (sets[corpus_set].get("type") != "expansion",
                                                     (sets[corpus_set].get("released") or {}).get("date") or "9999"))
            result["series"][serie] = logo(first)
    result["sets"] = dict(sorted(result["sets"].items()))
    result["symbols"] = dict(sorted(result["symbols"].items()))
    return result


def picture(card):
    """The id of a card's picture on CardCorpus's image mirror (index.json's
    `pictures` recipe), None without one."""
    return ((card.get("picture") or {}).get("front") or {}).get("image")


def finish(card):
    """The finish of a card's standard print, as TCGdex names it (CardCorpus's
    when TCGdex has no name for it), None when unknown."""
    standard = next((variant for variant in card.get("variants") or []
                     if variant.get("id") == card.get("defaultVariant")), {})
    found = standard.get("finish") or (card.get("differsInSet") or {}).get("finish")
    return FINISHES.get(found, found)


def variant_picture(card, variant):
    """The picture of a card's variant (its id) when it is not the card's."""
    if not card or not variant:
        return None
    found = next((picture(their) for their in card.get("variants") or [] if their.get("id") == variant), None)
    return found if found != picture(card) else None


def card_files(checkout):
    """{(TCGdex set id, card number): its file} of the international cards."""
    files = {}
    for set_file in Path(checkout, "data").glob("*/*.ts"):
        set_id = re.search(r"""\bid:\s*['"]([^'"]+)['"]""", set_file.read_text(encoding="utf-8"))
        if set_id and set_file.with_suffix("").is_dir():
            for card_file in set_file.with_suffix("").glob("*.ts"):
                files[set_id.group(1), card_file.stem] = card_file
    return files


def variant_pictures(checkout, cards, found):
    """{TCGdex card id/variantId: [English picture, Italian, French]} of the
    international cards' variants whose CardCorpus variant has a picture of
    its own (1st Edition, Shadowless…), null in a language without one, and
    under "firstEdition" its only 1st Edition one's. The Italian and French
    prints are those of the same number in the set of that language."""
    files = card_files(checkout)
    result = {}
    for (set_id, local_id), (corpus_set, corpus_id) in sorted(found["data"].items()):
        if (set_id, local_id) not in files:
            continue
        ours = tcgdex_variants(files[set_id, local_id].read_text(encoding="utf-8"))
        english = cards.get((corpus_set, corpus_id)) or {}
        translated = [cards.get((f"{language}/" + corpus_set.removeprefix("english/"), corpus_id))
                      if corpus_set.startswith("english/") else None for language in ("italian", "french")]
        first = [variant for variant in ours if "1st-edition" in (variant["stamp"] or [])]
        for variant, theirs in zip(ours, pair_variants(ours, english.get("variants") or [])):
            pictures = [variant_picture(card, theirs) for card in (english, *translated)]
            if any(pictures):
                result[f"{set_id}-{local_id}/{variant_id(variant)}"] = pictures
                # The app keeps copies under TCGdex's plain firstEdition
                # finish too: the card's only 1st Edition print.
                if first == [variant]:
                    result[f"{set_id}-{local_id}/firstEdition"] = pictures
    return result


def prints(snapshot, checkout):
    archive, root, day, sets, _, found, methods = match_cards(snapshot, checkout)

    def load(name):
        return json.loads(archive.read(root + name))

    cards = {(set_id, card["id"]): card for set_id, data in sets.items() for card in data["cards"]}
    paintings = {cards[print_]["painting"]["id"] for prints_ in found.values()
                 for print_ in prints_.values() if "painting" in cards[print_]}
    groups, place = [], {}
    for painting in sorted(paintings):
        for group in load(f"paintings/{painting}.json")["cards"]:
            if len(group) > 1:
                for position, card in enumerate(group):
                    place[(card["set"], card["id"])] = (len(groups), position)
                groups.append([(card["set"], card["id"]) for card in group])
    # A card printed once is its own group: the app shows its picture when
    # TCGdex has none.
    for print_ in sorted({print_ for prints_ in found.values() for print_ in prints_.values()} - place.keys()):
        place[print_] = (len(groups), 0)
        groups.append([print_])
    used = sorted({set_id for group in groups for set_id, _ in group})
    index = {set_id: position for position, set_id in enumerate(used)}
    return {
        "date": day,
        "sets": [[set_id, sets[set_id]["name"], sets[set_id]["language"]] for set_id in used],
        "groups": [[[index[set_id], card_id, picture(cards.get((set_id, card_id), {})),
                     finish(cards.get((set_id, card_id), {}))]
                    for set_id, card_id in group] for group in groups],
        "cards": {folder: {f"{set_id}-{card_id}": list(place[print_])
                           for (set_id, card_id), print_ in sorted(prints_.items())
                           if print_ in place}
                  for folder, prints_ in found.items()},
        # The number printed on a card that TCGdex numbers otherwise (classic
        # collections: 30th-c 001 is 4/102), for the scanner's number reader.
        "printed": {folder: {f"{set_id}-{card_id}": printed
                             for (set_id, card_id), print_ in sorted(prints_.items())
                             if "/" in (printed := (cards[print_].get("number") or {}).get("printed") or "")
                             and number(printed.partition("/")[0]) != number(card_id)}
                    for folder, prints_ in found.items()},
        "logos": logos(checkout, sets, found),
        "variants": variant_pictures(checkout, cards, found),
        "matched": {language: dict(sorted(counted.items())) for language, counted in sorted(methods.items())},
    }


def shine(their):
    """The TCGdex type a CardCorpus finish is one of, None when unknown."""
    named = their.get("finish")
    if not named:
        return None
    if named == "non_holo":
        return "normal"
    # McDonald's confetti foil is a holo in TCGdex.
    if named == "confetti_reverse_holo":
        return "holo"
    return "reverse" if "reverse" in named or named.endswith("_ball") or named in (
        "energy_symbol", "team_rocket_logo_mirror_holo") else "holo"


def stamp_names(stamps):
    """TCGdex's stamps by CardCorpus's names, without their year. A League
    Challenge's is its place and the program."""
    if any(name.endswith("-place") for name in stamps or []):
        return [stamp_name(name) if name.endswith("-place") else "leaguechallenge" for name in stamps]
    return [re.sub(r"(19|20)\d\d", "", STAMPS.get(name, stamp_name(name))) for name in stamps or []
            if name != "1st-edition"]


def version_codes(ours, theirs, expansions=(), sold=None):
    """The code the app keeps a copy of each CardCorpus variant under, from
    the card's TCGdex variants; None for one TCGdex doesn't have, and for
    those that are no version to look for (UNSOUGHT). The names of the
    [expansions], as stamp_name() writes them, tell the stamps that are a
    set's logo; [sold] is {CardCorpus variant id: {market: product}}."""
    sought = [{**their, "edition": EDITIONS["1999-2000-copyright"]} if their.get("edition") == "4th_print" else their
              for their in theirs if their.get("role") not in UNSOUGHT]
    prerelease = any("prerelease" in (their.get("stamp") or "") for their in sought) and not any(
        stamp_name(name) == "prerelease" for variant in ours for name in variant["stamp"] or [])
    reverse = any(their.get("role") == "parallel" and shine(their) == "reverse" and not their.get("stamp")
                  for their in sought) and not any(variant["type"] == "reverse" for variant in ours)

    def read(variant):
        # The EX sets print their logo on every reverse, that TCGdex may write
        # as a plain finish: CardCorpus's plain one. A promo's is the
        # Prerelease stamp.
        if variant["stamp"] == ["set-logo"] and (reverse or variant["type"] == "reverse" and not any(
                other["type"] == "reverse" and not other["stamp"] and not other["foil"] for other in ours)):
            return {**variant, "type": "reverse", "stamp": None}
        if prerelease and variant["stamp"]:
            return {**variant, "stamp": ["prerelease" if name == "set-logo" else name for name in variant["stamp"]]}
        return variant

    seen = [read(variant) for variant in ours]
    staff = {their["id"] for their in sought if "staff" in (their.get("stamp") or "")}
    # pair_variants() takes a stamp for the one that has more words: not the staff's.
    paired = [hit if (hit in staff) == ("staff" in (variant["stamp"] or [])) else None
              for variant, hit in zip(seen, pair_variants(seen, sought, VERSION_FOILS))]

    def alike(variant, their):
        stamps, edition = stamp_names(variant["stamp"]), edition_of(variant)
        stamp = re.sub(r"(19|20)\d\d", "", stamp_name(their.get("stamp") or ""))
        if stamp in expansions:
            stamp = "setlogo"
        return (stamp in map("".join, itertools.permutations(stamps))
                and (not variant["subtype"] or variant["subtype"] in EDITIONS)
                and (their.get("edition") == edition
                     or edition is None and their.get("edition") in (None, "unlimited")))

    def left():
        return ([place for place, hit in enumerate(paired) if not hit and place in regular],
                [their for their in sought if their["id"] not in paired])

    regular = {place for place, variant in enumerate(ours) if (variant["size"] or "standard") == "standard"}
    # The only two left alike, their foil named otherwise or not said; then
    # those of a stamp, whatever they shine like.
    for stamped in (False, True):
        free, rest = left()
        hits = {place: [their["id"] for their in rest if alike(seen[place], their) and (
                    seen[place]["stamp"] if stamped else shine(their) in (None, seen[place]["type"]))] for place in free}
        claims = Counter(hit for found in hits.values() for hit in found)
        for place, found in hits.items():
            if len(found) == 1 and claims[found[0]] == 1:
                paired[place] = found[0]
    # Those of a product no other print or version of the card is sold as,
    # whatever they are called.
    products = [set(variant["thirdParty"].items()) for variant in ours]
    wanted = {their["id"]: set(((sold or {}).get(their["id"]) or {}).items()) for their in sought}
    alone = ({product for product, times in Counter(itertools.chain(*products)).items() if times == 1}
             & {product for product, times in Counter(itertools.chain(*wanted.values())).items() if times == 1})

    def same_product(place, their):
        variant, common = seen[place], products[place] & wanted[their["id"]] & alone
        # Cardmarket sells several stamps as one product: not enough for a
        # stamp only one of the sources says.
        return (common and (bool(variant["stamp"]) == bool(their.get("stamp")) or "tcgplayer" in dict(common))
                and (their["id"] in staff) == ("staff" in (variant["stamp"] or []))
                and (edition_of(variant) is None or their.get("edition") in (None, edition_of(variant))))

    free, rest = left()
    hits = {place: [their["id"] for their in rest if same_product(place, their)] for place in free}
    claims = Counter(hit for found in hits.values() for hit in found)
    for place, found in hits.items():
        if len(found) == 1 and claims[found[0]] == 1:
            paired[place] = found[0]
    # One plain left on each side: the same, its finish unknown or named
    # otherwise, but a reverse is only a parallel; a card's only version is
    # itself.
    free, rest = left()
    plain = [place for place in free if not seen[place]["stamp"] and not seen[place]["subtype"]]
    if len(regular) == len(sought) == len(free) == len(rest) == 1 and rest[0].get("role") == "standard":
        paired[free[0]] = rest[0]["id"]
    elif len(plain) == len(rest) == 1 and not rest[0].get("stamp") and rest[0].get("edition") in (None, "unlimited"):
        if (rest[0].get("role") == "parallel") == (seen[plain[0]]["type"] == "reverse"):
            paired[plain[0]] = rest[0]["id"]
    codes = {hit: f"print:{variant_id(variant)}" for variant, hit in zip(ours, paired) if hit}
    if not ours:
        for their in sought:
            code = PLAIN.get(their.get("finish"))
            if code and code not in codes.values() and not their.get("stamp") and their.get("edition") in (
                    None, "unlimited"):
                codes[their["id"]] = code
        # The only one that shines so, whatever its foil; a stamped one alone.
        kinds = Counter(map(shine, sought))
        for their in sought:
            if (kinds[None] == 0 and kinds[shine(their)] == 1 and their.get("edition") in (None, "unlimited")
                    and (not their.get("stamp") or len(sought) == 1)):
                codes.setdefault(their["id"], shine(their))
    return [codes.get(their["id"]) for their in theirs]


def surely_lacking(ours, theirs, codes, sold):
    """The CardCorpus variants of a card without a code that TCGdex surely
    lacks: none of its prints left could be them, so that one version never
    has two codes. A card's only version is left out: nothing can lack."""
    sought = [(their, code) for their, code in zip(theirs, codes) if their.get("role") not in UNSOUGHT]
    if len(sought) < 2:
        return set()
    free = [variant for variant in ours if (variant["size"] or "standard") == "standard"
            and f"print:{variant_id(variant)}" not in codes]

    def could_be(variant, their):
        product = (sold.get(their["id"]) or {}).get("tcgplayer")
        if product and variant["thirdParty"].get("tcgplayer") not in (None, product):
            return False
        return not variant["stamp"] or bool(their.get("stamp")) or shine(their) in (None, variant["type"])

    return {their["id"] for their, code in sought if not code and not any(could_be(variant, their) for variant in free)}


def settled(codes, lacking, kept, renamed, merged):
    """The codes of a card's versions, {CardCorpus variant id: code}, with one
    of our own (OWN) for those [lacking] in TCGdex, and for the ones [kept]
    under it in the file published before; and what the own codes of then are
    now, {variant id: code}, with those [renamed] before. [merged] are the
    variants CardCorpus made one with another, by id."""
    codes = {variant: code or (OWN + variant if variant in lacking | kept else None) for variant, code in codes.items()}
    now = {}
    for variant in sorted(kept | renamed.keys()):
        last = variant
        while last not in codes and last in merged:
            last = merged[last]
        code = codes.get(last) or renamed.get(variant)
        if code and code != OWN + variant:
            now[variant] = code
    return codes, now


def versions(snapshot, checkout, published=None):
    archive, root, day, sets, marketplaces, found, _ = match_cards(snapshot, checkout)

    def rows_of(set_id, card_id):
        return ((marketplaces.get(set_id) or {}).get(card_id) or {}).get("variants", {})

    # The own codes in the file published before, [published], and the
    # variants CardCorpus made one with another since.
    kept = {language: {card: {code[len(OWN):] for code, _ in rows if code and code.startswith(OWN)}
                       for card, rows in cards.items()}
            for language, cards in ((published or {}).get("cards") or {}).items()}
    renamed = (published or {}).get("renamed") or {}
    merged = defaultdict(dict)
    if f"{root}moved.json" in archive.namelist():
        for move in json.loads(archive.read(f"{root}moved.json"))["moved"]:
            old, new = move["from"], move.get("merged") or {}
            if old["$kind"] == new.get("$kind") == "variant" and (old["set"], old["card"]) == (new["set"], new["card"]):
                merged[old["set"], old["card"]][old["id"]] = new["id"]

    cards = {(set_id, card["id"]): card for set_id, data in sets.items() for card in data["cards"]}
    files = card_files(checkout)
    expansions = {stamp_name(data["name"]) for set_id, data in sets.items()
                  if set_id.startswith("english/") and data.get("name")}
    kinds, result = {}, {language: {} for language in LANGUAGES}
    products, others = ({language: {} for language in LANGUAGES} for _ in range(2))
    for (set_id, local_id), (corpus_set, corpus_id) in sorted(found["data"].items()):
        if (set_id, local_id) not in files:
            continue
        ours = tcgdex_variants(files[set_id, local_id].read_text(encoding="utf-8"))
        for language, catalog in LANGUAGES.items():
            theirs = [their for their in (cards.get(
                (f"{catalog}/{corpus_set.split('/', 1)[1]}", corpus_id)) or {}).get("variants") or []
                if their.get("role") not in UNSOUGHT]
            if not theirs:
                continue
            rows = []
            # TCGplayer sells the English cards only: its products are theirs.
            printed = (f"{catalog}/{corpus_set.split('/', 1)[1]}", corpus_id)
            sold = {variant: {**english, **own} for variant, english, own in (
                (their["id"], rows_of(corpus_set, corpus_id).get(their["id"]) or {},
                 rows_of(*printed).get(their["id"]) or {}) for their in theirs)}
            ids = {variant: {market: own[market]["product"] for market in MARKETS if market in own}
                   for variant, own in sold.items()}
            card = f"{set_id}-{local_id}"
            codes = version_codes(ours, theirs, expansions, ids)
            codes, now = settled(
                dict(zip(ids, codes)), surely_lacking(ours, theirs, codes, ids),
                (kept.get(language) or {}).get(card) or set(), (renamed.get(language) or {}).get(card) or {},
                merged[printed])
            if now:
                others[language][card] = now
            # What prices those TCGdex says nothing of.
            if priced := {variant: [(own.get("tcgplayer") or {}).get("product"), (own.get("tcgplayer") or {}).get("subtype"),
                                    (own.get("cardmarket") or {}).get("product"),
                                    bool((own.get("cardmarket") or {}).get("reverseHolo"))]
                          for variant, own in sold.items() if ids[variant] and codes[variant] == OWN + variant}:
                products[language][card] = priced
            for their in theirs:
                code = codes[their["id"]]
                kind = {key: their[key] for key in ("name", "finish", "edition", "stamp") if their.get(key)}
                if their.get("role") not in MAIN:
                    kind["extra"] = True
                # Several serial codes are one version: not how to recognise it.
                if tell := re.sub(r"\s*The serial code at the bottom reads [\w-]+\.", "",
                                  (their.get("tell") or {}).get("text") or "").strip():
                    kind["tell"] = tell
                rows.append([code, kinds.setdefault(json.dumps(kind, ensure_ascii=False), len(kinds))])
            result[language][f"{set_id}-{local_id}"] = rows
    return {"date": day, "kinds": [json.loads(kind) for kind in kinds], "cards": result,
            "sold": products, "renamed": others}


def write(target, result):
    """Whether [result] is new in the file [target]."""
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n"
    if Path(target).exists() and Path(target).read_text(encoding="utf-8") == text:
        print("unchanged")
        return False
    Path(target).write_text(text, encoding="utf-8")
    return True


def main(command, *args):
    if command == "mirror":
        mirror(*args)
        return
    if command == "versions":
        published = Path("card-versions.json")
        result = versions(*args, json.loads(published.read_text(encoding="utf-8")) if published.exists() else None)
        counted = {language: len(cards) for language, cards in result["cards"].items()}
        if counted["it"] < 15000:
            raise SystemExit(f"only {counted} cards found")
        if write("card-versions.json", result):
            print(f"{result['date']}: {len(result['kinds'])} kinds, cards {counted}")
        return
    if command != "prints":
        raise SystemExit(__doc__)
    result = prints(*args)
    matched = result.pop("matched")
    if len(result["cards"]["data"]) < 15000 or len(result["cards"]["data-asia"]) < 5000:
        raise SystemExit(f"only {sum(map(len, result['cards'].values()))} cards found: {matched}")
    if write("card-prints.json", result):
        print(f"{result['date']}: {len(result['groups'])} groups, matched {matched}")


if __name__ == "__main__":
    main(*sys.argv[1:])
