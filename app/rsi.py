# 2026-10-19: RSI 추세선 돌파 — RSI(14)의 높아지는 저점끼리(상승 추세선) / 낮아지는 고점끼리(하락 추세선)를 잇고
# 마감된 봉의 RSI가 그 선을 뚫으면 신호. RSI가 가격보다 먼저 꺾이는 경우가 많음 (선행 신호)

def rsi(cl, n=14):
    out = [None] * len(cl)
    if len(cl) <= n:
        return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = cl[i] - cl[i - 1]; g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    out[n] = 100 - 100 / (1 + g / l) if l else 100.0
    for i in range(n + 1, len(cl)):
        d = cl[i] - cl[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n; l = (l * (n - 1) + max(-d, 0)) / n
        out[i] = 100 - 100 / (1 + g / l) if l else 100.0
    return out

def _piv(v, w, lo):
    res = []
    for i in range(w, len(v) - w):
        win = v[i - w:i + w + 1]
        if None in win:
            continue
        if (lo and v[i] == min(win)) or (not lo and v[i] == max(win)):
            res.append(i)
    return res

def _line(v, pts, rising):
    # 마지막 두 꼭지로 선을 만들되, 두 꼭지 사이에 선을 2 이상 뚫은 값이 있으면 그 앞 꼭지로 바꿔 다시 시도
    for k in range(len(pts) - 1, 0, -1):
        for j in range(k - 1, max(-1, k - 4), -1):
            i1, i2 = pts[j], pts[k]
            if (v[i2] > v[i1]) != rising or i2 - i1 < 4:
                continue
            s = (v[i2] - v[i1]) / (i2 - i1)
            bad = any((v[t] < v[i1] + s * (t - i1) - 2) if rising else (v[t] > v[i1] + s * (t - i1) + 2)
                      for t in range(i1 + 1, i2))
            if not bad:
                return dict(i1=i1, i2=i2, v1=v[i1], s=s)
        break
    return None

def divergence(cs, w=3, look=60, recent=12, gap=3.0, trend=None):
    """2026-10-19 일반 다이버전스 (마감 봉만). 상승: 가격 저점↓ + RSI 저점↑ / 하락: 가격 고점↑ + RSI 고점↓.
    두 번째 꼭지가 최근 recent 봉 안에 있을 때만. 반환 dict 또는 None (i1·i2는 마감 봉 목록 기준 인덱스)"""
    done = [c for c in cs if c["done"]]
    r = rsi([c["c"] for c in done])
    n = len(done); st = max(w, n - look)
    lows = [i for i in range(st, n - w) if done[i]["l"] == min(d["l"] for d in done[i - w:i + w + 1])]
    highs = [i for i in range(st, n - w) if done[i]["h"] == max(d["h"] for d in done[i - w:i + w + 1])]
    best = None
    # 2026-10-19 v2: 새 저점(고점)이 다이버전스가 아니어도, 기한(recent) 안의 앞선 쌍을 계속 추적
    for k in range(len(lows) - 1, 0, -1):
        i1, i2 = lows[k - 1], lows[k]
        if n - 1 - i2 > recent:
            break
        if (i2 - i1 >= 5 and r[i1] is not None and r[i2] is not None
                and done[i2]["l"] < done[i1]["l"] and r[i2] > r[i1] + gap):
            best = dict(kind="bull", i1=i1, i2=i2, p1=done[i1]["l"], p2=done[i2]["l"], r1=round(r[i1], 1), r2=round(r[i2], 1), ts=done[i2]["ts"])
            break
    for k in range(len(highs) - 1, 0, -1):
        i1, i2 = highs[k - 1], highs[k]
        if n - 1 - i2 > recent:
            break
        if (i2 - i1 >= 5 and r[i1] is not None and r[i2] is not None
                and done[i2]["h"] > done[i1]["h"] and r[i2] < r[i1] - gap):
            if best is None or i2 > best["i2"]:
                best = dict(kind="bear", i1=i1, i2=i2, p1=done[i1]["h"], p2=done[i2]["h"], r1=round(r[i1], 1), r2=round(r[i2], 1), ts=done[i2]["ts"])
            break
    if best:
        # 2026-10-19 무효 조건: 두 번째 꼭지(상승=저점, 하락=고점)를 마감 봉이 넘어서면 깨진 것
        best["inv"] = best["p2"]
        after = done[best["i2"] + 1:]
        # 2026-10-19 v3: RSI 차이 기준 3 이상 + 1시간 추세(trend='up'/'down')를 거스르면 weak
        best["weak"] = bool(trend) and ((best["kind"] == "bull" and trend == "down") or (best["kind"] == "bear" and trend == "up"))
        best["broken"] = any((c["c"] < best["p2"]) if best["kind"] == "bull" else (c["c"] > best["p2"]) for c in after)
    return best

def trend_lines(cs, look=90, w=3):
    """마감된 봉만 사용. 반환: rsi 목록, 상승선, 하락선, 신호('breakdown'|'breakout'|None)"""
    done = [c for c in cs if c["done"]]
    r = rsi([c["c"] for c in done])
    n = len(r); st = max(0, n - look)
    seg = r[st:]
    up = _line(seg, _piv(seg, w, True), True)
    dn = _line(seg, _piv(seg, w, False), False)
    at = lambda L, i: L["v1"] + L["s"] * (i - L["i1"])
    sig = None; last = len(seg) - 1
    if up and last > up["i2"] + w and seg[last] is not None and seg[last - 1] is not None:
        if seg[last] < at(up, last) and seg[last - 1] >= at(up, last - 1):
            sig = "breakdown"
    if dn and last > dn["i2"] + w and seg[last] is not None and seg[last - 1] is not None:
        if seg[last] > at(dn, last) and seg[last - 1] <= at(dn, last - 1):
            sig = "breakout"
    for L in (up, dn):
        if L:
            L["now"] = round(at(L, last), 2)
            L["i1"] += st; L["i2"] += st
    return dict(rsi=r, up=up, dn=dn, sig=sig, last=round(seg[last], 2) if seg and seg[last] is not None else None, ts=done[-1]["ts"] if done else None)


def divergence_candidate(cs, w=3, look=110, gap=3.0, trend=None):
    """2026-11-26 다이버전스 후보: 새 저점(고점) 뒤 마감 봉이 1~2개뿐이라 아직 3봉 확정 전인 것.
    직전 확정 저점(고점)과 비교해 다이버전스 조건이면 반환(k=저점 뒤 마감 봉 수). 3봉이 지나면 divergence()가 이어받음.
    백테스트(bt_div_candidate.py, 6년): 후보→확정 1H 78% · 4H 84~88% · 일봉 상승 11/11 하락 9/15. 확정된 다이버전스는 모두 2봉 전에 후보로 떴음."""
    done = [c for c in cs if c["done"]]
    r = rsi([c["c"] for c in done])
    n = len(done); t = n - 1; st = max(w, n - look)
    best = None
    for kind in ("bull", "bear"):
        lo = kind == "bull"
        v = [c["l"] if lo else c["h"] for c in done]
        ext = min if lo else max
        piv = [i for i in range(st, n - w) if v[i] == ext(v[i - w:i + w + 1])]
        for k in (1, 2):
            i2 = t - k
            if i2 - w < 0 or v[i2] != ext(v[i2 - w:t + 1]):
                continue
            p1 = [i for i in piv if i < i2]
            if not p1:
                continue
            i1 = p1[-1]
            if (i2 - i1 >= 5 and r[i1] is not None and r[i2] is not None
                    and ((v[i2] < v[i1] and r[i2] > r[i1] + gap) if lo else (v[i2] > v[i1] and r[i2] < r[i1] - gap))):
                if best is None or i2 > best["i2"]:
                    best = dict(kind=kind, i1=i1, i2=i2, p1=v[i1], p2=v[i2], r1=round(r[i1], 1), r2=round(r[i2], 1),
                                ts=done[i2]["ts"], k=k, inv=v[i2], cand=True,
                                weak=bool(trend) and ((lo and trend == "down") or (not lo and trend == "up")))
            break
    return best