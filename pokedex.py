"""Write pokedex.json and pokedex-moves.json: each Pokémon species as a
Pokédex shows it, and what each of its forms learns.

From PokeAPI's CSV data (BSD 3-Clause; Pokémon and their names are
trademarks of Nintendo), a checkout of github.com/PokeAPI/pokeapi read from
data/v2/csv: no request to the API. Names and texts are pairs [Italian,
English]; where PokeAPI has no Italian (evolution triggers, shapes,
habitats, growth rates, learn methods, move classes) the Italian is ours.

pokedex.json:

    {"date": day,
     "types": {type: [it, en]},
     "efficacy": {attacking type: {defending type: factor other than 1}},
     "stats": [[it, en]] (HP, Attack, Defense, Sp. Atk, Sp. Def, Speed),
     "abilities": {ability: {"name": [it, en], "text": [it, en]}},
     "eggGroups": {group: [it, en]},
     "species": {Pokédex number: {
         "name": {"it", "en", "ja"}, "genus": [it, en], "text": [it, en]
         (the latest game's Pokédex entry), "generation", "from" (the
         number it evolves from, 0 for none), "evolution": [how it evolves
         from it, every way PokeAPI lists, e.g. {"trigger": [it, en],
         "minLevel": 16}], "gender" (female eighths, -1 genderless),
         "capture", "happiness", "hatch", "growth", "color", "shape",
         "habitat" (pairs, habitat null when unknown), "baby", "legendary",
         "mythical", "eggGroups": [group],
         "forms": [{"id", "name" ([it, en], null for the species itself),
             "default", "height" (dm), "weight" (hg), "experience",
             "types": [type], "stats": [6 numbers], "effort": [6 numbers],
             "abilities": [[ability, hidden]]}]}}}

pokedex-moves.json:

    {"date": day,
     "methods": {method: [it, en]},
     "games": {version group: [it, en]} ("Scarlatto e Violetto"),
     "moves": {move: {"name": [it, en], "type", "class": [it, en],
                      "power", "accuracy", "pp", "priority", "text": [it, en]}},
     "learnsets": {form id: {"game": version group,
                             "moves": [[move, method, level]]}}}

A form's learnset is the one of the latest main game PokeAPI has moves
of it for (a spin-off's, as Legends Z-A or Champions, only without one). Left out: sprites and artwork (images stay crops of the cards'),
where to catch them, and the evolutions' internal conditions
(condition_expression, nature_bitmask).

    python3 pokedex.py pokeapi
"""
from collections import defaultdict
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

IT, EN, JA, KANA = "8", "9", "11", "1"
SPIN_OFFS = {"colosseum", "xd", "lets-go-pikachu-lets-go-eevee", "legends-arceus",
             "legends-za", "champions"}

# Italian where PokeAPI has none.
ITALIAN = {
    "evolution_triggers": {
        "level-up": "Aumento di livello", "trade": "Scambio",
        "use-item": "Uso di uno strumento", "shed": "Muta", "spin": "Giravolta",
        "tower-of-darkness": "Torre del Buio", "tower-of-waters": "Torre dell'Acqua",
        "three-critical-hits": "Tre brutti colpi in una lotta",
        "take-damage": "Danni subiti", "in-battle-level-up": "Aumento di livello in lotta",
        "agile-style-move": "Mossa in stile rapido",
        "strong-style-move": "Mossa in stile vigoroso",
        "recoil-damage": "Danni da contraccolpo", "use-move": "Uso di una mossa",
        "three-defeated-bisharp": "Tre Bisharp sconfitti",
        "gimmighoul-coins": "Monete di Gimmighoul", "meltan-candies": "Caramelle Meltan",
        "unclassified": "Altro"},
    "pokemon_shapes": {
        "ball": "Sfera", "squiggle": "Serpentino", "fish": "Pesce", "arms": "Braccia",
        "blob": "Massa", "upright": "Eretto", "legs": "Zampe", "quadruped": "Quadrupede",
        "wings": "Ali", "tentacles": "Tentacoli", "heads": "Più teste",
        "humanoid": "Umanoide", "bug-wings": "Insetto alato", "armor": "Corazza"},
    "pokemon_habitats": {
        "cave": "Grotte", "forest": "Foreste", "grassland": "Prati",
        "mountain": "Montagne", "rare": "Raro", "rough-terrain": "Terreni impervi",
        "sea": "Mare", "urban": "Città", "waters-edge": "Rive"},
    "growth_rates": {
        "slow": "Lenta", "medium": "Media", "fast": "Veloce",
        "medium-slow": "Medio-lenta", "slow-then-very-fast": "Irregolare",
        "fast-then-very-slow": "Fluttuante"},
    "pokemon_move_methods": {
        "level-up": "Livello", "egg": "Uovo", "tutor": "Insegnamosse", "machine": "MT",
        "stadium-surfing-pikachu": "Pikachu Surf (Stadium)",
        "light-ball-egg": "Uovo con Elettropalla",
        "colosseum-purification": "Purificazione (Colosseum)",
        "xd-shadow": "Mossa Ombra (XD)", "xd-purification": "Purificazione (XD)",
        "form-change": "Cambio di forma", "zygarde-cube": "Zygarde Cubo",
        "train": "Allenamento", "reminder": "Ricordamosse"},
    "move_damage_classes": {"status": "Stato", "physical": "Fisico", "special": "Speciale"},
}


def rows(checkout, table):
    path = Path(checkout, "data", "v2", "csv", f"{table}.csv")
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def clean(text):
    """Pokédex texts keep the games' line breaks and soft hyphens."""
    return re.sub(r"\s+", " ", text.replace(chr(0xad), "")).strip()


def number(value):
    return int(value) if value not in ("", None) else None


class Data:
    """The checkout's tables, each read once."""

    def __init__(self, checkout):
        self.checkout = checkout
        self.cache = {}

    def __call__(self, table):
        if table not in self.cache:
            self.cache[table] = rows(self.checkout, table)
        return self.cache[table]

    def ids(self, table):
        """id: identifier."""
        return {row["id"]: row["identifier"] for row in self(table)}

    def names(self, table, key, column="name", base=None):
        """id: [it, en], the Italian from ITALIAN[base] where PokeAPI has none."""
        found = defaultdict(dict)
        for row in self(table):
            if row["local_language_id"] in (IT, EN) and row[column]:
                found[row[key]][row["local_language_id"]] = clean(row[column])
        italian = ITALIAN.get(base, {})
        ids = self.ids(base) if base else {}
        return {id: [names.get(IT) or italian.get(ids.get(id)) or names.get(EN, ""),
                     names.get(EN) or names.get(IT, "")]
                for id, names in found.items()}

    def version_order(self):
        """The games' rank, by version id and by version group id."""
        if "order" not in self.cache:
            groups = {row["id"]: int(row["order"]) for row in self("version_groups")}
            versions = {row["id"]: groups[row["version_group_id"]]
                        for row in self("versions")}
            self.cache["order"] = {"version_id": versions, "version_group_id": groups}
        return self.cache["order"]

    def latest_texts(self, table, key, version):
        """id: [it, en] flavor_text, each the latest game's that has one; the
        English where there is no Italian."""
        order = self.version_order()[version]
        best = defaultdict(dict)
        for row in self(table):
            language = row["language_id"]
            if language not in (IT, EN) or not row["flavor_text"]:
                continue
            rank = order[row[version]]
            held = best[row[key]].get(language)
            if held is None or rank >= held[0]:
                best[row[key]][language] = (rank, clean(row["flavor_text"]))
        return {id: [texts.get(IT, (0, ""))[1] or texts.get(EN, (0, ""))[1],
                     texts.get(EN, (0, ""))[1]]
                for id, texts in best.items()}


def evolution(row, lookups):
    """How a species evolves, with what PokeAPI names resolved."""
    types, items, moves, locations, regions, forms, triggers = lookups
    resolve = {
        "evolution_trigger_id": ("trigger", triggers),
        "trigger_item_id": ("item", items), "held_item_id": ("heldItem", items),
        "known_move_id": ("knownMove", moves), "used_move_id": ("usedMove", moves),
        "known_move_type_id": ("knownMoveType", types),
        "party_type_id": ("partyType", types), "location_id": ("location", locations),
        "region_id": ("region", regions),
        "required_pokemon_form_id": ("requiredForm", forms),
        "evolved_pokemon_form_id": ("form", forms),
    }
    plain = {
        "minimum_level": "minLevel", "minimum_happiness": "minHappiness",
        "minimum_beauty": "minBeauty", "minimum_affection": "minAffection",
        "relative_physical_stats": "relativeStats", "party_species_id": "partySpecies",
        "trade_species_id": "tradeSpecies", "minimum_move_count": "minMoveCount",
        "minimum_steps": "minSteps", "minimum_damage_taken": "minDamageTaken",
        "percentage_chance": "chance",
    }
    flags = {"needs_overworld_rain": "rain", "turn_upside_down": "upsideDown",
             "needs_multiplayer": "multiplayer", "near_special_rock": "nearRock"}
    found = {}
    for column, value in row.items():
        if value in ("", None):
            continue
        if column in resolve:
            name, table = resolve[column]
            found[name] = table.get(value, value)
        elif column in plain:
            found[plain[column]] = int(value)
        elif column in flags and value == "1":
            found[flags[column]] = True
        elif column == "gender_id":
            found["gender"] = {"1": "female", "2": "male"}[value]
        elif column == "time_of_day":
            found["time"] = value
    return found


def pokedex(checkout):
    data = Data(checkout)
    type_ids = data.ids("types")
    types = {type_ids[id]: name for id, name in data.names("type_names", "type_id").items()
             if id in type_ids}
    efficacy = defaultdict(dict)
    for row in data("type_efficacy"):
        if row["damage_factor"] != "100":
            efficacy[type_ids[row["damage_type_id"]]][type_ids[row["target_type_id"]]] = (
                int(row["damage_factor"]) / 100)
    stat_names = data.names("stat_names", "stat_id")
    ability_ids = data.ids("abilities")
    ability_names = data.names("ability_names", "ability_id")
    ability_texts = data.latest_texts("ability_flavor_text", "ability_id", "version_group_id")
    abilities = {ability_ids[id]: {"name": name, "text": ability_texts.get(id, ["", ""])}
                 for id, name in ability_names.items() if id in ability_ids}
    egg_ids = data.ids("egg_groups")
    egg_groups = {egg_ids[id]: name for id, name
                  in data.names("egg_group_prose", "egg_group_id", base="egg_groups").items()}
    species_eggs = defaultdict(list)
    for row in data("pokemon_egg_groups"):
        species_eggs[row["species_id"]].append(egg_ids[row["egg_group_id"]])

    def pairs(table, key, base):
        found = data.names(table, key, base=base)
        for id, identifier in data.ids(base).items():
            found.setdefault(id, [ITALIAN.get(base, {}).get(identifier, identifier),
                                  identifier])
        return found

    colors = pairs("pokemon_color_names", "pokemon_color_id", "pokemon_colors")
    shapes = pairs("pokemon_shape_prose", "pokemon_shape_id", "pokemon_shapes")
    habitats = pairs("pokemon_habitat_names", "pokemon_habitat_id", "pokemon_habitats")
    growth = pairs("growth_rate_prose", "growth_rate_id", "growth_rates")
    triggers = pairs("evolution_trigger_prose", "evolution_trigger_id", "evolution_triggers")
    lookups = (
        type_ids,
        data.names("item_names", "item_id"),
        data.names("move_names", "move_id"),
        data.names("location_names", "location_id"),
        data.names("region_names", "region_id"),
        {row["id"]: row["identifier"] for row in data("pokemon_forms")},
        triggers)

    evolves = defaultdict(list)
    for row in data("pokemon_evolution"):
        found = evolution(row, lookups)
        if found not in evolves[row["evolved_species_id"]]:
            evolves[row["evolved_species_id"]].append(found)

    species_names = defaultdict(dict)
    genus = defaultdict(dict)
    for row in data("pokemon_species_names"):
        language = row["local_language_id"]
        species_names[row["pokemon_species_id"]][language] = row["name"]
        if row["genus"] and language in (IT, EN):
            genus[row["pokemon_species_id"]][language] = row["genus"]
    texts = data.latest_texts("pokemon_species_flavor_text", "species_id", "version_id")

    # A form's name: its default form's, the full one ("Mega Venusaur") first.
    form_names = defaultdict(dict)
    for row in data("pokemon_form_names"):
        if row["local_language_id"] in (IT, EN) and (row["pokemon_name"] or row["form_name"]):
            form_names[row["pokemon_form_id"]][row["local_language_id"]] = (
                row["pokemon_name"] or row["form_name"])
    default_form = {row["pokemon_id"]: row["id"] for row in data("pokemon_forms")
                    if row["is_default"] == "1"}
    stats = defaultdict(lambda: ([0] * 6, [0] * 6))
    for row in data("pokemon_stats"):
        slot = int(row["stat_id"]) - 1
        if slot < 6:
            stats[row["pokemon_id"]][0][slot] = int(row["base_stat"])
            stats[row["pokemon_id"]][1][slot] = int(row["effort"])
    pokemon_types = defaultdict(list)
    for row in sorted(data("pokemon_types"), key=lambda row: int(row["slot"])):
        pokemon_types[row["pokemon_id"]].append(type_ids[row["type_id"]])
    pokemon_abilities = defaultdict(list)
    for row in sorted(data("pokemon_abilities"), key=lambda row: int(row["slot"])):
        pokemon_abilities[row["pokemon_id"]].append(
            [ability_ids[row["ability_id"]], row["is_hidden"] == "1"])
    forms = defaultdict(list)
    for row in sorted(data("pokemon"),
                      key=lambda row: (row["is_default"] != "1", int(row["id"]))):
        id = row["id"]
        names = form_names.get(default_form.get(id), {})
        default = row["is_default"] == "1"
        forms[row["species_id"]].append({
            "id": row["identifier"],
            "name": None if default or not names else
                    [names.get(IT) or names.get(EN), names.get(EN) or names.get(IT)],
            "default": default,
            "height": number(row["height"]), "weight": number(row["weight"]),
            "experience": number(row["base_experience"]),
            "types": pokemon_types[id], "stats": stats[id][0], "effort": stats[id][1],
            "abilities": pokemon_abilities[id]})

    species = {}
    for row in sorted(data("pokemon_species"), key=lambda row: int(row["id"])):
        id = row["id"]
        names = species_names[id]
        species[id] = {
            "name": {"it": names.get(IT) or names.get(EN, ""), "en": names.get(EN, ""),
                     "ja": names.get(JA) or names.get(KANA, "")},
            "genus": [genus[id].get(IT) or genus[id].get(EN, ""), genus[id].get(EN, "")],
            "text": texts.get(id, ["", ""]),
            "generation": int(row["generation_id"]),
            "from": number(row["evolves_from_species_id"]) or 0,
            "evolution": evolves.get(id, []),
            "gender": int(row["gender_rate"]), "capture": number(row["capture_rate"]),
            "happiness": number(row["base_happiness"]), "hatch": number(row["hatch_counter"]),
            "growth": growth.get(row["growth_rate_id"]),
            "color": colors.get(row["color_id"]), "shape": shapes.get(row["shape_id"]),
            "habitat": habitats.get(row["habitat_id"]),
            "baby": row["is_baby"] == "1", "legendary": row["is_legendary"] == "1",
            "mythical": row["is_mythical"] == "1",
            "eggGroups": species_eggs[id],
            "forms": forms[id]}
    return {"types": types, "efficacy": efficacy,
            "stats": [stat_names.get(str(id), ["", ""]) for id in range(1, 7)],
            "abilities": abilities, "eggGroups": egg_groups, "species": species}


def moves(checkout):
    data = Data(checkout)
    type_ids = data.ids("types")
    move_ids = data.ids("moves")
    method_ids = data.ids("pokemon_move_methods")
    move_names = data.names("move_names", "move_id")
    move_texts = data.latest_texts("move_flavor_text", "move_id", "version_group_id")
    classes = data.names("move_damage_class_prose", "move_damage_class_id",
                         base="move_damage_classes")
    for id, identifier in data.ids("move_damage_classes").items():
        classes.setdefault(id, [ITALIAN["move_damage_classes"].get(identifier, identifier),
                                identifier])
    methods = data.names("pokemon_move_method_prose", "pokemon_move_method_id",
                         base="pokemon_move_methods")
    found = {}
    for row in data("moves"):
        id = row["id"]
        if id in move_names:
            found[row["identifier"]] = {
                "name": move_names[id], "type": type_ids.get(row["type_id"]),
                "class": classes.get(row["damage_class_id"]),
                "power": number(row["power"]), "accuracy": number(row["accuracy"]),
                "pp": number(row["pp"]), "priority": number(row["priority"]),
                "text": move_texts.get(id, ["", ""])}
    groups = {row["id"]: (int(row["order"]), row["identifier"])
              for row in data("version_groups")}
    pokemon_ids = data.ids("pokemon")
    learned = defaultdict(lambda: defaultdict(set))
    for row in data("pokemon_moves"):
        learned[row["pokemon_id"]][row["version_group_id"]].add(
            (move_ids[row["move_id"]], method_ids[row["pokemon_move_method_id"]],
             number(row["level"]) or 0))
    learnsets = {}
    for id, games in learned.items():
        # Spin-offs and Legends teach a few moves their own way: the latest
        # main game first, they only for forms no main game has.
        game = max(games, key=lambda group: (groups[group][1] not in SPIN_OFFS,
                                             groups[group][0]))
        learnsets[pokemon_ids[id]] = {
            "game": groups[game][1],
            "moves": sorted(map(list, games[game]),
                            key=lambda move: (move[1], move[2], move[0]))}
    versions = defaultdict(list)
    names = data.names("version_names", "version_id")
    for row in sorted(data("versions"), key=lambda row: int(row["id"])):
        if row["id"] in names:
            versions[row["version_group_id"]].append(names[row["id"]])
    used = {game["game"] for game in learnsets.values()}
    games = {identifier: [joiner.join(name[language] for name in versions[id])
                          for language, joiner in ((0, " e "), (1, " and "))]
             for id, (_, identifier) in groups.items() if identifier in used}
    return {"methods": {method_ids[id]: name for id, name in methods.items()},
            "games": games, "moves": found, "learnsets": learnsets}


def write(path, found, key):
    """Writes found with today's date, unless only the date would change."""
    path = Path(path)
    if path.exists() and ({**json.loads(path.read_text()), "date": None}
                          == json.loads(json.dumps({**found, "date": None}))):
        print(f"{path.name}: unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    path.write_text(json.dumps({"date": day, **found}, ensure_ascii=False,
                               separators=(",", ":")) + "\n")
    print(f"{path.name}: {day}, {len(found[key])} {key}")


def main(checkout):
    found = pokedex(checkout)
    species = found["species"]
    if len(species) < 1000:
        raise SystemExit(f"only {len(species)} species: not a PokeAPI checkout?")
    charizard = species["6"]
    assert charizard["name"]["it"] == "Charizard" and charizard["from"] == 5, charizard["name"]
    assert charizard["forms"][0]["types"] == ["fire", "flying"], charizard["forms"][0]
    assert species["1"]["genus"][0] == "Pokémon Seme", species["1"]["genus"]
    assert species["2"]["evolution"][0]["minLevel"] == 16, species["2"]["evolution"]
    write("pokedex.json", found, "species")
    learned = moves(checkout)
    assert learned["learnsets"]["bulbasaur"]["moves"], "Bulbasaur learns nothing"
    write("pokedex-moves.json", learned, "learnsets")


if __name__ == "__main__":
    main(*sys.argv[1:])
