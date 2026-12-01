# 뉴스 계정 파일럿 진행 상태

마지막 갱신: 2026-12-01. /clear 뒤에는 이 파일, profile.md, `.claude/skills/news/SKILL.md` 순서로 읽고 이어 간다.

## 목표와 오너 결정 (12/01)

- 한국·일본·대만(대만 = 중국어권)의 죽은 Trace 계정에 그 나라에서 반응이 날 화제 글을 자동으로 올려 살리고, 간간이 홍보 글을 끼운다. btprus(소재 레이더)의 개발 방식을 참고한다.
- 소재는 앱 홍보 계정과 어울리면서 반응을 끌어낼 수 있어야 한다. 그래서 가십이 아니라 날짜가 걸린 생활 소식을 쓴다.
- 홍보 글에 광고 표기를 하지 않는다. 다시 묻지 않는다.
- 12/01 오너 질문: "btprus 참고해서 저 정도 이상의 우리에게 필요한 자동화 만들고 있는 거 맞음?" → 답: 발행 쪽은 앞서지만 고르는 머리(열기·묶기·순위·판정 기록·배우기·평가)가 빠져 있다. 2단계로 채운다(아래).

## 설계

- 파일럿 계정은 ac_dd91(KR), haru._81a(JP), yuting._066(TW)이다.
- 대조 계정은 seoyn.k_97, mio._k27, shu.lin_03이다. 홍보 짝 글만 받는다.
- 단계: 12/03~ 하루 1개, 12/10~ 하루 2개. 판정일은 12/17이다. 홍보는 뉴스 5개가 쌓인 뒤 뉴스 6개마다 1번이다.
- 글만 올린다. 4열에 `text`를 넣으면 run.py가 TEXT로 발행한다. 답글 첫 줄은 `media: -`, 다음 줄에 출처를 단다.
- 무인 실행: launchd `ops/news.daily.plist`(06:10·17:40 KST) → `news_daily.sh`(collect → rank → claude 판정·예약 → learn → ship). 2시간 수집은 `ops/news.snap.plist` → `news_snap.sh`. 전용 작업 트리 `~/github/thread-images-news`를 origin/main에 맞춘 뒤 실행한다.
  1. `news.py due`로 채울 자리를 본다(6~18시간 뒤).
  2. `collect`로 소식을 모은다.
  3. `claude -p "/news …"`가 글을 쓰고 `news.py add`로 넣는다. add는 gate.py를 거친다.
  4. `news.py ship`이 올린다.
  5. `pending/news.md`(메인 체크아웃)에 적고 맥 알림을 띄운다.
- 보호: gate.py가 파일럿 계정의 news.py 밖 예약을 막고, 날짜별 상한은 news.json ramp를 따른다. status.json daily_cap 2는 run.py 발행 직전 상한이다.

## 한 것

- [x] run.py 글만 발행(`text`) + 계정별 daily_cap. 자체 시험 추가.
- [x] gate.py 파일럿 보호.
- [x] separation.py `text` 무시.
- [x] news.json, news.py(collect·due·check·add·cancel·ship·since·posted·report·selfcheck).
- [x] profile.md v1, queue.md, sources.md, study(Threads 48개 낱말), 스킬, 러너, plist.
- [x] ship 충돌 모의 시험: Actions가 마지막 줄을 고친 상태에서 우리가 줄을 더하면, schedule.txt를 다시 맞춰 푸시한다.
- [x] 12/03 첫 글 3개 예약. 첫날은 세 나라 모두 "2027 빨간 날 정리"로 나라별 반응을 비교한다.
  - KR 19:13: 우주항공청 월력요항, 3일 이상 연휴 10번.
  - JP 21:13: 内閣府, 3連休와 有休 1일로 7連休.
  - TW 20:29: 公視, 9個連假, 0補班.
  - 날짜는 원문 확인을 거쳤고 요일은 python으로 계산했다.

## 2단계: 고르는 머리 (12/01 완료)

- [x] **스냅샷.** `news_snap.sh`가 2시간마다 LLM 없이 돈다(launchd `ops/news.snap.plist`).
  - `collect --no-threads`로 `~/.cache/trace-news/snap/<나라>/<UTC>.json`을 쌓는다(7일 보관).
  - 이어서 후보표를 갱신하고 판정 결과를 확인한다.
- [x] **열기·묶기·순위.** `news_radar.py`.
  - 열기: 북마크·推·검색량의 시간당 증가 ÷ 소스 상위 5%.
  - 묶기: 한국어는 낱말(조사 뗌), 일본어·중국어는 2글자 조각. idf 겹침 0.4.
  - 순위: 열기 35, 퍼짐 15, 검색 10, 소재 25, 날짜 15. 금지 소재와 7일 안에 쓴 소식은 뺀다.
  - 결과는 `~/.cache/trace-news/rank/<나라>.json` 상위 40개다.
- [x] **판정 기록.** `news.py probe`(그 소식이 Threads에서 도는지)와 `news.py judge` → `news/judgments.jsonl`. 첫 판정 24건이 들어 있다(12/01, 세션에서 직접).
- [x] **결과·평가.**
  - `news.py outcome`: 판정 24~60시간 뒤 같은 검색어를 다시 찾는다. 기록은 `~/.cache/trace-news/outcomes.jsonl`.
  - `news.py learn`: 그 기록을 `news/outcomes.jsonl`에 합치고 `research/news/learn.md`를 쓴다. 들어가는 것은 나간 글 조회수 × 소재·시간대, precision@3, lift, ρ, 거부 라벨, 고칠 점 제안이다.
  - 월요일 아침 실행은 근거가 충분한 제안을 profile.md에 반영한다.
- [x] **add.** 뉴스 글은 `--cluster <후보 id>`나 `--evergreen`을 달아야 들어간다(배우기 연결).
- [x] **한국 소스 늘림.** 연합 경제·문화, 동아, 매경, SBS 사회. robots로 막힌 곳은 제외했다(네이버·한겨레·뉴스1·더쿠·인스티즈·네이트판).

## 리뷰 반영 (12/01, 독립 리뷰 12건)

- 올리기 충돌: 줄 추가 파일(schedule.txt·news/*.jsonl)은 양쪽 줄을 합치고, learn.md·report.md는 우리 판을 쓴다. 판정은 `~/.cache/trace-news/judgments.jsonl`에도 사본을 남겨, 올리기가 실패해 작업 트리가 초기화돼도 learn이 되살린다.
- 잠금: pid를 남긴다. 죽은 pid나 3시간 넘은 잠금은 다음 실행이 치운다. claude -p는 90분에 끊는다. 2시간 수집에도 따로 잠금을 둔다.
- `due` 오류 줄은 빈 자리로 읽지 않는다. 종료 코드를 보고, 탭 4칸 줄만 받는다.
- 후보표:
  - Trends 항목을 제목으로 가른다(전엔 링크가 같아 10개가 1개로 줄었다).
  - 「」『』《》 안 주어를 지우지 않는다. 주어가 서로 다르면 같은 틀이라도 묶지 않는다(「丸亀製麺」が値上げ ≠ 「すき家」が値上げ).
  - 히라가나끼리 2글자 조각(から·ます)은 뺀다.
  - 날짜 없는 から·起에 날짜 점수를 주지 않는다.
  - 열기는 기준값의 2배에서 만점이다(×2 버그 제거).
- id: 묶음에서 가장 먼저 본 글로 정해 새 기사가 붙어도 바뀌지 않는다. 지난 3일 후보표를 남겨 판정·예약 때 찾는다. 파일은 원자적으로 쓴다.
- 평가:
  - 탈락에도 q를 요구한다.
  - 결과는 판정 **뒤** 글만 센다.
  - 같은 (id, q)는 첫 판정 하나만 센다.
  - 탈락 결과가 없으면 lift를 내지 않는다.
  - 판정 probe와 결과 probe를 섞지 않는다.
- 오너가 뺀 글은 "이미 쓴 소재"에서 빠진다(같은 소식을 다시 쓸 수 있다).
- gate는 지금 단계의 하루 상한을 따른다(전엔 지난 단계 중 최대값).

## 아는 한계

- **한국은 열기가 0이다.** 허용된 커뮤니티 인기 지표가 없어 퍼짐·Trends·probe에 기댄다.
- **probe는 Threads 로그아웃 검색이다.**
  - 여러 낱말이면 0건이 잘 나오고, 넓은 낱말은 소식과 무관한 큰 글이 잡힌다. 그래서 결과 평가는 대리 지표다.
  - 진짜 라벨은 우리 글 조회수다.
  - 검색어는 "그 소식에만 있는 가장 좁은 낱말"로 쓴다(스킬 3).
- **판정 결과 기준은 v1 값이다.** news.json `outcome_hit_likes`(KR 100·JP 150·TW 300). 결과가 30개쯤 쌓이면 나라별 분포를 보고 다시 잡는다.

## 남은 것

- [ ] 12/03 17:40 첫 무인 판정·예약을 확인한다. pending/news.md와 `~/.cache/trace-news/daily.log`을 본다.
- [ ] 12/08(월) 첫 learn 제안을 확인한다.
- [x] 홍보 세트: 첫 홍보는 12/09(뉴스 6개 뒤)다. 짝별 세트를 research/news/promo_sets.md에 골라 두었다(12/01). 대조 쪽은 재사용이다.
- [ ] 12/17 판정: report.md(조회수 기준)와 learn.md(판정 적중)를 같이 본다.
