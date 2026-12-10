#!/usr/bin/env bash
# Pushes this workflow's commits with index.json written again from every
# file, after pulling what the other workflows pushed meanwhile. Two
# workflows that publish at once never drop each other's work: the index
# is derived from the files, never edited. Run from the mirror's root,
# after committing the workflow's own files.
set -euo pipefail
pause=${PUBLISH_RETRY_SECONDS:-10}
bot=(-c user.name="github-actions[bot]"
     -c user.email="41898282+github-actions[bot]@users.noreply.github.com")
for attempt in 1 2 3 4 5; do
  # Only index.json can conflict: the upstream one is taken, then written
  # again below.
  git "${bot[@]}" pull -q --rebase -X ours origin main
  python3 publish_index.py
  git add index.json
  git diff --cached --quiet || git "${bot[@]}" commit -q -m "Index of the published files"
  if git push -q origin HEAD:main; then exit 0; fi
  sleep $((attempt * pause))
done
echo "publish.sh: push refused 5 times" >&2
exit 1
