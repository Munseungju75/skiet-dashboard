#!/usr/bin/env python3
"""SK아이이테크놀로지(361610) 예측 엔진.
사용: python3 engine.py --out OUTDIR [--ledger ledger.json]
시세 수집 -> 과거 순차 검증(미래 정보 차단) -> 오늘 예측 -> 만기 예측 채점.
ledger.json 은 발행 예측 원장(발행 후 예측값은 절대 수정하지 않고 actual 만 추가).
"""
import argparse, datetime as dt, json, math, re, urllib.request
from pathlib import Path
import numpy as np

HS = range(1,61)
MODELS = ["변동없음", "추세추종", "평균회귀", "다요인회귀"]
KST = dt.timezone(dt.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0"}
# KRX 휴장(예상 포함). 만기 채점은 실제 거래일 수로 하므로 표시용 날짜에만 쓰인다.
HOL = set("20261225 20261231 20270101 20270208 20270209 20270301 20270505 20270513 20270816 20270914 20270915 20270916 20271004 20271011 20271227 20271231".split())
AFTER_FROM = "20260901"  # 이 날짜부터 네이버 일별 종가는 시간외 가격이 섞여 야후(정규장)를 쓴다


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
        return r.read().decode("utf-8")


def yahoo(sym):
    end = int(dt.datetime.now().timestamp()) + 86400
    j = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1=1615000000&period2={end}&interval=1d"))
    r = j["chart"]["result"][0]; q = r["indicators"]["quote"][0]; out = {}
    for i, t in enumerate(r["timestamp"]):
        if q["close"][i]:
            out[dt.datetime.fromtimestamp(t, KST).strftime("%Y%m%d")] = [q[k][i] for k in ("open", "high", "low", "close", "volume")]
    return out


def naver(sym):
    end = dt.datetime.now(KST).strftime("%Y%m%d")
    t = get(f"https://api.finance.naver.com/siseJson.naver?symbol={sym}&requestType=1&startTime=20210318&endTime={end}&timeframe=day")
    return {m[0]: [float(x) for x in m[1:]] for m in re.findall(r'\["(\d{8})",\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*(\d+),\s*([\d.]+)\]', t)}


def fetch():
    """외부 시세를 한 번에 받는다. 이 결과를 저장해 두면 인터넷 없이도 재현할 수 있다."""
    return dict(nv=naver("361610"), yh=yahoo("361610.KS"), kospi=naver("KOSPI"), p1=yahoo("006400.KS"), p2=yahoo("003670.KS"))


def load(src=None):
    src = src or fetch(); nv, yh = src["nv"], src["yh"]
    now = dt.datetime.now(KST); rows = []
    for d in sorted(set(nv) | set(yh)):
        if d not in nv: continue                       # 야후 휴장일 잔여행 제거
        if d == now.strftime("%Y%m%d") and now.hour * 60 + now.minute < 940: continue  # 마감 전 제외
        if d >= AFTER_FROM:
            if d not in yh: raise SystemExit(f"{d} 정규장 종가 없음: 예측 발행 중단")
            b = yh[d]
        else: b = nv[d]
        rows.append([d, b[0], b[1], b[2], b[3], b[4], nv[d][5]])
    days = [r[0] for r in rows]
    if abs(math.log(rows[-1][4] / rows[-2][4])) > .36: raise SystemExit("가격 불연속: 확인 필요")
    def align(m):
        out, last = [], None
        for d in days:
            last = m[d][3] if d in m else last
            out.append(last if last else np.nan)
        return np.array(out, float)
    kospi = align(src["kospi"])
    peers = [align(src["p1"]), align(src["p2"])]  # 삼성SDI, 포스코퓨처엠
    return rows, kospi, peers, nv


def lag(x, k):
    o = np.full(len(x), np.nan); o[k:] = x[:-k]; return o


def roll(x, k, f):
    o = np.full(len(x), np.nan)
    for i in range(k - 1, len(x)): o[i] = f(x[i - k + 1:i + 1])
    return o


def features(rows, kospi, peers):
    c = np.log(np.array([r[4] for r in rows], float)); v = np.log1p(np.array([r[5] for r in rows], float))
    fo = np.array([r[6] for r in rows], float); k = np.log(kospi)
    pe = np.mean([np.nancumsum(np.clip(np.nan_to_num(np.diff(np.log(p), prepend=np.nan)), -.3, .3)) for p in peers], 0)
    r1 = np.diff(c, prepend=np.nan)
    s20 = roll(r1, 20, np.std); s60 = roll(r1, 60, np.std)
    # RiskMetrics 변동성과 60일 변동성의 평균
    ew = np.full(len(c), np.nan); var = np.nanvar(r1[1:21])
    for i in range(1, len(c)):
        var = .94 * var + .06 * r1[i] ** 2; ew[i] = math.sqrt(var)
    sig = np.where(np.isnan(s60), ew, (ew + s60) / 2)
    X = np.column_stack([
        r1, c - lag(c, 5), c - lag(c, 20), c - lag(c, 60), c - roll(c, 20, np.mean), c - roll(c, 120, np.mean),
        c - roll(c, 250, np.max), s20 / s60 - 1, roll(v, 5, np.mean) - roll(v, 60, np.mean),
        k - lag(k, 5), k - lag(k, 20), pe - lag(pe, 5), pe - lag(pe, 20), fo - lag(fo, 5), fo - lag(fo, 20)])
    return c, k, pe, r1, sig, X


def ridge(X, y, x, lam):
    m, s = X.mean(0), X.std(0) + 1e-9
    Z = np.clip((X - m) / s, -4, 4); z = np.clip((x - m) / s, -4, 4); ym = 0.0
    b = np.linalg.solve(Z.T @ Z + lam * np.eye(Z.shape[1]), Z.T @ (y - ym))
    return float(z @ b), b


def Phi(z): return .5 * (1 + math.erf(z / math.sqrt(2)))


def run(c, X, sig):
    """각 시점 i 에서 i 이하 정보만으로 예측. 학습 표본도 i 시점에 이미 만기된 것만 사용."""
    n = len(c); out = {}
    for h in HS:
        P = np.full((n, 4), np.nan); E = np.full(n, np.nan); W = np.full((n, 4), np.nan)
        lo = np.full(n, np.nan); hi = np.full(n, np.nan); pu = np.full(n, np.nan); beta = None
        for i in range(260, n):
            sc = sig[i] * math.sqrt(h)
            cap = lambda x: float(np.clip(x, -.6 * sc, .6 * sc))
            P[i, 0] = 0
            P[i, 1] = cap(.25 * (c[i] - c[i - 60]) / 60 * h)
            P[i, 2] = cap(-.25 * (c[i] - np.mean(c[i - 19:i + 1])) * min(1, h / 10))
            tr = np.arange(250, i - h + 1)
            if len(tr) >= 120 + h:
                f, beta = ridge(X[tr], c[tr + h] - c[tr], X[i], 60 * h + .15 * len(tr))
                P[i, 3] = cap(f)
            else: P[i, 3] = 0
            # 만기된 최근 예측 250건의 절대오차로 가중. 변동없음보다 못한 모델은 자동으로 0
            past = np.arange(max(260, i - h - 249), i - h + 1)
            w = np.array([1., 0, 0, 0])
            if len(past) >= 60:
                e = np.abs(P[past] - (c[past + h] - c[past])[:, None]).mean(0)
                gain = np.maximum(0, 1 - e / e[0]); gain[0] = 0
                w = np.append(0, np.minimum(gain[1:] * 12, .5)); s = w.sum()
                if s > .8: w *= .8 / s
                w[0] = 1 - w.sum()
            W[i] = w; E[i] = float(w @ P[i])
            q = np.arange(max(260, i - h - 499), i - h + 1)
            if len(q) >= 80:
                z = (c[q + h] - c[q] - E[q]) / (sig[q] * math.sqrt(h)); a, b = np.quantile(z, [.1, .9])
            else: a, b = -1.28, 1.28
            lo[i], hi[i] = E[i] + a * sc, E[i] + b * sc
            pu[i] = Phi(E[i] / sc)
        out[h] = dict(P=P, E=E, W=W, lo=lo, hi=hi, pu=pu, beta=beta)
    return out


def stats(p, y, lo, hi, pu):
    ep = np.abs(np.exp(p - y) - 1); e0 = np.abs(np.exp(-y) - 1)
    act = (np.abs(p) > 1e-6) & (y != 0)
    return dict(n=int(len(y)), mape=round(float(ep.mean() * 100), 2), base=round(float(e0.mean() * 100), 2),
                hit=round(float((np.sign(p[act]) == np.sign(y[act])).mean() * 100), 1) if act.sum() else None, hit_n=int(act.sum()),
                down=round(float((y < 0).mean() * 100), 1),
                cover=round(float(((y >= lo) & (y <= hi)).mean() * 100), 1),
                brier=round(float(((pu - (y > 0)) ** 2).mean()), 4))


def tick(p):
    u = 1 if p < 2000 else 5 if p < 5000 else 10 if p < 20000 else 50 if p < 50000 else 100 if p < 200000 else 500
    return int(round(p / u) * u)


def ahead(day, h):
    d = dt.datetime.strptime(day, "%Y%m%d")
    while h:
        d += dt.timedelta(1)
        if d.weekday() < 5 and d.strftime("%Y%m%d") not in HOL: h -= 1
    return d.strftime("%Y-%m-%d")


def iso(d): return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--ledger")
    ap.add_argument("--save-raw", help="받은 시세 원자료를 이 파일에 저장"); ap.add_argument("--raw", help="인터넷 대신 저장한 원자료 사용"); a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    src = json.loads(Path(a.raw).read_text(encoding="utf-8")) if a.raw else fetch()
    if a.save_raw: Path(a.save_raw).write_text(json.dumps(src), encoding="utf-8")
    rows, kospi, peers, nv = load(src); c, k, pe, r1, sig, X = features(rows, kospi, peers)
    res = run(c, X, sig); n = len(c); i = n - 1; start = 380
    days = [r[0] for r in rows]; back = {}; fc = {}
    for h in HS:
        R = res[h]; t = np.arange(start, n - h); y = c[t + h] - c[t]
        S = stats(R["E"][t], y, R["lo"][t], R["hi"][t], R["pu"][t])
        S["models"] = {m: stats(R["P"][t, j], y, R["lo"][t], R["hi"][t], R["pu"][t]) for j, m in enumerate(MODELS)}
        S["recent"] = stats(*(z[t][-250:] for z in (R["E"],)), y[-250:], R["lo"][t][-250:], R["hi"][t][-250:], R["pu"][t][-250:])
        S["years"] = {yy: stats(R["E"][t][m], y[m], R["lo"][t][m], R["hi"][t][m], R["pu"][t][m]) for yy in sorted({days[j][:4] for j in t}) for m in [np.array([days[j][:4] == yy for j in t])] if m.sum() >= 20}
        # 겹치지 않는 표본으로 본 오차 개선의 t값
        g = (np.abs(np.exp(-y) - 1) - np.abs(np.exp(R["E"][t] - y) - 1))[::h]
        S["t"] = round(float(g.mean() / (g.std(ddof=1) / math.sqrt(len(g)))), 2) if g.std() > 0 else 0
        S["indep"] = len(g)
        S["series"] = [[iso(days[j + h]), tick(math.exp(c[j] + R["E"][j])), tick(math.exp(c[j] + R["lo"][j])), tick(math.exp(c[j] + R["hi"][j])), rows[j + h][4]] for j in t[-160:]]
        if h in (1,5,20,60): back[str(h)] = S
        p0 = math.exp(c[i])
        fc[str(h)] = dict(h=h, target=ahead(days[-1], h), price=tick(p0 * math.exp(R["E"][i])), low=tick(p0 * math.exp(R["lo"][i])), high=tick(p0 * math.exp(R["hi"][i])),
                          ret=round((math.exp(R["E"][i]) - 1) * 100, 2), up=round(R["pu"][i] * 100, 1),
                          weights={m: round(float(R["W"][i, j]), 3) for j, m in enumerate(MODELS)}, raw={m: round((math.exp(R["P"][i, j]) - 1) * 100, 2) for j, m in enumerate(MODELS)})
    # 원장: 발행은 하루 한 번, 기존 예측값은 그대로 둔다
    L = json.loads(Path(a.ledger).read_text(encoding="utf-8")) if a.ledger and Path(a.ledger).exists() else {}
    today = iso(days[-1]); new = today not in L
    # Publish the immutable daily entries only after disclosure checks.
    if new: L[today] = dict(date=today, issued=dt.datetime.now(KST).isoformat(timespec="seconds"), base=rows[-1][4], model="v2", f={}, actual={})
    pos = {iso(d): j for j, d in enumerate(days)}; w = slice(max(1, n - 250), n)
    dk, dp = np.diff(k, prepend=np.nan), np.diff(pe, prepend=np.nan)
    bm = float(np.cov(r1[w], dk[w])[0, 1] / np.var(dk[w], ddof=1)); rs = dp - np.cov(dp[w], dk[w])[0, 1] / np.var(dk[w], ddof=1) * dk
    bs = float(np.cov(r1[w], rs[w])[0, 1] / np.var(rs[w], ddof=1))
    for day, rec in L.items():
        if day not in pos: continue
        j = pos[day]
        for hs, f in rec["f"].items():
            h = int(hs)
            if hs in rec["actual"] or j + h >= n: continue
            y = c[j + h] - c[j]; mk = bm * (k[j + h] - k[j]); se = bs * float(rs[j + 1:j + h + 1].sum()); own = y - mk - se
            inside = f["low"] <= rows[j + h][4] <= f["high"]
            part = {"시장(코스피)": mk, "배터리 업종": se, "종목 고유(뉴스·수급)": own}
            rec["actual"][hs] = dict(date=iso(days[j + h]), price=rows[j + h][4], err=round((f["price"] / rows[j + h][4] - 1) * 100, 2), base_err=round((rec["base"] / rows[j + h][4] - 1) * 100, 2),
                                     inside=bool(inside), hit=None if f["price"] == rec["base"] or y == 0 else bool((f["price"] > rec["base"]) == (y > 0)),
                                     parts={q: round(x * 100, 2) for q, x in part.items()}, cause=max(part, key=lambda q: abs(part[q])))
    cl = np.exp(c); ma = {str(m): round(float(cl[-m:].mean())) for m in (5, 20, 60, 120, 200)}
    d14 = np.diff(cl[-15:]); up = d14[d14 > 0].sum(); dn = -d14[d14 < 0].sum(); yr = str(int(days[-1]) - 10000); y1 = [r for r in rows if r[0] > yr]
    dd = cl / np.maximum.accumulate(cl) - 1
    vol = float(sig[i] * math.sqrt(250))
    snap = dict(asof=today, generated=dt.datetime.now(KST).isoformat(timespec="seconds"), close=rows[-1][4], prev=rows[-2][4], after=10780 if today=="2026-12-24" else rows[-1][4], volume=rows[-1][5], foreign=rows[-1][6],
                foreign20=round(rows[-1][6] - rows[-21][6], 2), hi52=max(r[2] for r in y1), lo52=min(r[3] for r in y1), ma=ma, rsi=round(float(100 * up / (up + dn))), vol=round(vol * 100, 1), maxdd=round(float(dd[-1] * 100), 1), ath=float(cl.max()),
                ret={str(m): round(float(cl[-1] / cl[-1 - m] - 1) * 100, 1) for m in (5, 20, 60, 120, 250)}, kospi={str(m): round(float(math.exp(k[-1] - k[-1 - m]) - 1) * 100, 1) for m in (5, 20, 60, 120, 250)},
                beta=round(bm, 2), v20=round(float(np.mean([r[5] for r in rows[-20:]]))), forecast=fc, n=n, first=iso(days[0]))
    dump = lambda f, o: (out / f).write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    dump("snapshot.json", snap); dump("backtest.json", dict(asof=today, start=iso(days[start]), h=back))
    dump("prices.json", dict(asof=today, rows=[[iso(r[0]), int(r[4])] for r in rows[-130:]]))
    # 화면 저장소용 월별 원장. 바뀐 달만 changed.json 에 적는다
    old = json.loads(Path(a.ledger).read_text(encoding="utf-8")) if a.ledger and Path(a.ledger).exists() else {}
    chg = sorted({d[:7] for d in L if L[d] != old.get(d)})
    for m in chg: dump(f"ledger-{m}.json", dict(month=m, items=[L[d] for d in sorted(L) if d[:7] == m]))
    dump("changed.json", chg)
    dump("ledger.json", dict(items=[L[d] for d in sorted(L)[-150:]]))  # 로그인 없이 보는 화면용
    if a.ledger: Path(a.ledger).write_text(json.dumps(L, ensure_ascii=False, indent=1), encoding="utf-8")
    print("새 예측 발행" if new else "이미 발행됨", today)


if __name__ == "__main__": main()

