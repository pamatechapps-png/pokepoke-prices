"""Write scan-index.json: signatures and hashes of the cards the app's scan
index lacks.

The app bundles visual signatures and perceptual hashes of the Italian cards
(assets/scan-index/it.tsv.gz and it.hash.tsv.gz, from build_scan_index.py);
cards of newer expansions are missing until the next build. This file holds
theirs:

    {"date": day, "markets": {"it": {card id: signature}},
     "hashes": {"it": {card id: 64 hex digits}}}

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
    previous = json.loads(path.read_text()) if path.exists() else {}
    signatures = dict(previous.get("markets", {}).get(language, {}))
    hashes = dict(previous.get("hashes", {}).get(language, {}))
    cards = [row for row in printed_cards(language) if row["id"] not in skip]
    pending = [row for row in cards if row["id"] not in signatures or row["id"] not in hashes]
    with ThreadPoolExecutor(10) as pool:
        for card_id, code in pool.map(load_card, pending):
            if code is not None:
                signatures[card_id], hashes[card_id] = code.split("\t")
    ids = sorted(row["id"] for row in cards if row["id"] in signatures)
    found = {"markets": {language: {i: signatures[i] for i in ids}},
             "hashes": {language: {i: hashes[i] for i in ids}}}
    print(f"{language}: {len(cards)} cards missing from the bundled index, "
          f"{len(pending)} downloaded, {len(ids)} signatures and hashes")
    if found == {key: previous.get(key) for key in found}:
        print("unchanged")
        return
    day = datetime.now(timezone.utc).date().isoformat()
    path.write_text(json.dumps({"date": day, **found}, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
