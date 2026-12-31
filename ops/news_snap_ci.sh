#!/usr/bin/env bash
# 뉴스 2시간 수집(GitHub Actions판, LLM 없음). .github/workflows/news-snap.yml이 부른다. 맥판은 news_snap.sh.
# 쓰는 곳은 캐시 폴더(python3 news.py cachedir)뿐이다. 하나가 실패해도 나머지는 돌고, 끝에 실패로 알린다.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
rc=0
python3 news.py collect KR JP TW --no-threads || rc=1
python3 news_radar.py rank KR JP TW --show 0 || rc=1
python3 news.py outcome --max 8 || rc=1
exit $rc
