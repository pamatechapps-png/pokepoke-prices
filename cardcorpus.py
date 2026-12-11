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
         "groups": [[[set index, CardCorpus card id, picture id or null]]],
         "cards": {TCGdex folder: {TCGdex id: [group index, its place in the group]}},
         "logos": {"sets": {TCGdex Asian set id: picture id},
                   "series": {TCGdex Asian series id: picture id}}}

        TCGdex ids are unique within a folder: "data" holds the international
        cards, "data-asia" the Japanese, Chinese, Korean, Thai and Indonesian
        ones.

        A group is one card printed again: in other languages, or reprinted
        (a CardCorpus painting's "cards"); a card printed once is a group of
        its own, for its picture. A TCGdex card is looked for in the
        CardCorpus catalogs of its set's language: by its TCGplayer and
        Cardmarket products (the number settles a product two cards share,
        or one TCGdex links to the card beside it), then by number in the
        set the others were found in, then by the set's code.
"""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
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


def languages(source):
    """The languages a set or card file names it in, as CATALOGS' keys."""
    names = re.search(r"\bname:\s*\{([^}]*)\}", source)
    named = re.findall(r"^\s*'?([a-z]{2}(?:-[a-z]{2})?)'?\s*:", names.group(1), re.M) if names else []
    return [code for code in CATALOGS if code in named]


def tcgdex_sets(checkout):
    """{folder: {set id: (language, codes, {card id: (language, {products})})}}
    of a cards-database checkout. A card is in its set's language when its
    name is, else in the first other one (promo sets mix languages)."""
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
                codes.add(set_id.lower())
            products = {}
            for card_file in sorted(cards.glob("*.ts")):
                card = card_file.read_text(encoding="utf-8")
                named = languages(card) if folder == "data-asia" else []
                blocks = re.findall(r"thirdParty:\s*\{([^}]*)\}", card)
                products[card_file.stem] = (
                    language if not named or language in named else named[0],
                    {(market, int(value)) for block in blocks for market in MARKETS
                     for value in re.findall(rf"\b{market}:\s*(\d+)", block)})
            found[folder][set_id] = (language, codes, products)
    return found


def match_cards(snapshot, checkout):
    archive = zipfile.ZipFile(snapshot)
    root = next(name for name in archive.namelist() if name.endswith("/v1/index.json"))[:-len("index.json")]
    day = re.search(r"(\d{4}-\d{2}-\d{2})/v1/$", root).group(1)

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
    by_code = defaultdict(list)
    for set_id, data in sets.items():
        if data.get("code"):
            by_code[(data["id"].split("/")[0], data["code"].lower())].append(set_id)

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
        for set_id, (language, codes, products) in tcgdex.items():
            votes = Counter()
            for card_id, (card_language, owned) in products.items():
                candidates = {print_ for product in owned for print_ in sold[product]
                              if print_[0].split("/")[0] in CATALOGS[card_language]}
                if len(candidates) > 1:
                    candidates = {c for c in candidates if number(c[1]) == number(card_id)}
                if len(candidates) == 1:
                    theirs = next(iter(candidates))
                    # A product TCGdex links to the card beside it: the number wins.
                    if number(theirs[1]) != number(card_id):
                        theirs = by_number(theirs[0], card_id) or theirs
                    found[folder][set_id, card_id] = theirs
                    votes[theirs[0]] += 1
                    methods[card_language]["product"] += 1
            ranked = votes.most_common(2)
            if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
                theirs, method = ranked[0][0], "number"
            else:
                same = {s for catalog in CATALOGS[language] for code in codes for s in by_code[(catalog, code)]}
                theirs, method = (same.pop(), "code") if len(same) == 1 and not votes else (None, "none")
            for card_id, (card_language, _) in products.items():
                if (set_id, card_id) in found[folder]:
                    continue
                if (theirs and theirs.split("/")[0] in CATALOGS[card_language]
                        and (hit := by_number(theirs, card_id))):
                    found[folder][set_id, card_id] = hit
                    methods[card_language][method] += 1
                else:
                    methods[card_language]["none"] += 1

    return archive, root, day, sets, marketplaces, found, methods


def logos(checkout, sets, found):
    """The pictures of TCGdex's Asian sets and series, which TCGdex has none
    of: a set has the logo (else the symbol) of the CardCorpus set most of
    its cards were found in, else of the Japanese one with its id as code,
    else with its Japanese name; a series the one of its first expansion
    (else set) with one."""
    votes = defaultdict(Counter)
    for (set_id, _), (corpus_set, _) in found["data-asia"].items():
        votes[set_id][corpus_set] += 1
    by_code = defaultdict(list)
    for corpus_set, data in sets.items():
        if data.get("code") and corpus_set.startswith("japanese/"):
            by_code[data["code"].lower()].append(corpus_set)

    def logo(corpus_set):
        return sets[corpus_set].get("logo") or sets[corpus_set].get("symbol")

    def norm(name):
        return re.sub(r"[\s.…・、!！]", "", name or "").lower()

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
    result = {"sets": {}, "series": {}}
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
        if serie and serie != "null" and own:
            # An expansion first: a series' promos come out before it.
            first = min(own, key=lambda corpus_set: (sets[corpus_set].get("type") != "expansion",
                                                     (sets[corpus_set].get("released") or {}).get("date") or "9999"))
            result["series"][serie] = logo(first)
    result["sets"] = dict(sorted(result["sets"].items()))
    return result


def picture(card):
    """The id of a card's picture on CardCorpus's image mirror (index.json's
    `pictures` recipe), None without one."""
    return ((card.get("picture") or {}).get("front") or {}).get("image")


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
        "groups": [[[index[set_id], card_id, picture(cards.get((set_id, card_id), {}))]
                    for set_id, card_id in group] for group in groups],
        "cards": {folder: {f"{set_id}-{card_id}": list(place[print_])
                           for (set_id, card_id), print_ in sorted(prints_.items())
                           if print_ in place}
                  for folder, prints_ in found.items()},
        "logos": logos(checkout, sets, found),
        "matched": {language: dict(sorted(counted.items())) for language, counted in sorted(methods.items())},
    }


def main(command, *args):
    if command == "mirror":
        mirror(*args)
        return
    if command != "prints":
        raise SystemExit(__doc__)
    result = prints(*args)
    matched = result.pop("matched")
    if len(result["cards"]["data"]) < 15000 or len(result["cards"]["data-asia"]) < 5000:
        raise SystemExit(f"only {sum(map(len, result['cards'].values()))} cards found: {matched}")
    target = Path("card-prints.json")
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n"
    if target.exists() and target.read_text() == text:
        print("unchanged")
        return
    target.write_text(text)
    print(f"{result['date']}: {len(result['groups'])} groups, matched {matched}")


if __name__ == "__main__":
    main(*sys.argv[1:])
