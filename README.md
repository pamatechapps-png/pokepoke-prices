# PokePoke prices

Daily TCGplayer and Cardmarket prices of Pokémon cards (TCGplayer categories 3, English,
and 85, Japanese), read by the PokePoke app for its price history.

The data comes from TCGplayer through [TCGCSV](https://tcgcsv.com), whose
guidelines ask apps not to download from it directly: this repository
fetches it once a day (`collect.py`, run by a GitHub Actions workflow)
and keeps one file per day.

- `tcgplayer/YYYY/prices-YYYY-MM-DD.tar.gz`: the `prices` files of
  every Pokémon group for that day, as `{day}/{category}/{group}/prices`
  (TCGCSV's own layout). The day is the date of TCGCSV's daily update.

- `history/YYYY/YYYY-MM-DD.json.gz` and, once a month is over,
  `history/YYYY/YYYY-MM.json.gz`: the market price of every product in
  cents, compacted from the days above by `history.py` for the app's
  price history.

- `cardmarket/YYYY/YYYY-MM-DD.json.gz`: Cardmarket's public Pokémon
  [Price Guide](https://www.cardmarket.com/en/Pokemon/Data/Price-Guide)
  of that day, as `{product: {printing: cents}}` (`normal` from `trend`,
  `foil` from `trend-holo`), saved daily by `cardmarket.py`. Prices are
  Cardmarket's (EUR). The CardCorpus backfill imports daily trends from
  2026-09-09 through 2026-12-08 with permission from
  [CardCorpus](https://www.cardcorpus.com/docs/prices).

- `market-products.json` and `deck-exclusives.json`: the TCGplayer
  singles the app's market page ranks and the Deck Exclusives cards,
  from TCGCSV, written weekly by `products.py`.

- `card-index.json`: what the app needs to list any TCGdex card without
  asking for its details (rarity, HP, types, its Cardmarket and TCGplayer
  products, TCGdex's Italian translations of the values), and the
  Cardmarket products TCGdex links wrongly. Written weekly by
  `card_index.py` from TCGdex's
  [cards-database](https://github.com/tcgdex/cards-database) (MIT,
  © TCGdex) and Cardmarket's public product catalog. No prices in it.

- `card-versions.json`: the versions (normal, reverse, 1st Edition, Poké
  Ball pattern…) of every international card in Italian, English and
  French, with how to recognise each one, written by `cardcorpus.py
  versions`. Card data from [CardCorpus](https://www.cardcorpus.com),
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), paired with
  TCGdex's variants. No prices or images in it.

- `evolutions.json`: every Pokémon species, what it evolves from and
  its names, written weekly by `evolutions.py` from the same
  cards-database.

- `scan-packs.json`: the scanner's packs, assets of the release
  [`scan-packs`](https://github.com/pamatechapps-png/pokepoke-prices/releases/tag/scan-packs):
  visual signatures (12×12 grey samples) and perceptual hashes, no
  images, of each region's cards (`intl`: Italian and English; `ja`),
  with each file's size and SHA-256. `build_scan_index.py` updates them
  weekly from [TCGdex](https://tcgdex.dev)'s card images.

Prices are TCGplayer's (USD). Thanks to TCGCSV for making them available.
