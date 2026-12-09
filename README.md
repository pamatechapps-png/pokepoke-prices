# PokePoke prices

Daily TCGplayer prices of Pokémon cards (TCGplayer categories 3, English,
and 85, Japanese), read by the PokePoke app for its price history.

The data comes from TCGplayer through [TCGCSV](https://tcgcsv.com), whose
guidelines ask apps not to download from it directly: this repository
fetches it once a day (`collect.py`, run by a GitHub Actions workflow)
and keeps one file per day.

- `tcgplayer/YYYY/prices-YYYY-MM-DD.tar.gz`: the `prices` files of
  every Pokémon group for that day, as `{day}/{category}/{group}/prices`
  (TCGCSV's own layout). The day is the date of TCGCSV's daily update.

- `product-links.json`: each TCGdex card's Cardmarket and TCGplayer
  product, `{"date": day, "cards": {card id: [cardmarket, tcgplayer]}}`,
  written by `links.py` from TCGdex's
  [cards-database](https://github.com/tcgdex/cards-database) (MIT,
  © TCGdex), so the app prices a list of cards from the day's guides
  without asking for each card's details. No prices in it.

Prices are TCGplayer's (USD). Thanks to TCGCSV for making them available.
