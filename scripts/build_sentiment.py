"""미국 증시 심리 종합지수(0~100)를 매일 계산해 sentiment.json 으로 저장한다.

GitHub Actions가 미국장 마감 뒤(화~토 오전 KST) 실행한다 (.github/workflows/sentiment.yml).
계산식은 '미국 증시 심리 종합지수' 대시보드와 같다:
  지표 점수 = (값 − 공포 기준) ÷ (탐욕 기준 − 공포 기준) × 100 을 0~100으로 자름
  종합지수 = 종합 포함 지표 점수의 가중 평균 (하이일드 스프레드는 2026-11-22부터 제외)
데이터:
  VIX·VIX3M·SKEW·SOX ............ Yahoo Finance 일봉
  200일선 위 종목 비율·신고가−신저가·IT 200일선 비율 ... S&P 500 구성종목 일봉으로 직접 계산
  CNN Fear & Greed·풋/콜(5일 평균) .. CNN 데이터
  AAII·NAAIM(주간) ............... sentiment_manual.json (Claude 예약 작업이 매주 보도로 확인해 추가)
"""
import json
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_news import get  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BACKFILL_DAYS = 90      # 처음 계산할 때 채울 과거 거래일 수
HISTORY_KEEP = 400      # sentiment.json 에 남길 최대 일수
WEEKLY_MAX_AGE = 21     # 주간 지표가 이보다 오래되면 종합에서 뺀다(일)

# id, 이름, 단위, 그룹, 그룹명, 종합 포함, 공포 기준, 탐욕 기준, 가중치
SPEC = [
    ("aaii_spread", "AAII 강세-약세 스프레드", "%p", "say", "말 (설문)", 1, -35, 45, 1),
    ("naaim", "NAAIM 노출지수", "%", "act", "행동 (포지션)", 1, 20, 100, 1),
    ("putcall", "풋/콜 비율 (5일 평균)", "배", "act", "행동 (포지션)", 1, 1.15, 0.70, 1),
    ("vix", "VIX 변동성지수", "pt", "market", "시장 가격", 1, 40, 12, 1),
    ("vix_term", "VIX ÷ VIX3M", "배", "market", "시장 가격", 1, 1.15, 0.85, 1),
    ("skew", "CBOE SKEW", "pt", "market", "시장 가격", 1, 155, 120, 0.5),
    ("breadth", "S&P 500 200일선 위 종목 비율", "%", "market", "시장 가격", 1, 20, 80, 1),
    ("nh_nl", "S&P 500 52주 신고가 − 신저가", "종목", "market", "시장 가격", 1, -170, 50, 1),
    ("fear_greed", "CNN Fear & Greed", "점", "market", "시장 가격", 1, 0, 100, 0.5),
    ("sox_dd", "SOX 52주 고점 대비 낙폭", "%", "semis", "반도체 (가격 기반)", 0, -50, 0, 1),
    ("sox_week", "SOX 5거래일 수익률", "%", "semis", "반도체 (가격 기반)", 0, -15, 10, 1),
    ("it_breadth", "정보기술 200일선 위 종목 비율", "%", "semis", "반도체 (가격 기반)", 0, 10, 80, 1),
]
GROUPS = [("say", "말 (설문)"), ("act", "행동 (포지션)"), ("market", "시장 가격"), ("semis", "반도체 (가격 기반)")]
ZONES = [(25, "극단적 공포"), (45, "공포"), (55, "중립"), (75, "탐욕"), (101, "극단적 탐욕")]


def zone(v):
    return next(z for t, z in ZONES if v < t)


def score(ind, v):
    s = next(x for x in SPEC if x[0] == ind)
    raw = (v - s[6]) / (s[7] - s[6]) * 100
    return round(max(0.0, min(100.0, raw)), 1)


# ---------------- 가격 데이터 ----------------
def daily(symbol, rng="2y"):
    """{날짜(뉴욕): 종가}"""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=1d" % (urllib.parse.quote(symbol), rng)
    r = json.loads(get(url))["chart"]["result"][0]
    out = {}
    ny = timezone(timedelta(hours=-5))
    for t, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []):
        if c is not None:
            out[datetime.fromtimestamp(t, tz=timezone.utc).astimezone(ny).strftime("%Y-%m-%d")] = c
    return out


class ConstituentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_table = False
        self.depth = 0
        self.row, self.cell, self.rows = None, None, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table" and a.get("id") == "constituents":
            self.in_table, self.depth = True, 1
        elif self.in_table and tag == "table":
            self.depth += 1
        elif self.in_table and tag == "tr":
            self.row = []
        elif self.in_table and tag in ("td", "th") and self.row is not None:
            self.cell = ""

    def handle_endtag(self, tag):
        if self.in_table and tag == "table":
            self.depth -= 1
            if self.depth == 0:
                self.in_table = False
        elif self.in_table and tag in ("td", "th") and self.cell is not None:
            self.row.append(self.cell.strip())
            self.cell = None
        elif self.in_table and tag == "tr" and self.row:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data


def constituents():
    html = get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies").decode("utf-8", "replace")
    p = ConstituentParser()
    p.feed(html)
    out = []
    for r in p.rows[1:]:
        if len(r) >= 3 and re.match(r"^[A-Z.\-]{1,6}$", r[0]):
            out.append((r[0].replace(".", "-"), r[2]))
    if len(out) < 450:
        raise ValueError("constituents parse failed: %d" % len(out))
    return out


def breadth_series(members, dates):
    """dates 각각에 대해 200일선 위 비율, 52주 신고가−신저가, IT 200일선 위 비율"""
    def load(sym):
        try:
            return sym, daily(sym, "2y")
        except Exception:
            return sym, None
    with ThreadPoolExecutor(max_workers=8) as ex:
        data = dict(ex.map(load, [m[0] for m in members]))
    sector = dict(members)
    ok = {s: d for s, d in data.items() if d and len(d) > 260}
    print("constituent series", len(ok), "/", len(members), file=sys.stderr)
    out = {}
    for s, d in ok.items():
        keys = sorted(d)
        vals = [d[k] for k in keys]
        idx = {k: i for i, k in enumerate(keys)}
        for day in dates:
            i = idx.get(day)
            if i is None or i < 252:
                continue
            c = vals[i]
            sma = sum(vals[i - 199:i + 1]) / 200
            win = vals[i - 251:i + 1]
            o = out.setdefault(day, {"n": 0, "above": 0, "hi": 0, "lo": 0, "it_n": 0, "it_above": 0})
            o["n"] += 1
            o["above"] += c > sma
            o["hi"] += c >= max(win)
            o["lo"] += c <= min(win)
            if sector.get(s) == "Information Technology":
                o["it_n"] += 1
                o["it_above"] += c > sma
    res = {}
    for day, o in out.items():
        if o["n"] < 400:
            continue
        res[day] = {
            "breadth": round(o["above"] / o["n"] * 100, 2),
            "nh_nl": o["hi"] - o["lo"],
            "it_breadth": round(o["it_above"] / o["it_n"] * 100, 2) if o["it_n"] else None,
            "_hi": o["hi"], "_lo": o["lo"], "_n": o["n"],
        }
    return res


# ---------------- CNN ----------------
def cnn(start):
    raw = get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata/" + start)
    d = json.loads(raw)
    ny = timezone(timedelta(hours=-5))

    def series(key):
        out = {}
        for p in (d.get(key) or {}).get("data", []):
            day = datetime.fromtimestamp(p["x"] / 1000, tz=timezone.utc).astimezone(ny).strftime("%Y-%m-%d")
            out[day] = p["y"]
        return out
    return series("fear_and_greed_historical"), series("put_call_options")


# ---------------- 주간 지표 ----------------
# AAII는 자동 수집을 막고, NAAIM은 2026년 8월부터 공개 페이지가 3개월 늦은 값만 보여준다.
# 그래서 두 지표는 sentiment_manual.json 에 기록된 값(매주 Claude 모닝 브리핑 작업이 보도로 확인해 추가)을 쓴다.


def main():
    manual_path = ROOT / "sentiment_manual.json"
    manual = json.loads(manual_path.read_text(encoding="utf-8")) if manual_path.exists() else {}
    out_path = ROOT / "sentiment.json"
    prev = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    prev_hist = {h["date"]: h for h in prev.get("history", [])}

    vix, vix3m, skew, sox = daily("^VIX"), daily("^VIX3M"), daily("^SKEW"), daily("^SOX")
    trading = sorted(sox)
    dates = trading[-BACKFILL_DAYS:] if not prev_hist else trading[-10:]
    try:
        br = breadth_series(constituents(), dates)
    except Exception as ex:
        print("breadth error", ex, file=sys.stderr)
        br = {}
    try:
        fg, pc = cnn((datetime.strptime(dates[0], "%Y-%m-%d") - timedelta(days=10)).strftime("%Y-%m-%d"))
    except Exception as ex:
        print("cnn error", ex, file=sys.stderr)
        fg, pc = {}, {}

    weekly = {k: v for k, v in manual.items() if k in ("aaii_spread", "naaim")}  # {"aaii_spread": [{"date","value","source"}], ...}
    def weekly_val(key, day):
        pts = sorted((x for x in weekly.get(key, []) if x["date"] <= day), key=lambda x: x["date"])
        if not pts:
            return None
        p = pts[-1]
        age = (datetime.strptime(day, "%Y-%m-%d") - datetime.strptime(p["date"], "%Y-%m-%d")).days
        return p if age <= WEEKLY_MAX_AGE else None

    def sox_dd(day):
        keys = [k for k in trading if k <= day][-252:]
        hi = max(sox[k] for k in keys)
        return round((sox[day] / hi - 1) * 100, 2)

    def sox_week(day):
        i = trading.index(day)
        return round((sox[day] / sox[trading[i - 5]] - 1) * 100, 2) if i >= 5 else None

    def fg_on(series, day):
        if day in series:
            return series[day]
        keys = [k for k in series if k <= day]
        return series[max(keys)] if keys else None

    hist = dict(prev_hist)
    latest_components = None
    for day in dates:
        comp = []

        def add(ind, value, vdate=None, src=None):
            if value is None:
                return
            comp.append({"id": ind, "value": round(float(value), 3), "value_date": vdate or day, "source": src, "score": score(ind, float(value))})

        add("vix", vix.get(day), src="Yahoo ^VIX")
        if day in vix and day in vix3m and vix3m[day]:
            add("vix_term", vix[day] / vix3m[day], src="^VIX ÷ ^VIX3M")
        add("skew", skew.get(day), src="Yahoo ^SKEW")
        b = br.get(day) or (prev_hist.get(day, {}).get("_breadth") if day in prev_hist else None)
        if b:
            add("breadth", b["breadth"], src="S&P 500 구성종목 %d개 직접 계산" % b["_n"])
            add("nh_nl", b["nh_nl"], src="신고가 %d · 신저가 %d" % (b["_hi"], b["_lo"]))
            if b.get("it_breadth") is not None:
                add("it_breadth", b["it_breadth"], src="S&P 500 정보기술 구성종목")
        v = fg_on(fg, day)
        if v is not None:
            add("fear_greed", v, src="CNN")
        v = fg_on(pc, day)
        if v is not None:
            add("putcall", v, src="CNN 제공 풋/콜 5일 평균")
        if day in sox:
            add("sox_dd", sox_dd(day), src="Yahoo ^SOX")
            add("sox_week", sox_week(day), src="Yahoo ^SOX")
        for key in ("aaii_spread", "naaim"):
            p = weekly_val(key, day)
            if p:
                add(key, p["value"], p["date"], p.get("source"))

        spec = {s[0]: s for s in SPEC}
        inc = [c for c in comp if spec[c["id"]][5] == 1]
        if len(inc) < 4:
            continue
        w = sum(spec[c["id"]][8] for c in inc)
        total = round(sum(c["score"] * spec[c["id"]][8] for c in inc) / w, 1)
        groups = {}
        for g, _ in GROUPS:
            gc = [c for c in comp if spec[c["id"]][3] == g]
            if gc:
                gw = sum(spec[c["id"]][8] for c in gc)
                groups[g] = round(sum(c["score"] * spec[c["id"]][8] for c in gc) / gw, 1)
        row = {"date": day, "score": total, "n": len(inc), **groups}
        if b:
            row["_breadth"] = b
        hist[day] = row
        latest_components = (day, comp)

    history = [hist[k] for k in sorted(hist)][-HISTORY_KEEP:]
    if not history or not latest_components:
        print("no history computed", file=sys.stderr)
        sys.exit(1)
    last = history[-1]
    day, comp = latest_components
    spec = {s[0]: s for s in SPEC}

    def back(n):
        return history[-1 - n]["score"] if len(history) > n else None
    payload = {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "date": last["date"],
        "score": last["score"],
        "zone": zone(last["score"]),
        "prev_day": back(1),
        "prev_week": back(5),
        "groups": [{"id": g, "name": n, "score": last.get(g)} for g, n in GROUPS if last.get(g) is not None],
        "components": [{**c, "name": spec[c["id"]][1], "unit": spec[c["id"]][2], "group": spec[c["id"]][3], "in_composite": spec[c["id"]][5], "weight": spec[c["id"]][8]} for c in comp],
        "spec": [{"id": s[0], "name": s[1], "fear_at": s[6], "greed_at": s[7], "weight": s[8], "in_composite": s[5]} for s in SPEC],
        "history": history,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("sentiment", last["date"], last["score"], zone(last["score"]), "components", len(comp), "history", len(history), file=sys.stderr)


if __name__ == "__main__":
    main()
