# 2026-10-19: 실시간 차트 화면 — 선박 PC 브라우저에서 http://localhost:8765 (읽기 전용, 주문 없음)
import json, os, sys, time, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import xrp_alert as X
import liq
import smc
import rsi
import hl_whale  # 2026-11-27 Hypurrscan(하이퍼리퀴드) 고래 실시간

TFS = {"5m": "5m", "15m": "15m", "1H": "1H", "4H": "4H", "1D": "1Dutc", "1W": "1Wutc", "1M": "1Mutc"}

# 2026-12-08 사용자 "해결해줘"(/data 무응답): 선박 회선이 느려 OKX 요청 하나가 16초+ 걸리거나 끝없이 걸려 /data 전체가 멈춤.
#   ① 모든 X.get 에 전체 시간 상한(35초, 1회 재시도) + 실패 시 1시간 안의 마지막 정상 응답 사용
#   ② 계산은 백그라운드 스레드가 계속 돌리고 /data 는 마지막 결과를 바로 돌려줌(age = 몇 초 전 계산인지)
#   ③ (같은 날 측정: 요청 하나 8~16초 × 20여 개를 순서대로 → 한 회차 5분+) 한 번 받은 주소는 저장본을 바로 쓰고
#      뒤에서 동시에 새로 받아 둠(stale-while-revalidate). 처음 한 번만 기다림
import threading
_UC = {}; _UCL = threading.Lock(); _REF = set()
FRESH = 20   # 이 초보다 오래된 저장본이면 뒤에서 새로 받음
def _hard(fn, key, deadline):
    box = []
    def _f():
        try: box.append((True, fn()))
        except Exception as e: box.append((False, e))
    th = threading.Thread(target=_f, daemon=True); th.start(); th.join(deadline)
    if box and box[0][0]:
        with _UCL: _UC[key] = (time.time(), box[0][1])
        return box[0][1]
    raise box[0][1] if box else TimeoutError("응답 %d초 초과: %s" % (deadline, key[:60]))
def _refresh(fn, key):
    try: _hard(fn, key, 60)
    except Exception: pass
    finally:
        with _UCL: _REF.discard(key)
def _swr(fn, key, deadline=40, fresh=FRESH):
    with _UCL: c = _UC.get(key)
    if c and time.time() - c[0] < 3600:
        if time.time() - c[0] > fresh:
            with _UCL:
                go = key not in _REF
                if go: _REF.add(key)
            if go: threading.Thread(target=_refresh, args=(fn, key), daemon=True).start()
        return c[1]
    try:
        return _hard(fn, key, deadline)
    except Exception:
        try: return _hard(fn, key, deadline)   # 1회 재시도
        except Exception:
            with _UCL: c = _UC.get(key)
            if c: return c[1]
            raise
_ORIG_GET = X.get
X.get = lambda url: _swr(lambda: _ORIG_GET(url), url)
_ORIG_LIQ = liq._get
liq._get = lambda url, *a, **k: _swr(lambda: _ORIG_LIQ(url, *a, **k), "liq:" + url)
try:
    import sm_feed
    _ORIG_SM = sm_feed._fetch
    sm_feed._fetch = lambda: _swr(_ORIG_SM, "sm_feed", deadline=25, fresh=240)
except Exception:
    pass

_OUT = {}; _WANT = {}; _WL = threading.Lock(); _EV = threading.Event()
def _prefetch(tf):
    """느린 회선: 필요한 봉들을 동시에 받아 두기 (순서대로 받으면 몇 분 걸림)"""
    jobs = [lambda: _long(TFS.get(tf, "15m"))] + [(lambda b=b: X.candles(b)) for b in ("5m", "15m", "1H", "4H", "1Dutc", "1Wutc", "1Mutc")]
    L = "https://www.okx.com/api/v5/"
    jobs += [(lambda u=u: X.get(L + u)) for u in ("market/ticker?instId=" + X.INST, "market/candles?instId=%s&bar=1H&limit=300" % X.INST,
                                               "market/candles?instId=%s&bar=4H&limit=300" % X.INST)]
    jobs += [(lambda u=u: liq._get(L + u)) for u in ("rubik/stat/contracts/open-interest-volume?ccy=XRP&period=1H",
                                                  "market/candles?instId=%s&bar=1H&limit=300" % X.INST, "market/candles?instId=%s&bar=1m&limit=300" % X.INST,
                                                  "public/liquidation-orders?instType=SWAP&uly=XRP-USDT&state=filled", "market/ticker?instId=" + X.INST)]
    def _safe(j):
        try: j()
        except Exception: pass
    ts = [threading.Thread(target=_safe, args=(j,), daemon=True) for j in jobs]
    for t in ts: t.start()
    for t in ts: t.join(60)
def _worker():
    while True:
        now = time.time()
        with _WL:
            tfs = [t for t, last in _WANT.items() if now - last < 600]   # 10분 안에 본 봉 크기만 (아무도 안 보면 회선 안 씀)
        tfs.sort(key=lambda t: _OUT.get(t, (0,))[0])
        for tf in tfs:
            try:
                try: _prefetch(tf)
                except Exception: pass
                _OUT[tf] = (time.time(), data(tf), None)
            except Exception as e:
                o = _OUT.get(tf)
                _OUT[tf] = (o[0], o[1], str(e)[:200]) if o else (0, None, str(e)[:200])
        _EV.wait(3); _EV.clear()

# 2026-11-21: 차트 봉 수 늘림(120→250). 대시보드 전용으로 300개 받음(알림 봇 X.candles 는 그대로 150)
# 2026-12-09 사용자 "봉 더 볼수 있게 만들어 줄 수 있어?": 250 → 1000개. 최근 300개는 20초마다, 그 앞 700개는 처음 한 번만
#   history-candles(100개씩 7번)로 받아 붙여 둠. 화면은 처음엔 250개만 보이고, 휠/두 손가락으로 줄이면 1000개까지.
NB = 1000
_LC = {}
_OLD = {}   # bar → {ts: 봉} 마감된 옛 봉
def _row(x):
    return dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]), v=float(x[5]), done=x[8] == "1")
def _long(bar):
    t, d = _LC.get(bar, (0, None))
    if d is not None and time.time() - t < 20:
        return d
    r = X.get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=%s&limit=300" % (X.INST, bar))["data"]
    d = [_row(x) for x in reversed(r)]
    od = _OLD.setdefault(bar, {})
    try:
        tries = 0
        while d and len(od) + len(d) < NB + 20 and tries < 8:
            first = min([d[0]["ts"]] + list(od))
            h = X.get("https://www.okx.com/api/v5/market/history-candles?instId=%s&bar=%s&after=%d&limit=100" % (X.INST, bar, first))["data"]
            tries += 1
            if not h:
                break
            for x in h:
                od[int(x[0])] = dict(_row(x), done=True)
    except Exception:
        pass
    if od and d:
        d = [od[k] for k in sorted(od) if k < d[0]["ts"]][-(NB + 20 - len(d)):] + d
    _LC[bar] = (time.time(), d)
    return d

def data(tf):
    cfg = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8-sig"))
    _tk = X.get("https://www.okx.com/api/v5/market/ticker?instId=" + X.INST)["data"][0]
    price = float(_tk["last"])
    # 2026-12-09 사용자 "가격 옆에 상승 하락 퍼센트도 넣어줘": 24시간 변동률(OKX 앱과 같은 기준) + UTC 0시 대비
    try:
        chg = dict(h24=round((price / float(_tk["open24h"]) - 1) * 100, 2), utc0=round((price / float(_tk["sodUtc0"]) - 1) * 100, 2))
    except Exception:
        chg = None
    cs = _long(TFS.get(tf, "15m"))
    done = [c for c in cs if c["done"]]
    st = X.supertrend(done)
    n = min(len(st), NB)
    out = dict(price=price, chg=chg, tf=tf, t=time.time(),
               candles=[[c["ts"], c["o"], c["h"], c["l"], c["c"], c["v"]] for c in cs[-NB:]],
               st=[[s[0], round(s[1], 4)] for s in st[-n:]], hold=cfg.get("hold", {}), reentry=cfg.get("reentry"), orders=cfg.get("orders", []))
    cl = [c["c"] for c in cs]
    out["ema10"] = [round(v, 5) for v in X.ema(cl, 10)[-NB:]]
    out["ema20"] = [round(v, 5) for v in X.ema(cl, 20)[-NB:]]
    out["ema50"] = [round(v, 5) for v in X.ema(cl, 50)[-NB:]]
    # 2026-12-20 사용자 "한 시간 봉에서 ema 10 이 ema 20 교차 알림 차트에 넣어줘": 1시간봉 EMA10·EMA20 교차를 어느 봉 크기를 보든 같이 보냄.
    #   xs = 최근 교차(ts=그 1시간봉 시작, up=위로, px=그 봉 종가, done=마감돼 확정). 화면(dash.html xalert)은 1시간 차트에 동그라미 + 새 확정 교차 때 띠·소리.
    #   백테스트(클라우드, OKX 1H 2020-04~2026-12-20, 수수료 0.1%): 위로 1,359번·아래로 1,360번(한 달 약 33번, 37%는 10봉 안에 되돌아감).
    #   교차 봉 종가 진입 · 손절 2.3%/직전 16봉 끝 · 익절 1.5%/3%/없음 · 24/48봉 = 12조합: 롱 건당 -0.20~+0.10%(2025-26 모두 손실), 숏 -0.19~+0.16% → 참고용, 매매 신호 아님
    try:
        h1 = cs if tf == "1H" else X.candles("1H")
        c1 = [c["c"] for c in h1]; a1 = X.ema(c1, 10); b1 = X.ema(c1, 20)
        i0 = max(80, len(h1) - (NB if tf == "1H" else 70))        # 앞쪽 80봉은 EMA 가 자리 잡기 전이라 뺌
        xs = [dict(ts=h1[i]["ts"], up=a1[i] > b1[i], px=h1[i]["c"], done=bool(h1[i]["done"]))
              for i in range(i0, len(h1)) if (a1[i] > b1[i]) != (a1[i - 1] > b1[i - 1])]
        out["x1020"] = dict(xs=xs[-60:], e10=round(a1[-1], 4), e20=round(b1[-1], 4), up=a1[-1] > b1[-1],
                            tip="1시간봉 EMA10·EMA20 교차 백테스트(2020-04~2026-12, 수수료 0.1%): 위로 1,359번·아래로 1,360번 — 한 달 약 33번이고 37%는 10봉 안에 되돌아감. "
                                "교차 봉 종가에 들어간 손절·익절 12가지 조합: 롱 1건당 -0.20~+0.10%(2025~26년은 모두 손실), 숏 -0.19~+0.16%. 참고용이고 매매 신호가 아님")
    except Exception as e:
        out["x1020"] = dict(err=str(e)[:120])
    off = len(cs) - NB if len(cs) > NB else 0
    out["fvg"] = [dict(g, i=max(0, g["i"] - off)) for g in smc.fvgs(cs)]
    out["pdh"], out["pdl"] = smc.pdhl(X.candles("1Dutc"))
    out["rsi"] = [None if v is None else round(v, 2) for v in rsi.rsi(cl)[-NB:]]
    try:
        tr1 = "up" if X.supertrend([c for c in X.candles("1H") if c["done"]])[-1][0] == 1 else "down"
    except Exception:
        tr1 = None
    dv = rsi.divergence(cs, look=110, recent=12, trend=tr1)   # 2026-10-19: 봇과 같게 12봉 지나면 소멸(차트에서도 사라짐)
    out["div"] = dict(dv, i1=dv["i1"] - off, i2=dv["i2"] - off) if dv and dv["i1"] - off >= 0 else None
    # 2026-11-26 다이버전스 후보(저점/고점 뒤 1~2봉, 3봉 확정 전) — 흐린 점선으로 미리 표시
    try:
        dc = rsi.divergence_candidate(cs, look=110, trend=tr1)
        out["divc"] = dict(dc, i1=dc["i1"] - off, i2=dc["i2"] - off) if dc and dc["i1"] - off >= 0 else None
    except Exception:
        out["divc"] = None
    try:
        up, dn = liq.clusters(price)
        lg, sh = liq.recent_liq(60)
        out.update(liq_up=up, liq_dn=dn, liq_long=lg, liq_short=sh)
        out["liq_up_ts"] = [liq.START["up"].get(z[0]) for z in up]   # 2026-11-28 띠 시작 시점
        out["liq_dn_ts"] = [liq.START["dn"].get(z[0]) for z in dn]
    except Exception as e:
        out.update(liq_up=[], liq_dn=[], liq_long=0, liq_short=0, liq_err=str(e))
    # 2026-10-19: 청산 스윕 쌍바닥/쌍봉 표시 (봇이 기억한 청산 물량 + 지금 물량)
    try:
        mem = json.load(open(os.path.join(BASE, "state.json"), encoding="utf-8")).get("liq_mem", {})
        # 2026-11-21 사용자 "청산 스윕 표시가 왜 늦게 나오지? 아까는 없었어": 봇(11-06 중지)이 청산 물량 자리를 더는 기억하지 않아
        #   지금 계산된 물량에만 의존 → 그 자리가 잠깐 빠지면 신호가 사라졌다 나타남. 대시보드가 직접 14일간 기억(dash_liq_mem.json)
        dm_path = os.path.join(BASE, "dash_liq_mem.json")
        try:
            dm = json.load(open(dm_path, encoding="utf-8"))
        except Exception:
            dm = {"up": {}, "dn": {}}
        now_ = time.time()
        for side_, key_ in (("up", "liq_up"), ("dn", "liq_dn")):
            for z in out.get(key_, []) or []:
                k_ = "%.4f" % float(z[0]); u_ = float(z[1])
                o_ = dm[side_].get(k_)
                dm[side_][k_] = [max(u_, o_[0] if o_ else 0), now_]
            dm[side_] = {k: v for k, v in dm[side_].items() if now_ - v[1] < 14 * 86400}
        try:
            json.dump(dm, open(dm_path, "w", encoding="utf-8"))
        except Exception:
            pass
        dn_all = [(float(k), v[0]) for k, v in mem.get("dn", {}).items()] + [(float(k), v[0]) for k, v in dm["dn"].items()] + [tuple(z) for z in out.get("liq_dn", [])]
        up_all = [(float(k), v[0]) for k, v in mem.get("up", {}).items()] + [(float(k), v[0]) for k, v in dm["up"].items()] + [tuple(z) for z in out.get("liq_up", [])]
        sw = smc.sweep_double(cs, dn_all, up_all, look=40)
        out["sweep"] = dict(sw, i1=sw["i1"] - off, i2=sw["i2"] - off, ic=sw["ic"] - off) if sw and sw["i1"] - off >= 0 else None
        # 2026-10-22 사용자 "스윕 발생 시 동그라미 + 되돌림 될 만한 가격선 표시, 되돌림에서 들어갈 거야":
        #   확정 봉 뒤 첫 움직임(0.4% 이상)의 끝점에서 0.382·0.5·0.618 되돌림 선 + 무효선(스윕 꼬리 끝)
        # 2026-10-22 사용자: 되돌림은 '스윕 동그라미(확정 봉 종가)'를 기준점으로, 스윕 꼬리 끝(무효선) 쪽으로 계산
        #   (쌍바닥: 동그라미=고점 → 아래로 0.382·0.5·0.618 = 저점 쪽 눌림 매수 자리 / 쌍봉: 동그라미=저점 → 위로 되돌림 = 고점 쪽 숏 자리)
        if out["sweep"] and not sw["broken"]:
            bear_ = sw["kind"] == "bear"; cf_ = sw["conf"]; iv_ = sw["inv"]; rg_ = abs(cf_ - iv_)
            if rg_ > 0:
                lv_ = {str(f): round(cf_ + f * rg_ if bear_ else cf_ - f * rg_, 4) for f in (0.382, 0.5, 0.618)}
                out["sweep"]["rt"] = dict(j=sw["ic"] - off, ext=cf_, inv=iv_, lv=lv_)
        # 2026-10-19 점수: 신호가 난 그 시점까지의 1시간·4시간·일봉만 써서 계산 (미래 봉 안 씀)
        H1 = [c for c in X.candles("1H") if c["done"]]; H4 = [c for c in X.candles("4H") if c["done"]]; D1 = [c for c in X.candles("1Dutc") if c["done"]]
        def score_at(bu_, usd_, px_, ts_end):
            h1_ = [c for c in H1 if c["ts"] + 3600000 <= ts_end]; h4_ = [c for c in H4 if c["ts"] + 14400000 <= ts_end]; d1_ = [c for c in D1 if c["ts"] + 86400000 <= ts_end]
            sc_, why_ = X.score_sweep(bu_, usd_, px_, h1_, h4_, d1_)
            return sc_, X.size_of(sc_), why_
        bar_ms = {"5m": 300000, "15m": 900000, "1H": 3600000, "4H": 14400000}.get(tf, 0)
        if out["sweep"]:
            out["sweep"]["sig"] = (sw["kind"] == "bull" and tr1 == "up") or (sw["kind"] == "bear" and tr1 == "down")
            if bar_ms:
                sc_, sz_, why_ = score_at(sw["kind"] == "bull", sw["usd"], sw["conf"], sw["ts"] + bar_ms)
                out["sweep"].update(score=sc_, size=sz_, why=why_)
                # 2026-10-22 사용자 "잘못된 알림 표시 하지마": 1시간 추세 반대 스윕은 매수/매도 비중 표시 대신 '참고만'
                if not out["sweep"]["sig"] or (out["sweep"].get("size") or 0) < 60:
                    out["sweep"]["size"] = 0
        # 2026-10-19 15분 매수/매도 신호 (차트 ▲▼): ① 15분 추세선 전환이 그때의 1시간 추세와 같은 방향 ② 청산 스윕 쌍바닥/쌍봉 확정
        if tf == "15m":
            sig = []
            h1 = [c for c in X.candles("1H") if c["done"]]
            h1t = [(c["ts"] + 3600000, s_[0]) for c, s_ in zip(h1, X.supertrend(h1))]
            def tr_at(t):
                v = None
                for ct, tr in h1t:
                    if ct <= t: v = tr
                    else: break
                return v
            h4 = [c for c in X.candles("4H") if c["done"]]
            h4t = [(c["ts"] + 14400000, s_[0]) for c, s_ in zip(h4, X.supertrend(h4))]
            def tr4_at(t):
                v = None
                for ct, tr in h4t:
                    if ct <= t: v = tr
                    else: break
                return v
            st15 = X.supertrend(done)
            for i in range(max(1, len(done) - 121), len(done)):
                a_, b_ = st15[i - 1][0], st15[i][0]
                if a_ != b_:
                    t_ = done[i]["ts"] + 900000
                    ok_, why_ = smc.trend_sig_ok(done, i, b_, tr_at(t_), tr4_at(t_))
                    if ok_:
                        sig.append(dict(i=i - off, k="buy" if b_ == 1 else "sell", w="추세", p=done[i]["c"]))
            seen = set()
            for e in range(max(20, len(done) - 121), len(done)):
                s_ = smc.sweep_double(done[:e + 1], dn_all, up_all)
                if s_ and s_["ic"] == e and s_["ts"] not in seen:
                    seen.add(s_["ts"])
                    tr = tr_at(done[e]["ts"] + 900000)
                    ok = (s_["kind"] == "bull" and tr == 1) or (s_["kind"] == "bear" and tr == -1)
                    sc_, sz_, why_ = score_at(s_["kind"] == "bull", s_["usd"], s_["conf"], done[e]["ts"] + 900000)
                    if ok and (sz_ or 0) >= 60:   # 2026-10-22: 역추세·약한 스윕은 차트에 ▲▼ 표시하지 않음 — 봇도 진입 알림 안 보냄
                        sig.append(dict(i=e - off, k="buy" if s_["kind"] == "bull" else "sell", w="스윕", p=done[e]["c"], score=sc_, size=sz_))
            out["signals"] = [z for z in sig if z["i"] >= 0]
    except Exception as e:
        out["sweep"] = None; out["sweep_err"] = str(e)
    # 2026-11-02 사용자 "1시간 스윕 알림 왔는데 차트에 제대로 표시해줘, 이전처럼": 봇의 1시간 스윕 진입 신호(sweep1h, 4시간 같은 방향)를
    #   그대로 다시 찾아 1시간 차트에 쌍봉/쌍바닥 점·확정 동그라미·되돌림 구역을 그리고, 모든 봉 크기에 2차 지정가·손절·익절(3R) 선을 표시. 24시간 지나면 사라짐
    try:
        h1all = X.candles("1H")
        h1d = [c for c in h1all if c["done"]]
        h4d = [c for c in X.candles("4H") if c["done"]]
        s4 = X.supertrend(h4d)
        found = None
        # 2026-11-29: 2차 체결 뒤 최대 7일 보유하므로 받은 1시간봉(150개) 안에서 최대한 뒤까지 찾음
        for k in range(len(h1d), max(70, len(h1d) - 84), -1):
            sw_ = X.sweep1h(h1d[:k])
            if not sw_:
                continue
            cts = h1d[k - 1]["ts"] + 3600000
            d4_ = None
            for c4, s_ in zip(h4d, s4):
                if c4["ts"] + 14400000 <= cts: d4_ = s_[0]
            if d4_ != (1 if sw_["bull"] else -1):
                continue
            # 2026-11-03: 같은 스윕(key)이 뒤 봉에서 다시 확정돼도 봇은 첫 확정 때 한 번만 알림 → 차트도 첫 확정 봉 기준으로
            k0 = k
            for kk in range(k - 1, max(70, k - 13), -1):
                z_ = X.sweep1h(h1d[:kk])
                if z_ and z_["key"] == sw_["key"]:
                    k0 = kk; sw_ = z_
            found = (k0, sw_, h1d[k0 - 1]["ts"] + 3600000); break
        # 2026-11-29 사용자 "확인해서 조정하고 백테스트해서 최적화" (bt_sw1h_opt.py·bt_sw1h_opt2.py, 2020~2026 1시간봉 신호 132건):
        #   익절 3R → 4R, 2차 대기 24 → 48시간, 2차 체결 뒤에는 '2차 체결'로 표시하고 손절·익절 또는 7일까지 유지.
        #   1차+2차(0.382) 반반 기준 6년 +37.0R → +60.5R, 2020~23·2024~26 둘 다 신호당 +0.45R 이상, 최근 1년 +18.6R. 5R 이상·손절 여유 변경은 나아지지 않음.
        WAIT2, HOLD = 48 * 3600000, 7 * 86400000
        now_ms = time.time() * 1000
        if found:
            k, sw_, cts = found; bl = sw_["bull"]; e_ = sw_["conf"]; inv_ = sw_["inv"]
            sl_ = inv_ * (0.997 if bl else 1.003); rk_ = abs(sl_ - e_)
            tp_ = e_ + 4 * rk_ if bl else e_ - 4 * rk_
            # 2026-11-30 사용자 "이거 아니야, 한번에 0.168로 설정하자": 롱은 1차·2차 반반 대신 확정 봉 종가에서 0.168 되돌림 자리에 한 번에 진입.
            #   같은 손절·익절(4R)·48h 대기, 롱 42건(2019-12~2026-10): 반반 0.382 +32.4R / 반반 0.5 +34.3R / 한 번에 0.168 +41.0R(체결 41/42, 승률 39%, 2021 빼고 매년 플러스).
            #   같은 날 사용자 "숏도 변경해야해, 즉시는 아니야 물려": 숏도 즉시 진입 없이 0.382 되돌림 자리에 한 번에(4R·48h, 숏 83건 +30.4R·승률 26%,
            #   예전 반반 +28.9R·30%, 한 번에 0.168 +27.8R·28%). 
            one_ = True   # 2026-11-30 사용자 "안 바뀐거 아니야?": 진행 중인 11/29 신호도 새 방식으로 표시
            # 2026-11-30 사용자 "롱 진입을 마지막 노란색 점선으로 맞춰줘": 롱은 0.618 되돌림(맨 아래 노란 점선)에 한 번에 (4R·48h 롱 42건 +23.5R·승률 25%).
            # 2026-11-30 사용자 "네번째 노란점선도 넣어줘 백테스트 해서": 0.786 되돌림 점선 추가(표시만) → 같은 날 사용자 "네 번째 선 삭제"로 뺌. 같은 방식 백테스트 4R·48h 한 번에 진입 — 롱 0.786 +18.9R·승률 20%(0.618 +23.5R·25%), 숏 0.786 +1.7R·승률 8% → 진입은 0.618 유지
            # 같은 날 사용자 "숏은 노란색 맨위 점선으로": 숏도 0.618 되돌림(맨 위 노란 점선)에 한 번에 (4R·48h 숏 83건 +15.4R·승률 18%).
            f2r_ = 0.618 if one_ else 0.382
            b2_ = e_ - f2r_ * (e_ - inv_) if bl else e_ + f2r_ * (inv_ - e_)
            # 2026-11-25 사용자 "바로 바로 업데이트 되게, 헷갈리지 않게": 진행 중인 봉까지 포함해 손절·익절 닿았는지 즉시 판정
            after = [c for c in h1all if c["ts"] >= cts]
            dead = any((c["l"] <= sl_) if bl else (c["h"] >= sl_) for c in after)
            hit = any((c["h"] >= tp_) if bl else (c["l"] <= tp_) for c in after)
            f2 = next((c["ts"] for c in after if c["ts"] < cts + WAIT2 and ((c["l"] <= b2_) if bl else (c["h"] >= b2_))), None)
            live = (now_ms - cts < HOLD) and (f2 is not None or now_ms - cts < WAIT2)
        if found and live:
            out["_sw1h_ctx"] = dict(after=after, f2=f2, cts=cts, HOLD=HOLD)   # 아래 '손절가 숏 자리에서 익절 상한'용 (응답 전에 지움)
            nm = "롱" if bl else "숏"
            stt = " (손절됨)" if dead else (" (익절됨)" if hit else ((" (진입 체결 %s UTC)" if one_ else " (2차 체결 %s UTC)") % time.strftime("%m/%d %H:%M", time.gmtime(f2 / 1000)) if f2 else ""))
            #   손절·익절 닿은 신호는 "롱/숏 대기" 선을 바로 지움(실제 주문처럼 보이지 않게)
            if not dead and not hit:
                out["orders"] = list(out.get("orders", [])) + [
                    dict(side="long" if bl else "short", px=round(b2_, 4), tp=round(tp_, 4), sl=round(sl_, 4), usdt=0, note="1시간 스윕 2차", one=one_,
                         filled=bool(f2), until=time.strftime("%m/%d %H:%M", time.gmtime(((f2 and cts + HOLD) or (cts + WAIT2)) / 1000))),
                ]
            out["sw1h"] = dict(kind="bull" if bl else "bear", conf=e_, inv=inv_, b2=round(b2_, 4), sl=round(sl_, 4), tp=round(tp_, 4), dead=dead, hit=hit,
                               filled=bool(f2), one=one_,
                               txt=("1시간 스윕 %s 신호 %s UTC — 진입 %.4f (한 번에) · 손절 %.4f · 익절 %.4f (4R)%s" % (
                                   nm, time.strftime("%m/%d %H:%M", time.gmtime(cts / 1000)), b2_, sl_, tp_, stt)) if one_ else
                                   ("1시간 스윕 %s 신호 %s UTC — 1차 %.4f · 2차 %.4f · 손절 %.4f · 익절 %.4f (4R)%s" % (
                                   nm, time.strftime("%m/%d %H:%M", time.gmtime(cts / 1000)), e_, b2_, sl_, tp_, stt)))
            if tf == "1H":
                LOOK = 16; TOL = 0.002; seg = range(k - LOOK, k)
                ext = (lambda c: c["l"]) if bl else (lambda c: c["h"])
                bots = [i for i in seg if (ext(h1d[i]) <= inv_ * (1 + TOL) if bl else ext(h1d[i]) >= inv_ * (1 - TOL))]
                o1 = len(cs) - NB if len(cs) > NB else 0
                ix = {c["ts"]: i - o1 for i, c in enumerate(cs)}
                i1, i2, ic = ix.get(h1d[bots[0]]["ts"], -1), ix.get(h1d[bots[-1]]["ts"], -1), ix.get(h1d[k - 1]["ts"], -1)
                if i1 >= 0 and ic >= 0:
                    rg_ = abs(e_ - inv_)
                    lv_ = {str(f): round(e_ + f * rg_ if not bl else e_ - f * rg_, 4) for f in (0.382, 0.5, 0.618)}
                    out["sweep"] = dict(kind="bull" if bl else "bear", level=inv_, i1=i1, i2=i2, ic=ic, conf=e_, broken=dead,
                                        rt=dict(j=ic, ext=e_, inv=sl_, lv=lv_), sig=True, size=0)
    except Exception as e:
        out["sw1h_err"] = str(e)
    # 2026-11-29 사용자 "이런거 확정되기전 예고해 줄 수 있어": 1시간 스윕 쌍바닥/쌍봉이 만들어졌지만 아직 확정 봉(바닥 봉들 고점 위 마감)이 안 나온 상태를 예고.
    #   판정은 sweep1h 와 같고(16봉 안 2개 바닥·0.2%·12봉 이내·앞 48봉 저점 아래, 4시간 같은 방향), 확정만 빠짐. 두 번째 바닥 뒤 바닥 아래 마감이면 사라짐.
    #   2020~2026 1시간봉: 예고 379번 중 33%가 확정, 확정 131번 중 95%가 미리 예고됨, 예고 → 확정 중앙값 3시간. 예고 때 미리 들어가도 나아지지 않아 확정 뒤 진입 그대로.
    try:
        h1all = X.candles("1H"); cs_ = [c for c in h1all if c["done"]]; cur_ = h1all[-1] if h1all and not h1all[-1]["done"] else None
        h4d = [c for c in X.candles("4H") if c["done"]]; d4 = X.supertrend(h4d)[-1][0] if h4d else 0
        N_ = len(cs_); LOOK, TOL, GAP, PRIOR = 16, 0.002, 12, 48
        for bull in (True, False):
            if N_ < LOOK + PRIOR + 2 or d4 != (1 if bull else -1):
                continue
            seg = range(N_ - LOOK, N_); ext = (lambda c: c["l"]) if bull else (lambda c: c["h"])
            m = (min if bull else max)(ext(cs_[i]) for i in seg)
            prior = [ext(cs_[i]) for i in range(N_ - LOOK - PRIOR, N_ - LOOK)]
            if (bull and not m < min(prior)) or (not bull and not m > max(prior)):
                continue
            bots = [i for i in seg if (ext(cs_[i]) <= m * (1 + TOL) if bull else ext(cs_[i]) >= m * (1 - TOL))]
            if len(bots) < 2 or bots[-1] - bots[0] > GAP:
                continue
            i2 = bots[-1]; edge = max(cs_[i]["h"] for i in bots) if bull else min(cs_[i]["l"] for i in bots)
            if any(((cs_[j]["c"] > edge) if bull else (cs_[j]["c"] < edge)) for j in range(i2 + 1, N_)):
                continue
            if any(((cs_[j]["c"] < m) if bull else (cs_[j]["c"] > m)) for j in range(i2 + 1, N_)):
                continue
            sl_ = m * (0.997 if bull else 1.003)
            e_ = edge; tp_ = e_ + 4 * abs(e_ - sl_) if bull else e_ - 4 * abs(e_ - sl_)   # 2026-11-29: 3R → 4R (bt_sw1h_opt2.py)
            nxt = (cur_["ts"] if cur_ else cs_[-1]["ts"] + 3600000) + 3600000
            now_ok = cur_ is not None and ((cur_["c"] > edge) if bull else (cur_["c"] < edge))
            out["sw1h_pre"] = dict(kind="bull" if bull else "bear", inv=m, edge=round(edge, 4), sl=round(sl_, 4), tp=round(tp_, 4), now=now_ok,
                                   due=time.strftime("%H:%M", time.gmtime(nxt / 1000)))
            break
    except Exception as e:
        out["sw1h_pre_err"] = str(e)
    trend = {}
    for k, b in (("15분", "15m"), ("1시간", "1H"), ("4시간", "4H"), ("일봉", "1Dutc"), ("주봉", "1Wutc"), ("월봉", "1Mutc")):
        try:
            s = X.supertrend([c for c in X.candles(b) if c["done"]])[-1]
            trend[k] = [s[0], round(s[1], 4)]
        except Exception:
            pass
    out["trend"] = trend
    # 2026-10-20 사용자: 5분~주봉 RSI 목표가(다음 봉 마감 기준) + 그 근처(±0.5%) 청산 물량
    rt = []
    for k, b in (("5분", "5m"), ("15분", "15m"), ("1시간", "1H"), ("4시간", "4H"), ("일봉", "1Dutc"), ("주봉", "1Wutc")):
        try:
            rt.append(dict(tf=k, **rsi_targets([c["c"] for c in X.candles(b) if c["done"]], live=price)))
        except Exception as e:
            rt.append(dict(tf=k, err=str(e)))
    def near(v, zs):
        z = [z_ for z_ in zs if abs(z_[0] / v - 1) < 0.005]
        return max(z, key=lambda q: q[1]) if z else None
    for r in rt:
        if "up" in r:
            r["up"] = [[R, round(v, 4), near(v, out.get("liq_up", []))] for R, v in r["up"]]
            r["dn"] = [[R, round(v, 4), near(v, out.get("liq_dn", []))] if v > 0 else [R, None, None] for R, v in r["dn"]]   # 0 이하는 도달 불가
    out["rsit"] = rt
    # 2026-11-10 사용자 "진입, 손절, 익절 완벽하게 하도록 설정해봐": 15분 파동 되돌림 3분할 계획(plan15)을 차트에 표시
    try:
        import plan15
        out["plan"] = plan15.live(X, price)
    except Exception as e:
        out["plan"] = dict(html='<div class="mut">계획 계산 오류: %s</div>' % e, lines=[])
    # 2026-11-29 사용자 "익절이 1.063 이고 숏 진입이 1.0452 면 아닌데 다시 확인해봐": 1시간 스윕 롱 익절(4R)이 대시보드 「손절가 숏」 진입가보다 위면
    #   롱 익절을 그 진입가 0.3% 아래로 내림(손절가 숏 백테스트: 그 자리 도달 뒤 60%가 하락 쪽 먼저, 6년 131건 +0.32R — 롱을 그 위까지 들고 갈 근거 없음).
    #   일반적인 익절 상한(최근 3·7·14일 고점)은 bt_sw1h_cap.py 에서 6년 +60.5R → +16~45R 로 나빠져 쓰지 않음. 숏 자리가 있을 때만 깎음.
    ctx = out.pop("_sw1h_ctx", None)
    try:
        s1 = out.get("sw1h")
        if ctx and s1 and s1["kind"] == "bull" and not s1["dead"]:
            import re as _re
            ss = [float(l["px"]) for l in (out["plan"].get("lines") or []) if _re.match(r"^손절가 숏 \d", str(l.get("t", "")))]
            cap = [v * 0.997 for v in ss if s1["conf"] < v * 0.997 < s1["tp"]]
            if cap:
                tp0 = s1["tp"]; tpc = round(min(cap), 4)
                hit = any(c["h"] >= tpc for c in ctx["after"])
                s1.update(tp=tpc, tp4r=tp0, hit=hit, capped=True,
                          txt=s1["txt"].replace("익절 %.4f (4R)" % tp0, "익절 %.4f (손절가 숏 %.4f 아래 · 4R %.4f)" % (tpc, min(ss), tp0)).replace(" (익절됨)", "") + (" (익절됨)" if hit else ""))
                od = [o for o in out.get("orders", []) if o.get("note") == "1시간 스윕 2차"]
                for o in od:
                    o["tp"] = tpc
                if hit:
                    out["orders"] = [o for o in out.get("orders", []) if o.get("note") != "1시간 스윕 2차"]
    except Exception as e:
        out["sw1h_cap_err"] = str(e)
    try:
        pr = out.get("sw1h_pre")
        if pr:
            bl = pr["kind"] == "bull"; col = "#3fb950" if bl else "#f85149"; f4 = lambda v: "%.4f" % v
            row = lambda a, b, c="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % c) if c else "", b)
            h = ('<div style="margin-top:6px;border-top:1px solid #30363d;padding-top:6px;display:flex;justify-content:space-between;align-items:center">'
                 '<b style="color:%s;white-space:nowrap">1시간 스윕 %s 예고</b><span style="border:1px solid #d29922;color:#d29922;border-radius:4px;padding:0 5px;font-size:11px;white-space:nowrap">%s</span></div>') % (
                 col, "롱" if bl else "숏", "이번 봉 확정 예상" if pr["now"] else "확정 대기")
            h += row("바닥" if bl else "꼭대기", "%s %s" % ("쌍바닥" if bl else "쌍봉", f4(pr["inv"])), col)
            h += row("확정", "1H 종가 %s %s 마감 (다음 마감 %s UTC)" % (f4(pr["edge"]), "위" if bl else "아래", pr["due"]), "#d29922")
            h += row("예상", ("진입 = 확정 봉 종가에서 %s 되돌림 (한 번에) · 손절 %%s · 익절은 확정 때 4R" % "0.618") % f4(pr["sl"]), "#8a94a3")
            h += row("취소", "1H 종가 %s %s" % (f4(pr["inv"]), "아래" if bl else "위"), "#8a94a3")
            h += row('<span class="mut">확률</span>', '<span class="mut">예고의 33%가 확정 · 확정의 95%가 예고 먼저 · 확정 전엔 진입 안 함</span>', "#8a94a3")
            pl = out.get("plan") or {}
            h2 = pl.get("html2") or ""
            try:   # 2026-12-07 사용자 "가독성 있게, 한곳으로 몰아서 다시 만들어줘": 매매 계획 표(oneplan.py) 안 같은 방향 묶음에 한 줄로. 표가 아니면 예전처럼 뒤에 붙임
                import oneplan
                h2 = oneplan.inject(h2, h)
            except Exception:
                h2 += h
            out["plan"] = dict(pl, html2=h2,
                               lines=list(pl.get("lines") or []) + [dict(px=pr["edge"], c="#d29922", dash=[2, 3], t="스윕 %s 예고 확정선 %s" % ("롱" if bl else "숏", f4(pr["edge"])), fit=1)])
    except Exception as e:
        out["sw1h_pre_err2"] = str(e)
    # 2026-11-20 사용자 "SM을 차트에 연결": 하이퍼리퀴드 스마트머니/스튜피드머니 (GitHub Actions xrp-sm → sm-data)
    try:
        import sm_feed
        sm = sm_feed.get()
        out["sm"] = sm
        S = sm.get("smart") or {}
        # 2026-11-20 "쉽게 이해할 수 있도록": 선 이름을 지지/저항 + 누구의 평단인지로
        U = (sm.get("stupid") or {}).get("avg_long")
        out["plan"] = dict(out["plan"], lines=list(out["plan"].get("lines") or []))  # plan15 캐시를 건드리지 않게 복사 (선 중복 방지)
        if sm.get("age", 1e9) < 6 * 3600:
            for k, nm in (("avg_short", "고수 숏 평단"), ("avg_long", "고수 롱 평단")):
                v = S.get(k)
                if not v:
                    continue
                sr = "저항" if v > price else "지지"
                extra = " · 물린 개미 롱 본전" if (k == "avg_short" and U and abs(U / v - 1) < 0.03) else ""
                out["plan"].setdefault("lines", []).append(dict(px=v, c="#e5534b" if sr == "저항" else "#1fb57f", dash=[8, 3, 2, 3],
                                                              t="%s %.4f (%s%s)" % (sr, v, nm, extra), fit=0))
    except Exception as e:
        out["sm"] = dict(err=str(e)[:120])
    # 2026-12-14 사용자 "왜 서로 달라? 복잡해 깔끔하게 볼수 있도록 차트 다시 정리": 표(매매 계획)에 보이는 줄의 진입·손절·익절 선만 그림.
    #   다른 규칙·BTC 시나리오·스윕 예고·고수 평단 선은 차트에서 뺌(표와 차트가 항상 같은 숫자)
    try:
        pk = (out.get("plan") or {}).get("picked")
        if pk is not None:
            import re as _re
            UPc, DNc, SLc, TPc = "#3fb950", "#f85149", "#f0883e", "#3fb950"
            ln = []
            for it in pk:
                sd = it.get("side"); nm = it.get("name") or ""
                kr = "롱" if sd == "long" else ("숏" if sd == "short" else "보유")
                col = DNc if sd == "short" else UPc
                st = it.get("st")
                lab = nm if nm.startswith("내 ") else "%s %s" % (nm, kr)
                if isinstance(it.get("en"), (int, float)):
                    ln.append(dict(px=round(it["en"], 4), c=col, dash=[] if st == "open" else [6, 3], t="%s 진입 %.4f%s" % (lab, it["en"], " (진행 중)" if st == "open" else ""), fit=1))
                    if isinstance(it.get("sl"), (int, float)):
                        ln.append(dict(px=round(it["sl"], 4), c=SLc, dash=[2, 2], t="%s 손절 %.4f" % (lab, it["sl"]), fit=1))
                    for k in ("tp", "tp2"):
                        if isinstance(it.get(k), (int, float)):
                            ln.append(dict(px=round(it[k], 4), c=TPc, dash=[4, 3], t="%s 익절 %.4f" % (lab, it[k]), fit=1))
                else:
                    m = _re.search(r"\d+\.\d{3,}", it.get("cond") or "")
                    if m and st != "none":
                        ln.append(dict(px=float(m.group(0)), c=col, dash=[1, 4], t="%s 조건 %s (%s)" % (lab, m.group(0), it.get("cond")), fit=0))
            out["plan"] = dict(out["plan"], lines=ln)
            out["plan"].pop("picked", None)
    except Exception as e:
        out["clean_err"] = str(e)[:120]
    return out

def rsi_targets(cl, n=14, live=None):
    """지금 진행 중인 봉이 그 가격에 마감하면 RSI(와일더 14)가 R 이 되는 가격.
    2026-10-21: 표시 RSI 는 진행 중인 봉(현재가)까지 넣은 실시간 값, 이미 넘은 레벨도 양방향으로 정확히 계산"""
    g = l = 0.0
    for i in range(1, n + 1):
        ch = cl[i] - cl[i - 1]; g += max(ch, 0); l += max(-ch, 0)
    g /= n; l /= n
    for i in range(n + 1, len(cl)):
        ch = cl[i] - cl[i - 1]
        g = (g * (n - 1) + max(ch, 0)) / n; l = (l * (n - 1) + max(-ch, 0)) / n
    c = cl[-1]
    def rsi_at(P):
        ch = P - c
        g2 = (g * (n - 1) + max(ch, 0)) / n; l2 = (l * (n - 1) + max(-ch, 0)) / n
        return 100 - 100 / (1 + g2 / l2) if l2 else 100.0
    def target(R):
        rs = R / (100 - R)
        x = rs * l * (n - 1) - g * (n - 1)          # 오르는 쪽
        if x >= 0:
            return c + x
        d = g * (n - 1) / rs - l * (n - 1)          # 내리는 쪽
        return c - d
    now = rsi_at(live if live else c)
    up = [(R, target(R)) for R in (70, 80, 85)]
    dn = [(R, target(R)) for R in (30, 20, 15)]
    return dict(rsi=round(now, 1), close=c, up=up, dn=dn)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body, ctype):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/data":
            # 2026-12-08: 백그라운드 계산 결과를 바로 돌려줌 — 처음 보는 봉 크기만 최대 90초 기다림
            q = urllib.parse.parse_qs(u.query)
            tf = q.get("tf", ["15m"])[0]
            if tf not in TFS: tf = "15m"
            with _WL: _WANT[tf] = time.time()
            _EV.set()
            t_end = time.time() + 90
            while time.time() < t_end and not (_OUT.get(tf) and _OUT[tf][1] is not None):
                time.sleep(0.5)
            o = _OUT.get(tf)
            if o and o[1] is not None:
                d = dict(o[1]); d["age"] = int(time.time() - o[0])
                if o[2]: d["stale_err"] = o[2]
                self.send(200, json.dumps(d), "application/json")
            else:
                self.send(503, json.dumps({"error": "첫 계산 중 (느린 회선) — 잠시 뒤 다시: %s" % ((o and o[2]) or "")}), "application/json")
        elif u.path == "/hl":   # 2026-11-27 하이퍼리퀴드 고래 실시간
            self.send(200, json.dumps(hl_whale.get()), "application/json")
        elif u.path in ("/icon192.png", "/icon512.png"):   # 2026-10-22 홈 화면 아이콘
            self.send(200, open(os.path.join(BASE, u.path.strip("/")), "rb").read(), "image/png")
        elif u.path == "/manifest.json":
            self.send(200, json.dumps({"name": "XRP 차트", "short_name": "XRP 차트", "start_url": "/", "display": "fullscreen",
                                       "orientation": "landscape", "background_color": "#0e1116", "theme_color": "#0e1116",
                                       "icons": [{"src": "/icon192.png", "sizes": "192x192", "type": "image/png"},
                                                 {"src": "/icon512.png", "sizes": "512x512", "type": "image/png"}]}, ensure_ascii=False),
                      "application/manifest+json")
        elif u.path == "/full":   # 2026-11-29 사용자 "차트를 처음부터 확인할 수 있도록": 2013년부터 전체 차트(xrp_full_chart.html)
            self.send(200, open(os.path.join(BASE, "xrp_full_chart.html"), encoding="utf-8").read(), "text/html; charset=utf-8")
        else:
            self.send(200, open(os.path.join(BASE, "dash.html"), encoding="utf-8").read(), "text/html; charset=utf-8")

if __name__ == "__main__":
    # 2026-10-21: 차트 늦게 갱신 → 화면 갱신(10초)에 맞춰 캔들 캐시 단축
    X._TTL.update({"5m": 8, "15m": 8, "1H": 8, "4H": 8, "1Dutc": 60, "1Wutc": 600, "1Mutc": 600})
    threading.Thread(target=_worker, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8765), H).serve_forever()   # 2026-10-22: 폰(같은 와이파이)에서도 보기
