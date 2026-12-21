# 2026-10-19: 청산 물량 추정 지도 (liquidation clusters) — OKX 무료 데이터만 사용
# 방법: 1시간마다 미결제약정(OI)이 늘어난 만큼 새 포지션이 생겼다고 보고, 그 봉 가격을 진입가로 잡아
#       흔한 레버리지(10·25·50·100배)별 청산가를 계산해 가격대별로 쌓음. 그 뒤 가격이 이미 지나간 청산가는 "털린 것"으로 빼고 남은 것만 표시.
#       + 최근 실제 청산 체결(롱/숏 금액)
import time, json, urllib.request

INST = "XRP-USDT-SWAP"
LEV = ((10, 0.2), (25, 0.3), (50, 0.3), (100, 0.2))   # 레버리지 분포 가정
BIN = 0.005                                          # 0.005달러 단위로 묶음
_C = {}
START = {"up": {}, "dn": {}}                         # 청산 자리별 생긴 시점(ms) — 대시보드가 그 시점부터 띠를 그림

def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "xrp-alert"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())

def _cached(key, ttl, fn):
    t, v = _C.get(key, (0, None))
    if v is not None and time.time() - t < ttl:
        return v
    v = fn(); _C[key] = (time.time(), v); return v

def _hist():
    oi = _get("https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume?ccy=XRP&period=1H")["data"]
    oi = {int(r[0]): float(r[1]) for r in oi}
    cs = _get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=1H&limit=300" % INST)["data"]
    cs = [dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4])) for x in reversed(cs)]
    return oi, cs

def _live():
    # 2026-11-28 사용자 "바로 바로 업데이트 되도록": 1시간봉 기록은 15분마다만 받아서, 그 사이 꼬리로 청산 자리를
    #   쓸고 올라와도 띠가 최대 15분 남아 있었음 → 1분봉 최근 5시간을 10초마다 받아 지나간 저점·고점에 바로 반영
    r = _get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=1m&limit=300" % INST)["data"]
    return [(int(x[0]), float(x[2]), float(x[3])) for x in r]

def clusters(price, hours=168):
    oi, cs = _cached("hist", 60, _hist)   # 2026-12-05 사용자 "청산물량 업데이트 바로 하도록": 15분 → 1분마다 새로 받음(미결제약정·1시간봉, 요청 2개)
    cs = cs[-hours:]
    try:
        lv = _cached("live1m", 10, _live)
    except Exception:
        lv = []
    longs, shorts = {}, {}
    st_up, st_dn = {}, {}
    for i, c in enumerate(cs):
        a, b = oi.get(c["ts"]), oi.get(c["ts"] - 3600000)
        if a is None or b is None or a <= b:
            continue
        new = a - b
        up = c["c"] >= c["o"]
        lw, sw = (0.6, 0.4) if up else (0.4, 0.6)
        ent = (c["h"] + c["l"] + c["c"]) / 3
        later = cs[i + 1:]
        nxt = c["ts"] + 3600000
        lvl = [x for x in lv if x[0] >= nxt]
        lo = min([x["l"] for x in later] + [x[2] for x in lvl] + [price])
        hi = max([x["h"] for x in later] + [x[1] for x in lvl] + [price])
        for L, w in LEV:
            lp = ent * (1 - 1.0 / L)
            sp = ent * (1 + 1.0 / L)
            if lp < lo:   # 아직 안 털린 롱 청산가
                k = round(round(lp / BIN) * BIN, 4); longs[k] = longs.get(k, 0) + new * lw * w
                st_dn.setdefault(k, c["ts"])
            if sp > hi:   # 아직 안 털린 숏 청산가
                k = round(round(sp / BIN) * BIN, 4); shorts[k] = shorts.get(k, 0) + new * sw * w
                st_up.setdefault(k, c["ts"])
    # 2026-11-28 사용자 "아직도 남아 있는데": 띠를 차트 왼쪽 끝부터 그려 그 전에 지나간 봉이 뚫은 것처럼 보였음
    #   → 각 청산 자리가 생긴 시점(그 포지션이 들어온 1시간봉)을 기억해 차트에서 그 시점부터만 그림
    START["up"], START["dn"] = st_up, st_dn
    def top(d, n=3):
        near = {k: v for k, v in d.items() if abs(k - price) / price < 0.25}
        return sorted(near.items(), key=lambda kv: -kv[1])[:n]
    return top(shorts), top(longs)

def recent_liq(minutes=60):
    def f():
        d = _get("https://www.okx.com/api/v5/public/liquidation-orders?instType=SWAP&uly=XRP-USDT&state=filled")["data"]
        return d[0]["details"] if d else []
    det = _cached("liq", 20, f)   # 2026-11-28 120초 → 20초 (실제 청산도 바로 반영)
    cut = time.time() * 1000 - minutes * 60000
    lg = sum(float(x["sz"]) * 100 * float(x["bkPx"]) for x in det if int(x["ts"]) >= cut and x["posSide"] == "long")
    sh = sum(float(x["sz"]) * 100 * float(x["bkPx"]) for x in det if int(x["ts"]) >= cut and x["posSide"] == "short")
    return lg, sh

def text(price):
    up, dn = clusters(price)
    lg, sh = recent_liq(60)
    m = lambda v: "%.1f백만" % (v / 1e6) if v >= 1e5 else "%.0f만" % (v / 1e4)
    s = ["청산 물량 (추정, 달러)"]
    s.append("위(숏 청산): " + (" / ".join("%.4f %s" % (k, m(v)) for k, v in sorted(up)) or "없음"))
    s.append("아래(롱 청산): " + (" / ".join("%.4f %s" % (k, m(v)) for k, v in sorted(dn, reverse=True)) or "없음"))
    s.append("최근 1시간 실제 청산: 롱 %s · 숏 %s" % (m(lg), m(sh)))
    return "\n".join(s), up, dn, lg, sh

if __name__ == "__main__":
    p = float(_get("https://www.okx.com/api/v5/market/ticker?instId=" + INST)["data"][0]["last"])
    print(p); print(text(p)[0])
