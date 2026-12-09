"""Write evolutions.json: each Pokémon species, what it evolves from, its names.

    {"date": day,
     "species": {Pokédex number: [number it evolves from or 0,
                                  Italian name, English name, Japanese name]}}

From TCGdex's cards-database (MIT): a species is named by its most common
card name (a card of one species, no suffix, a Basic, Stage 1 or Stage 2),
its parent by the English evolveFrom of those cards. The app bundles its
own copy and takes from this file only the species that copy lacks
(evolutionsUri in lib/market_price_feeds.dart).

    python3 evolutions.py cards-database
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

LANGUAGES = ("it", "en", "ja")


def names(block, source):
    found = re.search(rf"^\t{block}:\s*\{{([^}}]*)\}}", source, re.M)
    return dict(re.findall(r'(\w+):\s*"([^"]+)"', found.group(1))) if found else {}


def species(checkout):
    """Per Pokédex number: name counts per language, parent name counts."""
    found = defaultdict(lambda: {"names": defaultdict(Counter), "parent": Counter()})
    # Sorted: ties between counts go to the first card, the same everywhere.
    for card_file in sorted((*Path(checkout, "data").glob("*/*/*.ts"),
                             *Path(checkout, "data-asia").glob("*/*/*.ts"))):
        source = card_file.read_text(encoding="utf-8")
        dex = re.search(r"^\tdexId:\s*\[\s*(\d+)\s*\]", source, re.M)
        stage = re.search(r'^\tstage:\s*"([^"]+)"', source, re.M)
        if (not dex or not stage or stage.group(1) not in ("Basic", "Stage1", "Stage2")
                or re.search(r"^\tsuffix:", source, re.M)):
            continue
        entry = found[int(dex.group(1))]
        for language, name in names("name", source).items():
            if language in LANGUAGES:
                entry["names"][language][name] += 1
        if stage.group(1) != "Basic" and (parent := names("evolveFrom", source).get("en")):
            entry["parent"][parent] += 1
    return found


def common(counts):
    """The shortest name of two cards or more: regional forms and owners
    ("Paldean Wooper", "Team Rocket's Nidoran") only add words."""
    shared = [name for name, count in counts.items() if count > 1]
    return min(shared, key=len) if shared else counts.most_common(1)[0][0]


def evolutions(checkout):
    found = species(checkout)
    # Older Japanese cards carry machine translations: the most common wins.
    named = {number: {language: common(counts) if language != "ja"
                      else counts.most_common(1)[0][0]
                      for language, counts in entry["names"].items()}
             for number, entry in found.items()}
    by_english = {name["en"]: number for number, name in named.items() if "en" in name}
    result = {}
    for number in sorted(named):
        name = named[number]
        if "en" not in name:
            continue
        parent = found[number]["parent"].most_common(1)
        result[str(number)] = [
            by_english.get(parent[0][0], 0) if parent else 0,
            name.get("it", name["en"]), name["en"], name.get("ja", ""),
        ]
    return result


def main(checkout, target="evolutions.json"):
    found = evolutions(checkout)
    if len(found) < 1000:
        raise SystemExit(f"only {len(found)} species: not a cards-database checkout?")
    assert found["6"][:3] == [5, "Charizard", "Charizard"], found["6"]
    assert found["5"][0] == 4 and found["4"][0] == 0, (found["4"], found["5"])
    path = Path(target)
    if path.exists() and json.loads(path.read_text())["species"] == found:
        print("unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    path.write_text(json.dumps({"date": day, "species": found}, ensure_ascii=False,
                               separators=(",", ":")) + "\n")
    print(f"{day}: {len(found)} species")


if __name__ == "__main__":
    main(*sys.argv[1:])
