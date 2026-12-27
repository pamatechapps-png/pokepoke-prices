# PokePoke prices

Daily TCGplayer and Cardmarket prices of Pokémon cards, and the card data
the PokePoke app reads. The files are written automatically; the app
downloads only what changed, by `index.json`.

Prices:

- `tcgplayer/YYYY/prices-YYYY-MM-DD.tar.gz`: TCGplayer's prices (USD) of
  every Pokémon group (categories 3, English, and 85, Japanese) for that
  day, as `{day}/{category}/{group}/prices`. From
  [TCGCSV](https://tcgcsv.com), whose guidelines ask apps not to download
  from it directly: it is read once a day. Thanks to TCGCSV for making
  them available.
- `history/YYYY/YYYY-MM-DD.json.gz` and, once a month is over,
  `history/YYYY/YYYY-MM.json.gz`: the market price of every product in
  cents, compacted from the days above.
- `cardmarket/YYYY/YYYY-MM-DD.json.gz`: Cardmarket's public Pokémon
  [Price Guide](https://www.cardmarket.com/en/Pokemon/Data/Price-Guide)
  of that day, as `{product: {printing: cents}}` (`normal` from `trend`,
  `foil` from `trend-holo`). Prices are Cardmarket's (EUR). The daily
  trends from 2026-09-09 through 2026-12-08 come from
  [CardCorpus](https://www.cardcorpus.com/docs/prices), with permission.
- The release `cardmarket-latest`: today's whole Cardmarket guide.
- `market-products.json` and `deck-exclusives.json`: TCGplayer singles,
  from TCGCSV, weekly.

Cards:

- `catalog-it.json`, `catalog-en.json`, `catalog-fr.json` and
  `catalog-ja.json`: every card, set and series of a language as
  [TCGdex](https://tcgdex.dev) (MIT, © TCGdex) lists them. The sets TCGdex
  lists in Italian or French without their cards take the English ones.
- `card-index.json`: rarity, HP, types and the Cardmarket and TCGplayer
  products of every card, from TCGdex's
  [cards-database](https://github.com/tcgdex/cards-database) (MIT,
  © TCGdex), Cardmarket's public product catalog and
  [CardCorpus](https://www.cardcorpus.com). No prices in it.
- `card-prints.json` and `card-versions.json`: the other prints of every
  card, and its versions (normal, reverse, 1st Edition, Poké Ball
  pattern…) in Italian, English and French. Card data from
  [CardCorpus](https://www.cardcorpus.com),
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), paired with
  TCGdex's cards and variants. No prices or images in them.
- `evolutions.json`: every Pokémon species, what it evolves from and its
  names, from TCGdex's cards-database.
- `pokedex.json` and `pokedex-moves.json`: every species and the moves
  each form learns, from [PokeAPI](https://github.com/PokeAPI/pokeapi)'s
  data (BSD 3-Clause, © Paul Hallett and PokéAPI contributors).
- `scan-packs.json`: the assets of the release `scan-packs`, visual
  signatures and perceptual hashes of the cards, no images, with each
  file's size and SHA-256.
- The releases `cardcorpus-*`: copies of CardCorpus's dataset, CC BY 4.0.

Pokémon and card names are trademarks of their owners. This repository is
not affiliated with The Pokémon Company, Nintendo, Cardmarket or TCGplayer.
