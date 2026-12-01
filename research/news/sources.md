# 생활·일정 화제 뉴스 소스 조사 (한국·일본·대만)

조사일: 2026-12-01 11:30~11:50 KST 한 번에 받은 표본. 표본 하나라서 "맞는 비율"은 그날 한 번의 눈대중이다.
방법: `curl -sS -m 20 -L -A "Mozilla/5.0 (compatible; trace-news-research/0.1)"`, 같은 호스트는 6초 간격, 사이트당 요청 4번 이하(robots 1 + 피드 1~2).
robots 판정은 Python `urllib.robotparser`로 우리 UA(`trace-news-research`, 즉 `User-agent: *` 규칙)에 대해 해당 경로를 돌려 본 결과다.
표기: [본 것] = 직접 받아서 확인, [추정] = 근거로 짐작.
"맞는 비율" 기준: 연휴·공휴일, 티켓팅·공연, 세일, 제도 시행일·요금·가격 변화, iPhone/iOS, 계절 행사, 연말연시, 가벼운 화제. 정치·사건사고는 제외.

공통 주의 [본 것]: 아래 언론사 대부분의 robots.txt가 GPTBot·ClaudeBot·anthropic-ai 등 AI 학습 크롤러를 `Disallow: /`로 막는다(연합뉴스는 제외, 한겨레·경향·매경·야후재팬·NHK·PTT·야후TW 등은 명시). 우리 UA는 일반 `*` 그룹이라 경로상 허용이지만, 이 기사 본문을 LLM에 넣어 학습·가공하는 쓰임은 사이트 의도와 어긋날 수 있다. 제목·날짜만 "소재 신호"로 쓰고 본문은 인용하지 않는 쪽이 안전하다 [추정].

---

## 한국

| 소스 | 주소 | 받아짐 | robots | 갱신 빈도 | 인기 지표 | 맞는 비율 | 비고 |
|---|---|---|---|---|---|---|---|
| Google Trends KR | `https://trends.google.com/trending/rss?geo=KR` | 200, XML 20KB | `Disallow: /explore?`, `/trends/explore?`만. 이 경로 허용 | 10개 항목, 최신 11/30 17:30 PST(약 1시간 전). 수 시간 단위로 바뀜 [본 것] | `ht:approx_traffic`(1000+, 200+ 식) + 관련 기사 `news_item` 제목·링크·언론사 | 10개 중 약 2 (우리카드, 서울식물원, 한국장학재단) | 제목이 키워드뿐("경제", "게임")이라 `news_item` 제목을 같이 봐야 뜻이 잡힘 |
| 연합뉴스 사회 | `https://www.yna.co.kr/rss/society.xml` | 200, 92KB | `Allow:/`, `Disallow: /search/` 등. RSS 경로는 규칙에 없음, 허용 | 120개, 최신 11:31(분 단위) | 없음 | 30개 중 약 7 (입영버스 개통, 9호선 혼잡도 32%p 감소, 방문재활 서비스 도입, 저온화상 주의보) | 필드: 제목·링크·`description`·`pubDate`·`dc:creator`·`media:content`. 지역 소식·부고·게시판이 많아 거름 필요 |
| 연합뉴스 경제 | `https://www.yna.co.kr/rss/economy.xml` | 200, 93KB | 위와 같음 | 120개, 최신 11:33 | 없음 | 30개 중 약 5 (물품보관함 배송 서비스, 은퇴자주택 입주 조건, 주담대 금리 인하) | 인사·부고·`[게시판]` 보도자료 비중 큼 |
| 경향신문 전체 | `https://www.khan.co.kr/rss/rssdata/total_news.xml` | 200, 53KB | `*` 그룹 허용. AI 봇만 차단 | 50개, 최신 11:40 | 없음 | 30개 중 약 7 (경기도 미세먼지 계절관리제 시행, 미수령 퇴직연금 찾아가기, 경찰관 점퍼 20년 만 교체, 2027 서울의 색, 성심당 DCC점) | 분야 섞인 전체 피드라 생활 기사가 정치와 같이 옴. `description` 있음 |
| 동아일보 전체 | `https://rss.donga.com/total.xml` | 200, 88KB | `*` 그룹에 `/news/View` 등 기사 경로 차단, `rss.donga.com/total.xml`은 규칙에 없음. 허용 | 50개, 최신 11:40 | 없음 | 30개 중 약 4 (서울시 외국인 결제앱, 고향사랑기부제 연말 이벤트, 요기패스 Plus 개편) | `media:content` 이미지 있음. 속보·사건 비중 큼 |
| 한국경제 경제 | `https://www.hankyung.com/feed/economy` | 200, 18KB | `*` 그룹에 `/ad/`, `/cp/`, `/html/` 등만. 허용 | 50개, 최신 10:56 | 없음 | 30개 중 약 6 (포카리스웨트 내년부터 1800원, 마카오 노선 취항, 이마트 CM송) | 가격 인상·소비 화제가 많음. 제목·링크·시각만 있고 요약 없음 |
| 매일경제 | `https://www.mk.co.kr/rss/30100041/` | 200, 39KB | AI 봇만 차단, `*` 허용 | 50개, 최신 11:40 | 없음 | 30개 중 약 4 (은행 연말 여행객 3만원, 단기 예금 3%대, 온누리상품권 기준 변경) | 금융 위주. `media:content`·`description` 있음 |
| 한겨레 경제 | `https://www.hani.co.kr/rss/economy/` | 200, 30KB | `*` 그룹은 `/arti/PRINT/`, `/api/` 등만 차단. 허용 | 30개. 항목별 시각 필드 없음(전부 fetch 시각과 같음) | 없음 | 30개 중 약 5 (생맥주 주세 감면, 전세 보증보험금 환급, 공공임대 확대) | 항목에 시각이 없어 "오늘 글인지" 판단 불가. 쓰려면 링크 기사번호나 최초 수집 시각으로 대체 [추정] |
| 뉴시스 사회 | `https://www.newsis.com/RSS/society.xml` | 200, 266KB | Googlebot 등 그룹만 명시, `*` 규칙 확인 못 함(파서는 허용 판정) | 100개, 최신 11:37 | 없음 | 30개 중 약 8 (GMO 완전표시제 이달 말 시행, 방문재활, 외국인 환급 앱, 편의점 직원 잠든 사진) | 가벼운 화제("계산시 눌러주세요") 비율이 높음. 사건사고도 많아 거름 필요 |
| 중앙일보 RSS | `https://rss.joins.com/...` | 실패: DNS 해석 안 됨 | - | - | - | - | 주소 자체가 지금은 없음 [본 것]. 대체 주소는 확인 못 함 |
| ZDNet Korea | `https://zdnet.co.kr/rss/all` | 404 | `*`는 `/Include2/user/`, `/Contents/`만 차단 | - | - | - | 내가 짚은 주소가 틀림 [본 것]. 올바른 RSS 주소는 확인 못 함 |

### 한국 추천

1. 경향신문 전체 RSS `https://www.khan.co.kr/rss/rssdata/total_news.xml` — 생활 제도 변화(시행일)·계절·소소한 화제가 정치와 섞여 가장 고르게 옴. 분 단위 갱신, 요약 있음.
2. 뉴시스 사회 `https://www.newsis.com/RSS/society.xml` — 양이 많고(100개) 가벼운 화제·시행 예정 제도가 자주 걸림. 사건사고는 제목 키워드로 거르면 됨.
3. 한국경제 경제 `https://www.hankyung.com/feed/economy` — 가격 인상·할인·업체 행사처럼 날짜가 걸린 소비 화제. 짧고 깨끗한 피드.
4. 연합뉴스 사회 `https://www.yna.co.kr/rss/society.xml` — 제도 시행·정부 안내를 가장 빨리·정확히 냄. 지역 소식 잡음은 감수.
5. Google Trends KR `https://trends.google.com/trending/rss?geo=KR` — "지금 사람들이 검색하는 것"의 유일한 인기 지표. 키워드 + `news_item`으로 단독 보조 신호용(소재 자체보다 "뜨는지 확인").

한국에는 "많이 본 뉴스" RSS를 찾지 못했다(아래 확인 못 함).

---

## 일본

| 소스 | 주소 | 받아짐 | robots | 갱신 빈도 | 인기 지표 | 맞는 비율 | 비고 |
|---|---|---|---|---|---|---|---|
| Google Trends JP | `https://trends.google.com/trending/rss?geo=JP` | 200, 20KB | 위와 같음, 허용 | 10개, 최신 11/30 18:30 PST | `approx_traffic`(100+~500+) + `news_item` | 10개 중 약 3 (丸亀製麺 1日, 控除, 竜巻) | 키워드만 오므로 `news_item` 확인 필요 |
| Yahoo!ニュース トピックス 国内 | `https://news.yahoo.co.jp/rss/topics/domestic.xml` | 200, 3KB | `*` 그룹 확인. AI 봇 다수 차단, RSS 경로는 파서상 허용 | 8개, 최신 11:40 JST | 없음(편집부가 고른 상위 8개 자체가 지표) | 8개 중 약 2 (季節外れの暖かさ 20℃超, 裁量労働) | 제목·링크·시각·`comments`(코멘트 페이지 링크)만. 제목이 13자 안팎 헤드라인 |
| Yahoo!ニュース トピックス IT | `https://news.yahoo.co.jp/rss/topics/it.xml` | 200, 3KB | 위와 같음 | 8개, 최신 11:39 | 없음 | 8개 중 약 3 (「ダークパターン」手口, 東京コミコン謝罪 手数料過剰請求, 「ドパ親」スマホ) | 다른 분야(`economy`, `entertainment` 등)는 주소 규칙이 같을 것으로 [추정], 직접 받지 않음 |
| はてなブックマーク 人気 暮らし | `https://b.hatena.ne.jp/hotentry/life.rss` | 200, 242KB | `Crawl-delay: 5`. `/hotentry/` 차단 없음, 허용 | 30개, 최신 11:00쯤 JST, 범위 약 2일치 | `hatena:bookmarkcount`(8~508), `hatena:imageurl`, 댓글 목록 URL | 30개 중 약 8 (12/2부터 セブン「飲むどん兵衛」, 2026年に買ってよかったもの, ブラックフライデー, 味噌ラーメンで視界が良くなる話) | 제목에 HTML 숫자 엔티티가 섞여 있어 디코드 필요. 가벼운 화제 비중 높음. 5초 간격 지켜야 함 |
| はてなブックマーク 人気 テクノロジー | `https://b.hatena.ne.jp/hotentry/it.rss` | 200, 192KB | 위와 같음 | 30개, 최신 08:49 JST | 같음 | 30개 중 약 4 (Googleアカウント凍結対策, Siri AI, はてブiPhoneアプリ刷新) | 개발자 글이 많아 iOS·생활 앱 소식만 거름 |
| Impress Watch | `https://www.watch.impress.co.jp/data/rss/1.0/ipw/feed.rdf` | 200, 16KB | Googlebot만 일부 차단, `*` 허용 | 20개, 최신 11:30 | 없음 | 20개 중 약 7 (JR 磁気きっぷ 2031年春廃止, au 値上げ, 東京メトロ クレカ乗車30%還元, 飲む出汁缶) | 가격·요금·교통 제도 소식이 강함. `description` 있음 |
| ITmedia 전체 | `https://rss.itmedia.co.jp/rss/2.0/itmedia_all.xml` | 200, 31KB | 이 호스트 `/robots.txt`는 HTML(noindex 페이지)을 돌려줌. 본 사이트 robots는 확인 못 함 | 50개, 최신 11:25 | 없음 | 50개 중 약 9 (d払い・dポイント キャンペーン 12月1日版, AirPods Pro 3 21%オフ, Google検索履歴AI学習拒否, JR 磁気→QR) | 앞머리 `[ITmedia Mobile]` 같은 분야 태그로 거르기 쉬움. 세일·캠페인 정리 기사가 정기로 나옴 |
| マイナビニュース | `https://news.mynavi.jp/rss/index` | 200, 47KB | `*`는 `/AAMBA` 등 일부만 차단, 허용 | 50개, 최신 11:40 | 없음 | 50개 중 약 10 (しまむら福袋, 丸亀製麺×鬼滅コラボ, スタバ新作, セブン冬限定) | 시즌 한정 상품·캠페인·福袋가 많아 날짜 걸린 소재에 좋음. `img` 필드 있음 |
| GIGAZINE | `https://gigazine.net/news/rss_2.0/` | 200, 33KB | `*` 그룹 `Crawl-delay: 100`. `/news/rss_2.0/` 허용이지만 100초 간격 권고 | 30개, 최신 11:30 | 없음 | 30개 중 약 5 (iPhone Duo, Apple RED 20周年, Gmail 外部送信 2027年1月終了, 午後の紅茶 40周年) | iPhone/Apple 소식 빠름. 하루 한두 번 수집이면 지연 규칙에 걸리지 않음 |
| NHK 国際 | `https://www.nhk.or.jp/rss/news/cat6.xml` | 200, 80KB | AI 봇 다수 차단, `*`는 허용 | 117개, 최신 11:14 | 없음 | 30개 중 0 | 내가 고른 `cat6`은 국제 분야. 생활 분야 코드는 확인 못 함 |
| livedoorニュース | `https://news.livedoor.com/topics/rss/top.xml` | 404 | robots는 `Allow: /` + AI 봇 차단 | - | - | - | 주소 틀림 [본 것]. 올바른 주소는 확인 못 함 |
| ねとらぼ(ITmedia) | `https://rss.itmedia.co.jp/rss/2.0/nlab.xml` | 200이나 HTML(피드 아님) | - | - | - | - | 주소 틀림 [본 것] |

### 일본 추천

1. マイナビニュース `https://news.mynavi.jp/rss/index` — 福袋·한정 메뉴·캠페인 등 시즌 소재 비율이 가장 높음(약 10/50).
2. はてなブックマーク 暮らし `https://b.hatena.ne.jp/hotentry/life.rss` — 유일하게 실제 인기 지표(북마크 수)가 있고, 웃긴 화제·"이번 주 뭐가 올라왔나"를 한 번에 잡음. 5초 지연 규칙만 지킬 것.
3. ITmedia 전체 `https://rss.itmedia.co.jp/rss/2.0/itmedia_all.xml` — 캠페인·요금·iPhone/AirPods 할인·서비스 종료일. `[ITmedia Mobile]` 태그로 필터.
4. Impress Watch `https://www.watch.impress.co.jp/data/rss/1.0/ipw/feed.rdf` — JR·지하철·통신사 요금처럼 날짜가 걸린 제도·가격 변화.
5. Yahoo!ニュース トピックス 国内/IT `https://news.yahoo.co.jp/rss/topics/domestic.xml`, `.../it.xml` — 일본 사람들이 지금 보는 헤드라인 8개. 항목은 적어도 "무엇이 터졌나" 확인용으로 좋음. 다만 AI 봇을 명시 차단하는 사이트라 본문 사용 금지.
(보조) Google Trends JP, GIGAZINE(iOS 소식).

---

## 대만

| 소스 | 주소 | 받아짐 | robots | 갱신 빈도 | 인기 지표 | 맞는 비율 | 비고 |
|---|---|---|---|---|---|---|---|
| Google Trends TW | `https://trends.google.com/trending/rss?geo=TW` | 200, 15KB | 위와 같음, 허용 | 10개, 최신 11/30 18:20 PST | `approx_traffic`(100+~200+) + `news_item` | 10개 중 0~1 (인명·주식·NBA 위주) | 지금 TW는 선거 직후라 정치·인명 쏠림 [추정] |
| Yahoo奇摩新聞 종합 | `https://tw.news.yahoo.com/rss/` | 200, 132KB | AI 봇 다수 차단, `*`는 RSS 경로 허용 | 100개, 최신 10:35(CST) | 없음 | 30개 중 약 4 (健康幣 첫 29.9만 명, 高鐵學生票 논란, 新竹馬拉松 6일 개최) | 선거·연예·사건 쏠림. `content:encoded`에 본문 포함(저장·재게시 금지) |
| Yahoo奇摩新聞 生活 | `https://tw.news.yahoo.com/rss/lifestyle` | 200, 34KB | 위와 같음 | 30개, 최신 10:40 | 없음 | 30개 중 약 6 (普發2萬元 언제 입금·12/6 전 副署, 台中YouBike, 高溫/氣象) | 종합보다 생활 비율 높음. 다른 분야 주소는 같은 규칙으로 보임 [추정] |
| 中央社 生活醫藥 | `https://feeds.feedburner.com/rsscna/lifehealth` | 200, 13KB | `*`는 검색·API 경로만 차단. 이 주소는 feedburner 호스트라 robots 별도 확인 못 함 | 20개, 최신 10:35 | 없음 | 20개 중 약 5 (國道客運 12/1起 업체 교체, 健保放寬7項藥物給付, 威力彩·今彩539 開獎) | 로또 당첨 결과 글이 정기로 나옴. 추첨 일정과 겹쳐 쓸 수 있음 |
| 自由時報 生活 | `https://news.ltn.com.tw/rss/life.xml` | 200, 25KB | `*`는 `Allow: /`. 허용 | 40개, 최신 10:38 | 없음 | 30개 중 약 8 (集鹿大橋 12/30까지 封閉, 2027月曆, 12/7 大雪, 台大 AI 獎助 元旦上路, YouBike 1857站) | 지금 본 TW 소스 중 날짜 걸린 생활 소재가 가장 많음. `description` 있음 |
| PTT 省錢板 Lifeismoney | `https://www.ptt.cc/bbs/Lifeismoney/index.html` | 200, 16KB(HTML, 연령 확인 없음) | `User-agent: *` `Allow: /`. Amazonbot·ClaudeBot 등은 차단 | 첫 페이지 20건, 오늘·어제 글(11/30~12/01) 다수 | 추천(推) 수(11~85, "爆" 표기) | 13건 중 약 9 (LINE POINT, momo 簽到, iPASS MONEY 299-50, 台北捷運Go 看片拿點) | HTML 파싱 필요. 커뮤니티 글이라 게시글 인용 대신 "어떤 쿠폰 날짜가 걸렸나" 신호로만 쓸 것 [추정]. 공지·고정글 섞임 |
| ETtoday 新聞列表 | `https://www.ettoday.net/news/news-list.htm` | 200, 95KB(HTML) | `*`는 `/album/`, `/bob/` 등만 차단, 허용 | 실시간 목록, 최신 시각 확인 못 함 | 없음 | 15개 중 약 2 (연예·정치 쏠림) | RSS 주소를 못 찾음(feedburner 주소 404). HTML 스크래핑은 비추천 |
| 聯合新聞網 | `https://udn.com/rssfeed/news/2/6649?ch=news` | 200이나 항목이 모두 비어 있음(제목·링크 ""·1970년) | `*`는 `/srank/`, `/NEWS/` 등 차단 | - | - | - | 지금은 쓸 수 없음 [본 것]. 다른 분야 번호는 시도 안 함 |
| 三立新聞 | `https://www.setn.com/RSS.aspx?Group=6` | 200이나 RSS가 아니라 HTML 목록 | `*`는 `/search/*`만 차단 | - | - | - | 실제 피드 주소는 확인 못 함 |
| Dcard | `https://www.dcard.tw/service/api/v2/posts?popular=true&limit=30` | 403 | robots는 200, `/emails/activate`만 차단 | - | - | - | 막힘: Cloudflare 응답 [본 것]. 우회하지 않음 |
| Mobile01 | `https://www.mobile01.com/rss/news.xml` | 403 (robots.txt도 403) | 확인 못 함 | - | - | - | 막힘: "Access Denied" [본 것]. 우회하지 않음 |

### 대만 추천

1. 自由時報 生活 `https://news.ltn.com.tw/rss/life.xml` — 도로 통제 기간, 시행 예정 제도, 절기·날씨 등 날짜가 붙은 생활 소재가 가장 많음.
2. PTT 省錢板 `https://www.ptt.cc/bbs/Lifeismoney/index.html` — 세일·포인트·쿠폰 일정의 원천이고 추천 수라는 인기 지표가 있음. HTML 파싱 필요, 게시글 자체는 신호로만.
3. Yahoo奇摩新聞 生活 `https://tw.news.yahoo.com/rss/lifestyle` — 보조금(普發2萬 등)·교통 요금 같은 화제가 여러 매체에서 모여 옴. 선거 직후라 종합 피드는 정치 쏠림.
4. 中央社 生活醫藥 `https://feeds.feedburner.com/rsscna/lifehealth` — 건보 급여·교통 업체 교체·로또 결과처럼 날짜가 확실한 공식 소식.
(보조) Google Trends TW — 지금은 인명 위주라 활용도 낮음. 선거가 지나면 달라질 수 있음 [추정].

---

## 확인 못 함

- 한국 "많이 본 뉴스" RSS: 연합·경향·동아·한경 모두 인기순 전용 피드를 찾지 못함(시도 안 함). 네이버 뉴스 랭킹은 로그인·약관 문제가 있을 것으로 [추정], 접근하지 않음.
- 한국 중앙일보 RSS(`rss.joins.com`은 DNS 안 됨), ZDNet Korea RSS(404): 올바른 주소 미확인. 조선일보 RSS·한국 IT 매체(IT동아, 블로터 등)는 아예 시도하지 않음.
- 일본 NHK 생활 분야(`cat0`~`cat5` 등) 주소, livedoorニュース 피드 주소, ねとらぼ(`nlab`) 피드 주소: 미확인. ITmedia 본 사이트 robots도 미확인(`rss.itmedia.co.jp`가 HTML을 돌려줌).
- 일본 Yahoo トピックス의 `economy`·`entertainment`·`life` 등 다른 분야 주소: 같은 규칙으로 [추정], 직접 받지 않음. Yahoo!リアルタイム検索(트렌드)·Togetter는 시도하지 않음.
- 대만 ETtoday RSS 정식 주소, 聯合新聞網(항목 비어 있음)·三立 RSS 정상 주소: 미확인. UDN은 다른 분야 번호에서 항목이 채워지는지 안 봄.
- 대만 Dcard, Mobile01: Cloudflare·Access Denied로 막힘. 우회하지 않았으므로 내용·robots 확인 못 함.
- Google Trends RSS의 정확한 갱신 주기: 표본 1회로는 "수 시간 단위"까지만 보임. 이 RSS는 공식 API가 아니라 언제든 바뀔 수 있음 [추정].
- "맞는 비율"은 모두 표본 1회·사람 눈대중이다. 요일·시즌에 따라 크게 달라질 수 있어, 며칠 쌓아 다시 재야 한다.
