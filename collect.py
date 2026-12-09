"""Keep a daily copy of TCGCSV's Pokémon prices for the app.

TCGCSV (https://tcgcsv.com) mirrors TCGplayer's prices once a day and asks
apps not to download from it directly. This runs once a day in the public
repository the app reads, following TCGCSV's usage guidelines: it checks
last-updated.txt first, names itself in the User-Agent, waits 100 ms
between requests and asks only for the Pokémon categories (3 English,
85 Japanese), about 700 requests.

The day is saved as tcgplayer/YYYY/prices-YYYY-MM-DD.tar.gz holding
{day}/{category}/{group}/prices files, the layout of TCGCSV's own archive
that the app reads (tcgplayerMirrorUris in lib/market_price_feeds.dart).
A day already saved is left as it is.
"""
from datetime import datetime, timezone
import gzip
import io
import json
from pathlib import Path
import sys
import tarfile
import time
import urllib.error
import urllib.request

TCGCSV = "https://tcgcsv.com"
AGENT = "PokePokePrices/1.0 (+https://github.com/pamatechapps-png/pokepoke-prices)"
CATEGORIES = (3, 85)


def get(path):
    request = urllib.request.Request(TCGCSV + path, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    finally:
        time.sleep(0.1)


def main(root):
    updated = get("/last-updated.txt").decode().strip()
    day = (datetime.strptime(updated, "%Y-%m-%dT%H:%M:%S%z")
           .astimezone(timezone.utc).date().isoformat())
    target = Path(root) / "tcgplayer" / day[:4] / f"prices-{day}.tar.gz"
    if target.exists():
        print(f"{day} already saved")
        return
    files = []
    for category in CATEGORIES:
        groups = json.loads(get(f"/tcgplayer/{category}/groups"))["results"]
        for group in groups:
            name = f"{day}/{category}/{group['groupId']}/prices"
            try:
                files.append((name, get(f"/tcgplayer/{category}/{group['groupId']}/prices")))
            except urllib.error.HTTPError as error:
                if error.code != 404:  # a group without products
                    raise
    if not any(name.endswith("/3/1840/prices") for name, _ in files):
        raise SystemExit(f"{day}: Pokémon prices incomplete")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, data in files:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(gzip.compress(buffer.getvalue(), mtime=0))
    print(f"{day}: {len(files)} groups, {target.stat().st_size} bytes")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
