#!/bin/zsh
# 뉴스 계정 2시간 수집(launchd ops/news.snap.plist). LLM 없이 돈다:
#   소스 스냅샷 쌓기(열기 = 오르는 속도 계산용) → 후보표 갱신 → 24~60시간 지난 판정의 소재를 Threads에서 다시 찾아 결과 남기기.
# 쓰는 곳은 ~/.cache/trace-news 뿐이다(깃을 건드리지 않는다). 결과는 매일 실행의 news.py learn이 커밋 사본에 합친다.
set -u
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
WT=/Users/yoo/github/thread-images-news
CACHE=$HOME/.cache/trace-news
mkdir -p $CACHE
LOG=$CACHE/snap.log
stamp() { date "+%Y-%m-%d %H:%M:%S" }
# 매일 실행(news_daily.sh)이 살아 있으면 건너뛴다. pid가 죽은 잠금은 무시한다(다음 매일 실행이 치운다)
dp=$(cat $CACHE/daily.lock.d/pid 2>/dev/null)
if [ -n "$dp" ] && kill -0 $dp 2>/dev/null && [ -z "$(find $CACHE/daily.lock.d -maxdepth 0 -mmin +180)" ]; then print "$(stamp) 매일 실행 중이라 건너뜀" >> $LOG; exit 0; fi
SLOCK=$CACHE/snap.lock.d
sp=$(cat $SLOCK/pid 2>/dev/null)
if [ -n "$sp" ] && kill -0 $sp 2>/dev/null; then print "$(stamp) 앞 수집이 돌고 있어 건너뜀" >> $LOG; exit 0; fi
rm -rf $SLOCK; mkdir $SLOCK && print $$ > $SLOCK/pid
trap 'rm -rf $SLOCK' EXIT
trap 'rm -rf $SLOCK; exit 143' TERM INT HUP
cd $WT || exit 1
print "$(stamp) 수집" >> $LOG
python3 news.py collect KR JP TW --no-threads >> $LOG 2>&1
python3 news_radar.py rank KR JP TW --show 0 >> $LOG 2>&1
python3 news.py outcome --max 8 >> $LOG 2>&1
tail -3000 $LOG > $LOG.tmp && mv $LOG.tmp $LOG
exit 0
