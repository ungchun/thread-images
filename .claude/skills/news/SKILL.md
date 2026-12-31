---
name: news
description: 나라마다 하나인 회사 공식 계정(news.json accounts, 지금은 일본 trace_jp_corca)에 계정마다 하루 1개, 그 나라에서 반응이 날 만한 생활·날짜 소식을 그 나라 말로 다시 써서 예약하고(TW·JP는 한 번 걸러 직접 만든 카드 캐러셀), 순서가 되면 Trace 홍보 글을 끼운다. "뉴스 돌려", "뉴스 계정 예약", "뉴스 초안", "뉴스 성과", "뉴스 글 빼"처럼 뉴스 계정 운영을 할 때, 그리고 news_daily.sh의 무인 실행에서 쓴다. 경계: 일반 홍보 라운드는 threads 스킬이다. 이 계정들은 이 스킬로만 예약한다.
---

# 뉴스 계정 운영

기준 문서는 `research/news/profile.md`(무엇을 고르나)와 `research/news/formats.md`(어떤 꼴로 쓰나)다. 글을 고르거나 쓰기 전에 매번 둘 다 읽는다. 진행 상태는 `research/news/STATE.md`에 있다.

```
news.json                 계정(나라·언어·시간대·칸 시각)·단계(ramp)·홍보 간격·소스·Threads 검색 낱말
news.py                   collect · due · probe · judge · check · add · cancel · ship · outcome · learn · report
news_radar.py             고르는 머리: 스냅샷 → 열기(오르는 속도) → 묶기 → 순위 → 후보표
news/log.jsonl            add·cancel 기록. gate.py가 뉴스 계정 예약이 news.py로 들어왔는지 이걸로 본다
news/judgments.jsonl      후보 판정 기록(고른 것·안 고른 것 모두). news/outcomes.jsonl은 판정 24~60시간 뒤 결과
research/news/learn.md    나간 글 성적·판정 적중률·고칠 점(news.py learn이 만든다)
<캐시>/rank/<나라>.json   후보표(news_radar.py rank). 2시간 수집(news_snap.sh)이 갱신한다. <캐시>는 `python3 news.py cachedir`가 알려 주는 폴더
texts/trace/news/<kr|jp|tw>/   뉴스 본문. --- 아래는 noreply 한 줄(답글 없음, 출처는 기록에만). 카드 스펙 <stem>.cards.json도 여기
images/trace/news/<cc>/   뉴스 카드 그림(news_cards.py가 만든 1080x1350만)
news_cards.py             카드 렌더러: render <스펙> <폴더> · selfcheck
texts/trace/npromo/       뉴스 계정 홍보 본문. images/trace/npromo/ 그림
<캐시>/<날짜>/<나라>.json   collect 결과(커밋하지 않는다)
```

## 절차

모든 명령은 레포 루트에서 실행한다. 무인 실행은 러너가 `/Users/yoo/github/thread-images-news` 작업 트리를 origin/main에 맞춘 뒤 부른다. **git은 직접 쓰지 않는다.** 올리기는 마지막에 `news.py ship`이 하고, 무인 실행이면 러너가 한다.

1. **자리 보기.** `python3 news.py due`를 실행한다. 비어 있으면 거기서 끝낸다. 각 줄은 `계정 나라 현지시각 news|promo 언어`다. **계정은 하나여도 나라·언어는 줄(날짜)마다 다르다.** 그 줄의 나라로 후보표를 읽고, 그 줄의 언어(ko·ja·zh-TW)로 쓰고, 그 줄의 나라에 맞는 소재·형식·말투를 따른다. 시각은 그 나라의 현지 시각이고, 이미 ±25분 흔들어 놓은 값이라 그대로 쓴다.
2. **후보표 읽기.** `python3 news_radar.py rank <나라…>`를 돌리고 `python3 news.py cachedir`가 알려 주는 폴더 아래 `rank/<나라>.json`을 읽는다. 무인 실행이면 러너가 이미 돌려 두었다. 후보마다 다음이 들어 있다.
   - `score`와 그 쪼갬 `parts`: 열기(오르는 속도), 퍼짐(여러 매체), 검색(Trends), 소재(beat 맞춤), 날짜(가까움).
   - `items`: 묶인 기사들. 제목·요약·signal·링크가 있다.
   - `threads`: 낱말별 Threads 상위 글.
   원자료(`<날짜>/<나라>.json`)는 후보표로 모자랄 때만 본다.
3. **판정.** profile.md "고르는 법"의 fit 기준으로 판정한다. 점수 상위 15개를 보고, 그 아래 40위 안에서 눈에 띄는 것도 본다.
   - 통과 후보와 경계 후보(나라마다 6개까지)는 `python3 news.py probe <나라> "<검색어>"`로 지금 Threads에서 도는지 본다.
     - 검색어는 **그 소식에만 있는 가장 좁은 낱말 하나**다. 예: 「계절관리제」, 「どん兵衛」, 「春節機票」.
     - 「미세먼지」처럼 넓은 말은 소식과 무관하게 늘 커서 판정도 평가도 흐린다.
     - 로그아웃 검색은 여러 낱말이면 0건이 잘 나온다.
     - 좋아요 숫자만 보지 말고 상위 글 본문이 정말 그 소식 얘기인지 읽는다.
   - 본 후보는 고른 것이든 버린 것이든 다 기록한다. 이 기록이 배우기와 12/17 평가의 재료다.
     - **탈락에도 `q`를 단다**(probe는 안 해도 된다). 2시간 수집이 하루 이틀 뒤 그 낱말로 판정 **뒤에** 올라온 글을 세어, 탈락시킨 소식이 실제로 떴는지 본다. 탈락의 결과가 없으면 "통과가 더 잘 맞았나"(lift)를 잴 수 없다.
     - 판정과 예약 사이에 후보표가 다시 만들어져도 id는 지난 3일 표에서 찾는다.
     ```
     python3 news.py judge <나라> <<'EOF'
     {"id":"<후보 id>","verdict":"pass","fit":72,"reason":"한 줄 이유","q":"<그 소식에만 있는 가장 좁은 낱말>"}
     {"id":"…","verdict":"fail","fit":20,"reason":"…","q":"<같은 기준의 낱말>"}
     EOF
     ```
   - fit에는 "formats.md의 그 나라 형식 하나로 바로 써지는가"가 들어간다. 할 일이 7일 넘게 먼 소식(1년 치 달력 등)은 본론으로 통과시키지 않는다.
   - 고르기: 통과 중 fit이 가장 높은 것을 쓴다. `deadline-roundup`은 7일 안에 마감·오픈하는 서로 다른 곳의 이득 3~5건을 묶는다. 후보표에서 모자라면 WebSearch로 이번 주 마감·오픈 항목을 찾아 채운다. 그때 대표 후보 id 하나로 add한다.
   - fit 60 이상 통과가 없으면 `research/news/queue.md`의 상시 소재를 쓰고, 쓴 줄에 `[x 날짜 계정]`을 표시한다. 그것도 없으면 그 자리는 비운다.
4. **사실 확인.** 고른 소식의 원문을 WebFetch로 읽는다. 본문의 날짜·숫자는 원문에 있는 것만 쓴다. 원문 사이트가 robots.txt로 AI 수집을 막으면(Yahoo!ニュース 등) 본문을 가져오지 않는다. 대신 같은 사실을 공식 발표·다른 매체에서 찾는다. 그래도 없으면 그 소재를 버린다. 요일은 python으로 계산해 맞춘다.
5. **쓰기.** formats.md "나라별 쓰는 순서"에서 그 소식에 맞는 형식 하나를 고른다. 그 형식의 틀과 글자 상한, profile.md의 그 나라 말투대로 쓴다. 파일은 `texts/trace/news/<kr|jp|tw>/<YYMMDD>_<계정>_<영문 짧은 키>.txt`다. 폴더는 due 줄의 나라다. 폴더의 나라로 현지어 린터가 언어를 정하고, 칸의 나라와 다르면 add가 막는다.
   ```
   본문(형식의 틀대로. 첫 줄은 "지금 할 일" 신호, 짧게)
   ---
   noreply                       ← 답글 없음. 출처 답글은 달지 않는다(오너 결정 12/02). 출처는 --source로 기록만
   ```
   쓰고 나면 `python3 news.py check <계정> <파일> --at <due의 현지시각> --format <키>`로 그 칸 나라의 글자 상한과 금지어를 먼저 본다. 공식 계정이라 현지어 린터(gate.py)의 block도 예약을 막는다. 자주 걸리는 것: JP는 曜日 없는 날짜(`12/1` → `12/1(火)`), `!!`, 반각 `~`(全角 `〜`는 된다). TW는 대륙 용어(登錄 → 登入), 반각 쉼표(→ `，`). KR은 린터 규칙 표가 없어 "표 없음"만 알리고 통과한다.
   - **카드 날(TW·JP, formats.md "카드 캐러셀")**이면 정보를 카드 스펙 `texts/trace/news/<cc>/<stem>.cards.json`에 쓴다. 다음으로 `python3 news_cards.py render <스펙> images/trace/news/<cc>/`를 실행하고, 나온 PNG를 **전부 Read로 열어** 잘림·줄바꿈·날짜·요일을 본다. 이상하면 스펙을 고쳐 다시 만든다. 본문은 80자 이하 캡션이다. check에도 `--cards <그림,…>`를 붙인다. 스펙의 `handle`은 지금 올리는 계정(`@trace.app_official`)이다. 지난 스펙을 베끼면 개인 계정 이름이 그림에 박힌다. 이번이 카드 날인지는 이 계정의 **같은 나라** 지난 뉴스 글(news/log.jsonl의 `country`·`media`)을 보고 한 번 걸러로 정한다.
6. **예약.** `python3 news.py add <계정> <현지시각> <파일> --topic <나라-소재-키> --format <형식 키> --source <원문 URL> --cluster <후보 id>`를 실행한다. 정리형처럼 원문이 여럿이면 `--source`를 항목마다 한 번씩 단다. 카드 글이면 `--cards trace/news/<cc>/<stem>_1.png,…`를 단다(images/ 아래 경로, 3~7장). `--format`이 없으면 add가 막는다. 형식별 성적은 learn.md에 따로 나온다. 상시 소재면 `--cluster` 대신 `--evergreen`을 단다. 어디서 골랐는지 남아야 나간 글 조회수와 이어 배운다. add는 검사·기록·gate.py를 다 거치고, 막히면 예약하지 않고 되돌린다. 걸린 이유를 고쳐 다시 넣는다. 고칠 수 없으면(같은 소재가 3일 안에 나감 등) 다른 소재로 바꾸거나 자리를 비운다. 금지 소재 낱말에 걸렸지만 생활 안내라 괜찮으면 `--allow 낱말`을 붙인다. 오너가 세션에서 직접 "지금 올려"라고 했을 때만 `--owner`를 붙여 6시간 거를 시간을 생략한다(무인 실행은 쓰지 않는다). 이 판단은 profile.md "올리지 않는 글"을 따른다.
7. **홍보 자리(promo)**일 때:
   - 홍보 차례는 나라별로 센다. 문구도 due 줄의 언어로 쓴다.
   - 세트는 `research/news/promo_sets.md`의 그 나라 다음 세트를 쓴다. 표가 비었으면 그 파일의 규칙대로 posted.log·dashboard*.json 조회수를 보고 `done/images/` 아래에서 고른다. 고른 세트를 `images/trace/npromo/<YYMMDD>_<계정>_<n>.png`로 복사하고, 쓴 줄은 promo_sets.md "쓴 기록"으로 옮긴다.
   - 본문은 최근 뉴스 소재와 이어지게 새로 써서 `texts/trace/npromo/<YYMMDD>_<계정>.txt`에 둔다. 이 계정은 언어가 여럿이라 고정 답글(reply.txt)이 없다. **`---` 아래에 앱 링크 답글을 그 줄의 언어로 직접 쓴다**(첫 줄은 짧은 안내, 다음 줄은 `https://apps.apple.com/app/apple-store/id6503812022?pt=126570331&ct=of_<나라 소문자>&mt=8`). 없으면 check·add가 막는다. 공식이 아닌 우리 계정이 최근 30일에 쓴 이미지·답글 문장은 gate.py 분리 관문이 막으니 다른 것으로 바꾼다. 광고 표기는 하지 않는다.
   - 예약: `python3 news.py add <계정> <시각> <파일> --topic promo-<키> --promo trace/npromo/<그림>,…`.
   - **대조 계정 짝 글:** news.json에 `control`이 있는 계정만 한다(공식 계정에는 없으니 건너뛴다). 같은 날 `control` 계정에도 같은 그림으로 따로 쓴 문구를 1~3시간 어긋나게 넣는다. 그림은 `<YYMMDD>_<대조계정>_<n>.png`로 따로 복사한다. 대조 계정이 그날 이미 글이 있으면 다음 날로 넘긴다.
8. **올리기.** 무인 실행이면 하지 않는다(러너가 한다). 세션이면 `python3 news.py ship -m "news: <요약>"`을 실행한다.
9. **남기기.** 이번에 넣은 것을 한 줄씩 정리한다: 계정, 나라, 현지 시각, 형식, 첫 줄, 소재 키, 출처, 후보 id·fit. 판정한 수(통과/탈락)와 버린 주요 소재의 이유도 짧게 적는다. 무인 실행이면 이 정리가 마지막 출력이다(러너가 오너 알림에 붙인다).

## 배우기

러너가 매 실행 끝에 `python3 news.py learn`을 돌린다. 이 명령은 2시간 수집이 모은 판정 결과를 `news/outcomes.jsonl`에 합치고 `research/news/learn.md`를 새로 쓴다. learn.md에는 다음이 들어간다.
- 나간 글 표: 소재·후보 점수·fit·조회수·기준값 배수. 기준값(news.json `baseline`)이 없는 계정·나라의 글은 배수 비교에서 빠지고, 뺀 글 수가 적힌다.
- 소재별·시간대별 중앙값.
- 판정 적중: 전체 적중률, 통과 적중률, lift, precision@3, 점수·fit과 결과의 순위 상관.
- 오너가 뺀 글(거부 라벨)과 고칠 점 제안.

**월요일 아침 실행**에서는 learn.md의 "고칠 점 제안"을 읽는다.
- 근거가 충분한 제안(소재별 3개 이상, 판정 결과 15개 이상)은 profile.md에 반영한다. "고친 기록"에 날짜와 숫자 근거를 남기고, 절차 9 정리에 적는다.
- formats.md의 가설 판정과 형식 추가·삭제는 무인 실행에서 하지 않는다. 형식별 숫자만 정리에 적는다. 판정 기준은 시도 전에 정해 두었고, 판정은 세션에서 한다.
- news.json(소재 가중치·단계)은 무인 실행에서 고치지 않는다. 제안만 정리에 적고, 세션에서 오너와 본 뒤 고친다.

## 빼기(오너 거부권)

예약 시각은 늘 실행 시점보다 6시간 넘게 뒤다. 오너가 "그 글 빼"라고 하면 어느 세션에서든 `/Users/yoo/github/thread-images-news/news_cancel.sh <texts/… 파일>` 하나만 실행한다. 이 명령은 다음을 한다.
- 매일 실행이 끝나기를 기다린다.
- 전용 작업 트리를 origin/main에 맞춘다.
- cancel과 ship을 한다.

메인 체크아웃(~/github/thread-images)에는 news.py가 없을 수 있고 다른 작업이 섞여 있어 쓰지 않는다. 이미 나간 글은 앱에서 직접 지워야 한다고 알린다.

## 성과

`python3 news.py report`를 실행하면 research/news/report.md가 갱신된다. 조회수는 dashboard*.json 수집분이라 대시보드가 돌아야 바뀐다. 대시보드 전체 갱신은 오너 요청 때만 한다. 판정일은 news.json `judge_on`이다.

## 하지 않는 것

- 뉴스 계정(news.json `accounts`)에 news.py 밖으로 예약하지 않는다(gate.py가 막는다).
- 기사 문장·사진을 옮기지 않는다.
- 광고 표기 낱말을 넣지 않는다. 오너 결정(12/01)이라 다시 묻지 않는다.
- 오너의 다른 앱 이름·흔적을 쓰지 않는다.
- 프로모 코드 문자열을 쓰지 않는다.
