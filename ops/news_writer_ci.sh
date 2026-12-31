#!/usr/bin/env bash
# 뉴스 무인 작성(GitHub Actions판). .github/workflows/news-writer.yml의 write 잡이 부른다. 맥판은 news_daily.sh.
# 빈 자리(news.py due) → 모으기 → 후보표 → claude가 글쓰기 → 배우기. 체크아웃과 올리기는 워크플로가 한다(이 단계엔 푸시 권한이 없다).
#   ANTHROPIC_API_KEY 또는 CLAUDE_CODE_OAUTH_TOKEN   하나는 있어야 한다. 둘 다면 API 키를 쓴다
#   NEWS_MODEL · NEWS_MAX_TURNS · NEWS_BUDGET_USD    비우면 아래 기본값
#   CLAUDE_BIN                                        claude 실행 파일(시험용)
set -uo pipefail
export TZ=Asia/Seoul     # 러너는 UTC다. 스킬의 "오늘이 월요일이면"과 카드 날짜가 맥에서처럼 한국 날짜로 돌게 한다
cd "$(dirname "$0")/.." || exit 1
output() { echo "$1" >> "${GITHUB_OUTPUT:-/dev/null}"; }
note() { tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"; }

# 종료 코드와 4칸(탭) 줄만 믿는다. 오류 줄이 빈 자리로 읽히지 않게
due=$(python3 news.py due) || { echo "::error::news.py due 실패"; exit 1; }
due=$(printf '%s\n' "$due" | awk -F'\t' 'NF>=4')
if [ -z "$due" ]; then
  echo "빈 자리 없음" | note
  output has_work=no
  exit 0
fi
output has_work=yes
printf '빈 자리\n%s\n' "$due"

# 없는 시크릿은 빈 문자열로 온다. 쓰지 않는 쪽은 아예 지운다
if [ -n "${ANTHROPIC_API_KEY:-}" ]; then unset CLAUDE_CODE_OAUTH_TOKEN
elif [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then unset ANTHROPIC_API_KEY
else echo "::error::열쇠 없음 — ANTHROPIC_API_KEY나 CLAUDE_CODE_OAUTH_TOKEN 시크릿을 넣는다"; exit 1; fi

countries=$(printf '%s\n' "$due" | cut -f2 | sort -u)
# shellcheck disable=SC2086  # 나라 여러 개를 인자로 나눈다
python3 news.py collect $countries || echo "::warning::news.py collect 실패 — 있는 스냅샷으로 간다"
# shellcheck disable=SC2086
python3 news_radar.py rank $countries --show 15 || echo "::warning::news_radar.py rank 실패"

limited() { if command -v timeout >/dev/null; then timeout "$@"; else perl -e 'alarm shift; exec @ARGV' "$@"; fi; }   # 맥에는 timeout이 없다
raw=$(mktemp)
trap 'rm -f "$raw"' EXIT
# 글쓰기 중에 claude가 띄우는 셸(Bash 도구)에는 열쇠를 넘기지 않는다. 웹 글을 읽는 단계라, 읽은 글에 끼워 넣은 지시가
# env를 읽어 밖으로 내보내는 길을 막는다. claude 자신은 열쇠를 그대로 쓰고, 리눅스에서는 /proc으로도 못 읽게 프로세스 공간이 갈린다
# (그래서 이 셸에서는 ps·kill이 바깥 프로세스를 못 본다). 2026-12-30 로컬 실측: 끄면 env에 열쇠 1개, 켜면 0개.
export CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1
limited 5400 "${CLAUDE_BIN:-claude}" -p "/news [무인 예약 실행 — 사람 입력 아님] news.py due의 빈 자리를 스킬 절차 1~7, 9대로 채운다. 글은 research/news/formats.md의 형식 하나로 쓰고 --format을 단다. 후보표(news_radar.py rank)는 이미 만들어 두었다. 판정은 news.py judge로 모두 기록하고, 예약은 --cluster나 --evergreen을 단다. 오늘이 월요일이면 research/news/learn.md의 고칠 점도 스킬 '배우기'대로 본다. git과 news.py ship은 쓰지 않는다(러너가 올린다). 마땅한 소재가 없으면 그 자리는 비운다. 마지막 출력은 절차 9의 정리만 한국어로 쓴다." \
  --permission-mode acceptEdits \
  --allowedTools "Bash" "Read" "Write" "Edit" "Skill" "WebFetch" "WebSearch" \
  --model "${NEWS_MODEL:-sonnet}" --max-turns "${NEWS_MAX_TURNS:-150}" --max-budget-usd "${NEWS_BUDGET_USD:-4}" \
  --no-session-persistence --output-format json > "$raw"
rc=$?

python3 news.py learn || echo "::warning::news.py learn 실패"

# 턴·예산 한도에 걸리면 result 없이 subtype만 error_…로 온다. 그것도 실패로 친다
python3 - "$raw" "$rc" <<'PY' | note
import json, sys
raw, rc = open(sys.argv[1], encoding="utf-8", errors="replace").read(), int(sys.argv[2])
why = f"종료 코드 {rc}" + (" = 시간 초과" if rc in (124, 142) else "")
try:
    d = json.loads(raw)
    d["is_error"]
except (ValueError, TypeError, KeyError):
    print(f"## 무인 작성 실패\n\nclaude 출력이 JSON 결과가 아니다({why})\n\n```\n{raw[-2000:]}\n```")
    sys.exit(1)
kind = str(d.get("subtype") or "")
bad = bool(rc or d["is_error"] or kind.startswith("error"))
print(f"## 무인 작성 {'실패' if bad else '끝'}\n\n- total_cost_usd {d.get('total_cost_usd')} · num_turns {d.get('num_turns')} · "
      f"is_error {d['is_error']} · {why}{' · ' + kind if kind else ''}\n\n{d.get('result') or '(정리 글 없음)'}")
sys.exit(bad)
PY
