#!/bin/zsh
# 오너 거부권: 예약된 뉴스·홍보 글 하나를 뺀다. 어느 세션에서든 이것만 부르면 된다.
#   /Users/yoo/github/thread-images-news/news_cancel.sh texts/trace/news/kr/261204_ac_dd91_x.txt
# 메인 체크아웃은 다른 작업이 섞여 있고 뒤처져 있어 쓰지 않는다. 전용 작업 트리를 origin/main에 맞춘 뒤 취소하고 올린다.
set -u
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
[ $# -eq 1 ] || { print "쓰는 법: $0 <본문 파일 경로(texts/…)>"; exit 2; }
WT=/Users/yoo/github/thread-images-news
MAIN=/Users/yoo/github/thread-images
CACHE=$HOME/.cache/trace-news
for i in {1..90}; do                     # 매일 실행이 돌고 있으면 끝나기를 15분까지 기다린다
  p=$(cat $CACHE/daily.lock.d/pid 2>/dev/null)
  [ -n "$p" ] && kill -0 $p 2>/dev/null || break
  [ $i -eq 1 ] && print "매일 실행(pid $p)이 끝나기를 기다린다…"
  sleep 10
done
mkdir $CACHE/daily.lock.d 2>/dev/null && print $$ > $CACHE/daily.lock.d/pid || { print "잠금을 못 잡았다 — 잠시 뒤 다시"; exit 1; }
trap 'rm -rf $CACHE/daily.lock.d' EXIT
cd $WT || exit 1
rm -f ops/promo_guard.py
git fetch -q origin && git checkout -q --detach origin/main && git reset -q --hard origin/main || { print "git 맞추기 실패"; exit 1; }
cp $MAIN/ops/promo_guard.py ops/promo_guard.py
export PROMO_VAULT=$MAIN/accounts/promo_codes.json PROMO_ISSUED=$MAIN/accounts/promo_issued.jsonl
python3 news.py cancel "$1" && python3 news.py ship -m "news: 취소 $1"
