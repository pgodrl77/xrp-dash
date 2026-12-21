# 2026-11-27 사용자 "Hypurrscan 연결해서 차트에 실시간 업데이트"
# Hypurrscan 이 보여 주는 하이퍼리퀴드 공개 데이터(api.hyperliquid.xyz/info)를 직접 읽어 대시보드에 붙인다.
#  - XRP 큰손: sm_xrp.json 의 XRP 보유 지갑 중 명목가 상위 TOP 개를 20초마다 다시 조회 → 진입·청산가·평가손익
#  - 추적 주소(hl_watch.json): 전 코인 포지션 + 최근 체결에서 강제 청산(liquidation) / 직접 정리 여부
# 백그라운드 스레드가 갱신하고 /hl 은 캐시만 돌려준다(선박 회선 부담: 1회 약 12건·수십 KB).
import json, os, time, threading, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
INFO = "https://api.hyperliquid.xyz/info"
SM = os.path.join(BASE, "sm_xrp.json")
WATCH = os.path.join(BASE, "hl_watch.json")
TOP = 10          # 실시간으로 다시 조회할 XRP 큰손 수
EVERY = 20        # 초
FILLS_EVERY = 300  # 추적 주소 체결 내역 조회 간격(초) - 응답이 커서 5분에 한 번
_c = {"t": 0, "xrp": [], "watch": {}, "mid": {}, "err": None, "ft": 0}
_lk = threading.Lock()

if not os.path.exists(WATCH):
    json.dump([{"a": "0x1f250df59a777d61cb8bd043c12970f3afe4f925", "label": "BTC 40배 고래 (코인텔레그래프 11/27)"}],
              open(WATCH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def post(body, timeout=15):
    req = urllib.request.Request(INFO, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": "xrp-dash"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def _positions(st):
    out = []
    for ap in st.get("assetPositions") or []:
        p = ap.get("position") or {}
        szi = float(p.get("szi") or 0)
        if not szi:
            continue
        lev = p.get("leverage") or {}
        out.append(dict(coin=p.get("coin"), szi=szi, ntl=abs(float(p.get("positionValue") or 0)), e=float(p.get("entryPx") or 0),
                        liq=float(p.get("liquidationPx") or 0), u=float(p.get("unrealizedPnl") or 0),
                        lev=int(lev.get("value") or 0), cross=lev.get("type") == "cross"))
    return out


def _xrp_addrs():
    try:
        d = json.load(open(SM, encoding="utf-8"))
        pos = sorted(d.get("pos") or [], key=lambda p: -abs(p.get("ntl") or 0))
        seen, out = set(), []
        for p in pos:
            if p["a"] not in seen:
                seen.add(p["a"]); out.append((p["a"], p.get("g", "")))
            if len(out) >= TOP:
                break
        return out
    except Exception:
        return []


def _watch_list():
    try:
        return json.load(open(WATCH, encoding="utf-8"))
    except Exception:
        return []


def _fills(addr, prev_pos):
    """최근 체결로 마지막 정리가 강제 청산인지 직접 정리인지 판단"""
    fs = post({"type": "userFills", "user": addr}) or []
    fs = sorted(fs, key=lambda f: -f.get("time", 0))[:2000]
    liq = [f for f in fs if f.get("liquidation")]
    closes = [f for f in fs if "Close" in (f.get("dir") or "")]
    last = None
    if liq:
        f = liq[0]
        last = dict(kind="liq", coin=f.get("coin"), px=float(f["px"]), t=f["time"] // 1000)
    if closes and (not last or closes[0]["time"] // 1000 > last["t"] + 60):
        grp = [f for f in closes if f.get("coin") == closes[0].get("coin") and closes[0]["time"] - f["time"] < 12 * 3600_000]
        sz = sum(float(f["sz"]) for f in grp)
        vwap = sum(float(f["sz"]) * float(f["px"]) for f in grp) / sz if sz else 0
        pnl = sum(float(f.get("closedPnl") or 0) for f in grp)
        last = dict(kind="close", coin=closes[0].get("coin"), dir=closes[0].get("dir"), px=round(vwap, 4), sz=sz, pnl=round(pnl),
                    t=closes[0]["time"] // 1000)
    return last


def _loop():
    while True:
        try:
            mid = post({"type": "allMids"})
            xr = []
            for a, g in _xrp_addrs():
                try:
                    st = post({"type": "clearinghouseState", "user": a})
                    for p in _positions(st):
                        if p["coin"] == "XRP":
                            xr.append(dict(p, a=a, g=g))
                except Exception:
                    pass
            xr.sort(key=lambda p: -p["ntl"])
            now = time.time()
            do_fills = now - _c["ft"] > FILLS_EVERY
            wt = {}
            for w in _watch_list():
                a = w["a"].lower()
                try:
                    st = post({"type": "clearinghouseState", "user": a})
                    acct = float((st.get("marginSummary") or {}).get("accountValue") or 0)
                    try:
                        spot = post({"type": "spotClearinghouseState", "user": a})
                        acct += sum(float(b.get("total") or 0) for b in spot.get("balances") or [] if b.get("coin") == "USDC")
                    except Exception:
                        pass
                    rec = dict(a=a, label=w.get("label", ""), acct=round(acct), pos=_positions(st))
                    old = _c["watch"].get(a) or {}
                    rec["last"] = _fills(a, rec["pos"]) if do_fills else old.get("last")
                    wt[a] = rec
                except Exception as e:
                    wt[a] = dict(_c["watch"].get(a) or dict(a=a, label=w.get("label", ""), pos=[]), err=str(e)[:80])
            with _lk:
                _c.update(t=int(now), xrp=xr, watch=wt, err=None,
                          mid={k: float(mid[k]) for k in ("BTC", "ETH", "XRP") if k in mid})
                if do_fills:
                    _c["ft"] = now
        except Exception as e:
            with _lk:
                _c["err"] = str(e)[:120]
        time.sleep(EVERY)


_started = False


def get():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, daemon=True).start()
    with _lk:
        return dict(t=_c["t"], age=int(time.time() - _c["t"]) if _c["t"] else None, xrp=_c["xrp"],
                    watch=list(_c["watch"].values()), mid=_c["mid"], err=_c["err"])
