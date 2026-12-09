"""Write scan-index.json: signatures of the cards the app's scan index lacks.

The app bundles visual signatures of the Italian cards
(assets/scan-index/it.tsv.gz, from build_scan_index.py); cards of newer
expansions are missing until the next build. This file holds theirs:

    {"date": day, "markets": {"it": {card id: signature}}}

Only cards not in scan-index-bundled.txt (the ids of the bundled index) are
downloaded, each once: the signatures already published are kept. The app
adds them to its bundled index (scanIndexUri in lib/market_price_feeds.dart).

    zcat assets/scan-index/it.tsv.gz | cut -f1 > scan-index-bundled.txt
    python3 scan_index.py
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from build_scan_index import load_card, printed_cards


def main(bundled="scan-index-bundled.txt", target="scan-index.json", language="it"):
    skip = set(Path(bundled).read_text().split())
    if len(skip) < 10000:
        raise SystemExit(f"only {len(skip)} bundled ids in {bundled}")
    path = Path(target)
    previous = json.loads(path.read_text())["markets"] if path.exists() else {}
    known = dict(previous.get(language, {}))
    cards = [row for row in printed_cards(language) if row["id"] not in skip]
    pending = [row for row in cards if row["id"] not in known]
    with ThreadPoolExecutor(10) as pool:
        for card_id, code in pool.map(load_card, pending):
            if code is not None:
                known[card_id] = code
    found = {language: {row["id"]: known[row["id"]] for row in sorted(cards, key=lambda row: row["id"])
                        if row["id"] in known}}
    print(f"{language}: {len(cards)} cards missing from the bundled index, "
          f"{len(pending)} downloaded, {len(found[language])} signatures")
    if found == previous:
        print("unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    path.write_text(json.dumps({"date": day, "markets": found}, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
