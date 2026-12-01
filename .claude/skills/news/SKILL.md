---
name: news
description: 한중일 뉴스 파일럿 계정(ac_dd91·haru._81a·yuting._066)에 그 나라에서 반응이 날 만한 생활·날짜 소식을 우리 말로 다시 써서 글로만 예약하고, 순서가 되면 Trace 홍보 글(대조 계정 짝 글 포함)을 끼운다. "뉴스 돌려", "뉴스 계정 예약", "뉴스 초안", "뉴스 성과", "뉴스 글 빼"처럼 뉴스 계정 운영을 할 때, 그리고 news_daily.sh의 무인 실행에서 쓴다. 경계: 일반 홍보 라운드는 threads 스킬이다. 파일럿 기간(12/03~12/17) 동안 이 세 계정은 이 스킬로만 예약한다.
---

# 뉴스 계정 운영

기준 문서는 `research/news/profile.md`다. 글을 고르거나 쓰기 전에 매번 읽는다. 진행 상태는 `research/news/STATE.md`에 있다.

```
news.json                 파일럿 계정·대조 계정·단계(ramp)·홍보 간격·소스·Threads 검색 낱말
news.py                   collect · due · check · add · cancel · ship · report
news/log.jsonl            add·cancel 기록. gate.py가 파일럿 계정 예약이 news.py로 들어왔는지 이걸로 본다
texts/trace/news/<kr|jp|tw>/   뉴스 본문(글만). --- 아래 첫 줄 media: -, 다음 줄 출처
texts/trace/npromo/       파일럿·대조 계정 홍보 본문. images/trace/npromo/ 그림
~/.cache/trace-news/<날짜>/<나라>.json   collect 결과(커밋하지 않는다)
```

## 절차

모든 명령은 레포 루트에서 실행한다. 무인 실행은 러너가 `/Users/yoo/github/thread-images-news` 작업 트리를 origin/main에 맞춘 뒤 부른다. **git은 직접 쓰지 않는다.** 올리기는 마지막에 `news.py ship`이 하고, 무인 실행이면 러너가 한다.

1. **자리 보기.** `python3 news.py due`를 실행한다. 비어 있으면 거기서 끝낸다. 각 줄은 `계정 나라 현지시각 news|promo`다. 시각은 계정 현지 시각이고, 이미 ±25분 흔들어 놓은 값이라 그대로 쓴다.
2. **후보 읽기.** 오늘(KST) `~/.cache/trace-news/<YYYY-MM-DD>/<나라>.json`이 없으면 `python3 news.py collect <나라…>`를 돌린다. `items`는 기사(제목·요약·signal)이고, `threads`는 낱말별 Threads 상위 글이며, `errors`는 막힌 소스다.
3. **고르기.** profile.md의 "고르는 법"대로 고른다. 지금 오르는 것, 계정 소재(beat)에 드는 것, 날짜가 가까운 것이 앞이다. collect에 마땅한 게 없으면 `research/news/queue.md`의 상시 소재를 쓰고, 쓴 줄에 `[x 날짜 계정]`을 표시한다. 그것도 없으면 그 자리는 비운다.
4. **사실 확인.** 고른 소식의 원문을 WebFetch로 읽는다. 본문의 날짜·숫자는 원문에 있는 것만 쓴다. 원문 사이트가 robots.txt로 AI 수집을 막으면(Yahoo!ニュース 등) 본문을 가져오지 않는다. 대신 같은 사실을 공식 발표·다른 매체에서 찾는다. 그래도 없으면 그 소재를 버린다. 요일은 python으로 계산해 맞춘다.
5. **쓰기.** profile.md의 "쓰는 법"과 계정 페르소나대로 쓴다. 파일은 `texts/trace/news/<kr|jp|tw>/<YYMMDD>_<계정>_<영문 짧은 키>.txt`다.
   ```
   본문(첫 줄 훅, 날짜 목록, 질문이나 행동으로 마무리)
   ---
   media: -
   출처: 매체명 https://…        ← 일본 出典：, 대만 來源：
   ```
6. **예약.** `python3 news.py add <계정> <현지시각> <파일> --topic <나라-소재-키> --source <원문 URL>`을 실행한다. add는 검사·기록·gate.py를 다 거치고, 막히면 예약하지 않고 되돌린다. 걸린 이유를 고쳐 다시 넣는다. 고칠 수 없으면(같은 소재가 3일 안에 나감 등) 다른 소재로 바꾸거나 자리를 비운다. 금지 소재 낱말에 걸렸지만 생활 안내라 괜찮으면 `--allow 낱말`을 붙인다. 이 판단은 profile.md "올리지 않는 글"을 따른다.
7. **홍보 자리(promo)**일 때:
   - 그 나라에서 이미 반응이 있었던 Trace 이미지 세트를 고른다. posted.log와 dashboard*.json 조회수에서 고르고, 원본은 `done/images/` 아래에 있다. 고른 세트를 `images/trace/npromo/<YYMMDD>_<계정>_<n>.png`로 복사한다.
   - 본문은 최근 뉴스 소재와 이어지게 새로 써서 `texts/trace/npromo/<YYMMDD>_<계정>.txt`에 둔다. `---` 답글은 쓰지 않아 계정 고정 답글(앱 링크)이 붙게 한다. 광고 표기는 하지 않는다.
   - 예약: `python3 news.py add <계정> <시각> <파일> --topic promo-<키> --promo trace/npromo/<그림>,…`.
   - **대조 계정 짝 글:** 같은 날 news.json의 `control` 계정에도 같은 그림으로 따로 쓴 문구를 1~3시간 어긋나게 넣는다. 그림은 `<YYMMDD>_<대조계정>_<n>.png`로 따로 복사한다. 대조 계정이 그날 이미 글이 있으면 다음 날로 넘긴다.
8. **올리기.** 무인 실행이면 하지 않는다(러너가 한다). 세션이면 `python3 news.py ship -m "news: <요약>"`을 실행한다.
9. **남기기.** 이번에 넣은 것을 한 줄씩 정리한다: 계정, 현지 시각, 첫 줄, 소재 키, 출처. 버린 소재와 이유도 짧게 적는다. 무인 실행이면 이 정리가 마지막 출력이다(러너가 오너 알림에 붙인다).

## 빼기(오너 거부권)

예약 시각은 늘 실행 시점보다 6시간 넘게 뒤다. 오너가 "그 글 빼"라고 하면 `python3 news.py cancel <파일>`을 실행한 뒤 `python3 news.py ship -m "news: 취소 <파일>"`로 올린다. 이미 나간 글은 앱에서 직접 지워야 한다고 알린다.

## 성과

`python3 news.py report`를 실행하면 research/news/report.md가 갱신된다. 조회수는 dashboard*.json 수집분이라 대시보드가 돌아야 바뀐다. 대시보드 전체 갱신은 오너 요청 때만 한다. 판정일은 news.json `judge_on`이다.

## 하지 않는 것

- 파일럿 세 계정에 news.py 밖으로 예약하지 않는다(gate.py가 막는다).
- 기사 문장·사진을 옮기지 않는다.
- 광고 표기 낱말을 넣지 않는다. 오너 결정(12/01)이라 다시 묻지 않는다.
- 오너의 다른 앱 이름·흔적을 쓰지 않는다.
- 프로모 코드 문자열을 쓰지 않는다.
