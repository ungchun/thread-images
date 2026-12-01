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
- 무인 실행: launchd `ops/news.daily.plist`(06:10·17:40 KST) → `news_daily.sh`. 전용 작업 트리 `~/github/thread-images-news`를 origin/main에 맞춘 뒤 실행한다.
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

## 남은 것 (2단계: 고르는 머리 — 12/03 17:40 첫 무인 실행 전까지)

- [ ] 스냅샷을 쌓는다. 2시간마다 LLM 없이 collect를 돌리고, 결과는 `~/.cache/trace-news/snap/`에 둔다.
- [ ] 열기(heat): 북마크·推·Threads 좋아요가 오르는 속도와 여러 매체에 같이 난 수로 계산한다.
- [ ] 묶기(cluster): 제목 글자 n-gram 유사도로 같은 소식을 묶는다.
- [ ] 순위(rank): heat + 소재(beat) 맞춤 + 날짜 가까움 + 금지어 감점으로 나라별 상위 후보표를 만든다.
- [ ] 판정 기록: 스킬은 후보표를 보고 통과·탈락과 이유를 `news/judgments.jsonl`에 남긴다. 고른 것과 안 고른 것을 다 남긴다.
- [ ] 배우기: 나간 글 조회수 × 소재·형식·시각 → 소재별 성적표 → 주 1회 profile.md 고칠 점 제안.
- [ ] 평가: 12/17에 판정 정확도(precision@k)를 본다. 오너 거부(cancel)는 라벨로 쓴다.
- [ ] 위가 끝나면 launchd를 설치한다. 그 전에는 무인 실행이 없다.
- [ ] 12/10에 홍보 이미지 세트 후보를 미리 고른다(나라별 반응 있던 Trace 세트).
