# AGENTS.md — 마켓 데스크 인수인계

이 파일은 어떤 AI 코딩 도구(Claude Code, Codex, Gemini CLI, Cursor 등)로 작업하든 먼저 읽는 안내서입니다.

## 프로젝트 한 줄 요약

주식 투자에 필요한 지표·브리핑·공시·실적·뉴스·도구를 한 화면에 모은 **개인 투자 홈페이지**.
GitHub Pages로 배포: https://jpark-claude.github.io (이 저장소의 `main` 브랜치가 곧 사이트).

- 사용자: 한국 개인 투자자(반도체·AI 인프라·광통신 중심, MRVL·AMD·NET을 특히 중시). 한국어, 주로 휴대폰으로 본다.
- 처음 만든 도구: Claude (2026년 11~12월). 빌드 도구·프레임워크 없이 정적 파일만 쓴다.

## 구조

```
index.html             사이트 전체 (HTML·CSS·JS가 한 파일, 약 2,000줄). 탭은 JS의 TABS 배열에서 만든다
sw.js, manifest.webmanifest, icons/   PWA(휴대폰 앱 설치). 캐시 이름 market-desk-v1
scripts/fetch_news.py      관심 종목·테크 뉴스 수집 → news.json (표준 라이브러리만 사용)
scripts/build_briefing.py  지수·금리·환율·원자재·헤드라인 수집 → briefing.json
scripts/build_sentiment.py 미국 증시 심리 종합지수(0~100) 계산 → sentiment.json
tickers.json           관심 종목 목록. 기본은 빈 목록([])이 정상이다 — 사용자가 필요할 때 사이트에서 등록한다
                       (도구 탭에서 GitHub 토큰으로 저장하면 이 파일이 갱신되고, 등록된 종목만 뉴스를 모은다)
news.json, briefing.json, sentiment.json   GitHub Actions가 자동 커밋하는 데이터
briefing-ai.json       증시 모닝 브리핑 글 + 테크 브리핑 글 (Claude 예약 작업이 작성)
reports.json, reports/YYYY-MM-DD/*-ko.html  데일리 증권사·운용사 리포트 모음과 한글 해설 (Claude 예약 작업이 작성)
sentiment_manual.json  AAII·NAAIM 주간값 수동 기록 (Claude 예약 작업이 매주 추가)
.github/workflows/     news.yml, briefing.yml, sentiment.yml
```

### 탭 (index.html의 `TABS`)

홈 · 스크리너 · 테크 · 리포트 · 공시 · 실적 · 뉴스 · 내부자거래 · 스톡맵 · 도구

- **홈**: 시장 상태(서울·뉴욕 시계, 미국·한국 장 상태, FOMC), 증시 모닝 브리핑 글(briefing-ai.json의 market), 심리 종합지수.
  시장 개요·관심 종목 시세 위젯과 홈의 RSI 칸은 사용자 요청으로 뺐다(2026-12-25). 관심 종목 등록 칸은 도구 탭으로 옮겼다.
  지수 ETF(VOO·QQQ·SOXX·IWM) RSI 팝업은 그대로: 스크리너가 올리는 `/screener/rsi.json`을 2분마다 읽고 새 구간이면 띄운다
  (70 과매수 부분 익절 · 60 과매수 주의 · 40 과매도 관찰 · 30 과매도 분할매수, 문구는 사용자 지정). 시험: `?rsitest=SOXX:70`.
  한국 장 상태는 `KR_HOLIDAYS`(2027년 말까지, 2027년은 거래소 공고 전 공휴일 기준 — 공고가 나오면 대조)를 반영한다.
- **스크리너**: 같은 사이트의 `/screener/`(별도 저장소 `JPark-claude/screener`가 배포)를 iframe으로 띄운다.
  스크리너 자체를 고치려면 그 저장소에서 작업한다. 서비스 워커는 `/screener/`를 저장하지 않는다.
- **테크**: 미국·해외 테크 브리핑 글(briefing-ai.json의 tech)과 해외 테크 뉴스. **한국 테크 뉴스는 제외**.
- **리포트**: 섹션 제목 '데일리 증권사·운용사 리포트'. 2026-12-28부터 매일 최대 10개(전망·매크로·종목·차트 등 미국 증시 관련 무엇이든,
  중복 제외, 없으면 10개 미만). 종목 리포트는 스크리너 관심종목 기준, MRVL·AMD·NET은 최근 7일 안에 각각 최소 1번. reports.json 의 `days`(최신이 앞, 최근 30일)에 쌓고,
  예전 토요일 주간 모음 `weeks`는 기록으로 남겨 날짜 선택에 함께 보여준다.
  원문 다운로드는 증권사·자산운용사(해외·국내 모두) 자기 공식 홈페이지에 로그인 없이 공개된 파일만, 발행사 공식 주소로만 링크
  (2027-01-02부터 국내 증권사 공식 홈페이지 PDF 허용. 네이버 증권(pstatic) 등 포털·제3자 사본은 계속 금지, 저장소 복사 금지).
- **공시·실적·뉴스·내부자거래**: 종목을 검색해서 보는 탭(`SYMBOL_TABS`). 뉴스는 Yahoo Finance·Google News·Nasdaq 등.
- **스톡맵**: 히트맵·업종 성과 등 외부 위젯·링크.
- **도구**: 관심 종목(등록·GitHub 동기화), 포지션 계산기, 매매 메모(저장 버튼으로 누적, 수정 가능, 브라우저 localStorage에만 저장 · 백업 내보내기/불러오기),
  관심 종목 GitHub 동기화, 앱 설치 안내.
- 차트 탭은 없앴다. 티커를 누르면 TradingView가 새 창으로 열린다.

## 자동화

### GitHub Actions (저장소 안에 있으므로 어떤 도구로 작업해도 그대로 돈다)

| 워크플로 | 일정 (KST) | 하는 일 |
|---|---|---|
| news.yml | 30분마다 | news.json 갱신 |
| sentiment.yml | 화~토 06:20 | sentiment.json 계산 |
| briefing.yml | 화~토 07:30 | briefing.json 수집 |

- 각 워크플로는 데이터 파일을 `main`에 직접 커밋한다. **그래서 push 전에 반드시 `git pull --rebase origin main`.**
- GitHub 예약 실행은 자주 몇 분~몇 시간 늦는다. 급하면 수동 실행:
  `gh api -X POST repos/JPark-claude/JPark-claude.github.io/actions/workflows/<이름>.yml/dispatches -f ref=main`

### Claude 예약 작업 (Claude 계정에 있음 — 다른 도구로 옮기면 따라가지 않는다)

다른 도구로 완전히 옮길 경우, 아래 세 작업은 그 도구의 자동화나 GitHub Actions + LLM API로 새로 만들어야 한다.

1. **모닝 브리핑 글** — 화~토 07:40 KST. Actions 세 개를 수동 실행해 최신 자료를 받고, 웹 검색으로 확인해
   `briefing-ai.json`을 쓴다. 증시 글: 제목 + 3~4문단(600~900자) + '오늘 볼 일정' 최대 3개.
   테크 글: 제목 + 3~5문단(600~1000자) + 출처 3~6개. 신문 기사 같은 문단 글, 헤드라인 나열 금지.
   AAII·NAAIM 최신값이 6일 넘게 비었으면 찾아서 `sentiment_manual.json`에 추가.
   형식: `{"date","written","market":{"title","body":[],"watch":[]},"tech":{"title","body":[],"sources":[{"source","title","url"}]}}`
2. **데일리 증권사 리포트** — 매일 08:07 KST(09:00 전 게시 목표). 종목 리포트는 스크리너 관심종목(`JPark-claude/screener`의 `screener/data/watchlist.json`, 실행마다 새로 읽음)과 고정 종목 MRVL·AMD·NET만 대상으로 하고, 남는 자리는 매크로·전략 등으로 채운다(관심종목이 비면 고정 종목만). `reports.json`의 `days` 맨 앞에 오늘을 넣고
   최근 30일만 유지(`weeks`는 건드리지 않음). 최근 14일 `days`·`weeks`에 실린 리포트와 중복 금지. 무료 원문이 있는 항목은 `reports/YYYY-MM-DD/<slug>-ko.html` 한글 해설 페이지를 만든다
   (전문 번역이 아니라 해설, 원문은 발행사 공식 주소로 링크만, 저장소에 복사 금지).
   항목 필드: rank, region(해외/국내), broker, title, date, category, tickers, must, summary, points, why, views, url, url_label, files, access.
3. **MRVL·AGLT 새 소식 알림** — 매일 07:17·19:17 KST. 사이트와 무관한 알림 작업.

## 작업 규칙

- `index.html`은 한 파일로 유지한다(외부 빌드 없음). 큰 덩어리를 통째로 다시 쓰지 말고, 바꿀 부분만 정확히 치환한다.
  고친 뒤 스크립트 문법 검사(예: `<script>` 내용을 뽑아 `node --check`)와 브라우저 확인을 한다.
- 커밋 작성자: `git -c user.name="JPark-claude" -c user.email="JPark-claude@users.noreply.github.com" commit ...`
- 작업 목적과 무관한 데이터 파일(news.json 등)은 건드리지 않는다.
- 화면 글은 한국어, 모바일 우선, 라이트/다크 모드 모두 지원.
- 투자 권유 표현(매수·매도·목표가 추천) 금지. 증권사 의견은 그 회사 의견임이 드러나게 쓴다.
- 확인하지 못한 수치·링크를 지어내지 않는다.
- **이 저장소는 공개 저장소다.** GitHub 토큰·API 키를 코드에 넣지 않는다.
  (도구 탭의 GitHub 토큰은 사용자가 브라우저에 직접 입력해 localStorage에만 저장된다.)

## 알려진 제약

- SEC EDGAR 피드는 GitHub Actions 서버에서 403이 난다.
- AAII는 자동 수집이 막혀 있고, NAAIM 공식 페이지는 3개월 늦다 → `sentiment_manual.json`에 주간값을 수동 기록.
- 심리지수에서 하이일드 스프레드는 2026-11-22부터 제외했다.
- 시세·차트·재무 위젯은 TradingView 제공(지연 시세일 수 있음).

## 관련 저장소

- 스크리너: `JPark-claude/screener` (https://jpark-claude.github.io/screener/). 거기에도 `AGENTS.md`가 있다.
