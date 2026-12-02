#!/bin/zsh
# 뉴스 계정 무인 실행: 하루 두 번(launchd ops/news.daily.plist — 06:10·17:40 KST). 손으로 돌려도 된다: ./news_daily.sh
# 빈 자리(news.py due)가 있으면 소식을 모으고 /news 스킬로 글을 써 예약한 뒤 main에 올린다. 빈 자리가 없으면 아무것도 하지 않는다.
# 전용 작업 트리(WT)에서만 돈다. 메인 체크아웃에는 다른 세션 작업이 섞여 있어 건드리지 않고, 오너 알림(pending/news.md)만 거기 쓴다.
set -u
export PATH="$HOME/.local/bin:$HOME/.local/node/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
WT=/Users/yoo/github/thread-images-news
MAIN=/Users/yoo/github/thread-images
CACHE=$HOME/.cache/trace-news
mkdir -p $CACHE $MAIN/pending
LOG=$CACHE/daily.log
stamp() { date "+%Y-%m-%d %H:%M:%S" }

# 잠금: 디렉터리 + pid. 종료 신호(TERM)로 죽어 잠금이 남아도, pid가 없으면 다음 실행이 치우고 간다
LOCK=$CACHE/daily.lock.d
if ! mkdir $LOCK 2>/dev/null; then
  old=$(cat $LOCK/pid 2>/dev/null)
  # pid가 살아 있고 잠금이 3시간 안이면 앞 실행이 도는 중이다(3시간 넘으면 pid 재사용으로 보고 치운다)
  if [ -n "$old" ] && kill -0 $old 2>/dev/null && [ -z "$(find $LOCK -maxdepth 0 -mmin +180)" ]; then
    print "$(stamp) 앞 실행(pid $old)이 아직 돌고 있어 건너뜀" >> $LOG
    exit 0
  fi
  print "$(stamp) 남은 잠금(pid ${old:-없음}) 치움" >> $LOG
  rm -rf $LOCK && mkdir $LOCK || exit 1
fi
print $$ > $LOCK/pid
trap 'rm -rf $LOCK' EXIT
trap 'rm -rf $LOCK; exit 143' TERM INT HUP
# 2시간 수집이 돌고 있으면 끝나기를 10분까지 기다린다(작업 트리를 맞추는 동안 코드가 바뀌지 않게)
for i in {1..60}; do
  sp=$(cat $CACHE/snap.lock.d/pid 2>/dev/null)
  [ -n "$sp" ] && kill -0 $sp 2>/dev/null || break
  sleep 10
done

cd $WT || exit 1
# 늘 origin/main에서 시작한다. 앞 실행이 못 올린 커밋은 버린다(다음 실행이 빈 자리를 다시 채운다)
rm -f $WT/ops/promo_guard.py   # 아래에서 복사해 두는 검사기. 나중에 main에 들어와도 checkout이 막히지 않게 먼저 치운다
git fetch -q origin && git checkout -q --detach origin/main && git reset -q --hard origin/main || { print "$(stamp) git 맞추기 실패" >> $LOG; exit 1; }

# 커밋 훅(ops/promo_guard.py scan-staged)은 메인 체크아웃에만 있는 검사기와 금고를 쓴다. 최신본을 가져와 같은 금고로 검사한다
cp $MAIN/ops/promo_guard.py $WT/ops/promo_guard.py 2>/dev/null
export PROMO_VAULT=$MAIN/accounts/promo_codes.json PROMO_ISSUED=$MAIN/accounts/promo_issued.jsonl

# 오류 줄이 빈 자리로 읽히지 않게: 표준 오류는 로그로 보내고, 종료 코드와 4칸(탭) 줄만 믿는다
due=$(python3 news.py due 2>>$LOG) || { print "$(stamp) news.py due 실패 — 멈춤" >> $LOG; osascript -e 'display notification "news.py due 실패 — daily.log" with title "Trace 뉴스 계정"' 2>/dev/null; exit 1; }
due=$(print -r -- "$due" | awk -F'\t' 'NF>=4')
if [ -z "$due" ]; then
  print "$(stamp) 빈 자리 없음" >> $LOG
  # 채울 자리가 없어도 나간 글 링크는 알린다(12.5시간: 06:10·17:40 사이가 최대 12.5시간이라 빠짐없이)
  posted=$(python3 news.py posted 12.5)
  if [ -n "$posted" ]; then
    { print "## $(date '+%Y-%m-%d %H:%M') 뉴스 계정 — 나간 글"; print -r -- "$posted"; print
      [ -f $MAIN/pending/news.md ] && cat $MAIN/pending/news.md; true
    } > $MAIN/pending/news.md.tmp && mv $MAIN/pending/news.md.tmp $MAIN/pending/news.md
    osascript -e "display notification \"나간 글 $(print -r -- "$posted" | wc -l | tr -d ' ')건 — pending/news.md\" with title \"Trace 뉴스 계정\"" 2>/dev/null
  fi
  exit 0
fi
print "$(stamp) 시작\n$due" >> $LOG
countries=$(print -r -- "$due" | cut -f2 | sort -u)
python3 news.py collect ${=countries} >> $LOG 2>&1
python3 news_radar.py rank ${=countries} --show 15 >> $LOG 2>&1

start=$(date -u +%Y-%m-%dT%H:%M:%S)
# 90분이 지나면 끊는다(perl alarm — 맥에는 timeout 명령이 없다). 걸린 판정·예약은 add 단위로 이미 기록돼 있다
summary=$(perl -e 'alarm shift; exec @ARGV' 5400 "$HOME/.local/bin/claude" -p "/news [무인 예약 실행 — 사람 입력 아님] news.py due의 빈 자리를 스킬 절차 1~7, 9대로 채운다. 글은 research/news/formats.md의 형식 하나로 쓰고 --format을 단다. 후보표(news_radar.py rank)는 이미 만들어 두었다. 판정은 news.py judge로 모두 기록하고, 예약은 --cluster나 --evergreen을 단다. 오늘이 월요일이면 research/news/learn.md의 고칠 점도 스킬 '배우기'대로 본다. git과 news.py ship은 쓰지 않는다(러너가 올린다). 마땅한 소재가 없으면 그 자리는 비운다. 마지막 출력은 절차 9의 정리만 한국어로 쓴다." \
  --permission-mode acceptEdits \
  --allowedTools "Bash" "Read" "Write" "Edit" "Skill" "WebFetch" "WebSearch" 2>&1)
rc=$?
[ $rc -ne 0 ] && summary="(claude 종료 코드 $rc — 시간 초과면 142)\n$summary"
print -r -- "$summary" >> $LOG

python3 news.py learn >> $LOG 2>&1
python3 news.py ship -m "news: 무인 예약 $(date '+%m/%d %H:%M')" >> $LOG 2>&1
shipped=$?
print "$(stamp) 끝 (올리기 종료 코드 $shipped)" >> $LOG

# 오너 알림: 이번에 넣은 예약 + 지난 12시간에 나간 글 링크 → pending/news.md 맨 위, 맥 알림
added=$(python3 news.py since $start)
posted=$(python3 news.py posted 12.5)
n=$( [ -n "$added" ] && print -r -- "$added" | wc -l | tr -d ' ' || print 0)
if [ $shipped -eq 0 ]; then state="올림"; else state="못 올림 — $LOG 확인"; fi
{
  print "## $(date '+%Y-%m-%d %H:%M') 뉴스 계정 예약 ${n}건 ($state)"
  [ -n "$added" ] && print -r -- "$added"
  [ -n "$added" ] && print "빼려면 세션에 \"뉴스 글 빼: <파일>\"이라고 하거나 \`$WT/news_cancel.sh <파일>\`. 나가기 6시간 전까지."
  [ -n "$posted" ] && { print "최근 나간 글:"; print -r -- "$posted"; }
  print "<details><summary>정리</summary>\n"
  print -r -- "$summary" | tail -40
  print "</details>\n"
  [ -f $MAIN/pending/news.md ] && cat $MAIN/pending/news.md
  true
} > $MAIN/pending/news.md.tmp && mv $MAIN/pending/news.md.tmp $MAIN/pending/news.md
osascript -e "display notification \"예약 ${n}건 ($state) — pending/news.md\" with title \"Trace 뉴스 계정\"" 2>/dev/null
exit 0
