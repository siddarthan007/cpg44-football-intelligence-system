#!/usr/bin/env bash
# 30 UEFA Euro 2024 matches from StatsBomb open data, used to fit pass completion by length.
cd "$(dirname "$0")/statsbomb" || exit 1
mkdir -p events
python3 -I -c "
import json;m=json.load(open('m.json'));m.sort(key=lambda x:(x['match_date'],x['match_id']));print('\n'.join(str(x['match_id']) for x in m[:30]))" > ids.txt
for i in $(cat ids.txt); do
  for k in 1 2 3; do
    [ -s events/$i.json ] && python3 -I -c "import json,sys;json.load(open('events/$i.json'))" 2>/dev/null && break
    curl -s -m 60 -o events/$i.json https://raw.githubusercontent.com/statsbomb/open-data/master/data/events/$i.json
  done
done
ls events | wc -l; du -sh events
