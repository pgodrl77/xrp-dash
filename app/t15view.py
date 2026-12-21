# -*- coding: utf-8 -*-
# 2026-12-09 사용자 "1시간 추세 15분 봉으로 차트 업데이트 해줘. 그리고 내가 거래는 결정할게."
#   처음 방식: 1시간 슈퍼트렌드(14,3) 방향으로만, 15분봉이 EMA20 까지 되돌린(최근 2봉 안) 뒤
#   롱 = 종가가 직전 봉 고가·EMA20 위 마감 / 숏 = 종가가 직전 봉 저가·EMA20 아래 마감 → 다음 15분봉 시가 진입.
#   손절 진입 ∓ 15분 ATR×3, 익절 절반 1.5R · 절반 3R, 최대 96봉(24시간). 한 번에 한 거래(클라우드 t15.py 와 같은 순서).
#   백테스트(2023-01~2026-11 15분봉, 수수료 0.07%): 롱 1010건 승률 38% 건당 -0.07% · 숏 1136건 승률 45% 건당 +0.01%
#     최근 1년 롱 +0.01% · 숏 +0.09% / 10/17~11/29 롱 28건 합 +2.6% · 숏 33건 합 +26.9%. 거래 결정은 사용자가 함.
import time
STAT = {1: "4년 1010건 승률 38% 건당 -0.07% · 최근 1년 +0.01% · 10/17~11/29 합 +2.6%",
        -1: "4년 1136건 승률 45% 건당 +0.01% · 최근 1년 +0.09% · 10/17~11/29 합 +26.9%"}
WIN = {1: 38, -1: 45}


def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o


def state(X, price):
    """dict(trend=1/-1, item=oneplan.item, lines=[])"""
    import oneplan, trendsig, h1long
    D1, _ = h1long._bars(X)
    t1 = h1long._st([b["h"] for b in D1], [b["l"] for b in D1], [b["c"] for b in D1])
    tr1 = t1[-1]; end1 = [b["ts"] + 3600000 for b in D1]
    B = trendsig._bars15(X)
    D = [b for b in B if b["done"]]; live = ([b for b in B if not b["done"]] or [None])[-1]
    n = len(D)
    side = "long" if tr1 == 1 else "short"; nm = "추세 " + ("롱" if tr1 == 1 else "숏")
    tip = "1시간 추세 방향 · 15분 EMA20 되돌림 뒤 꺾임 마감 → 다음 봉 시가 · 손절 ATR×3 · 익절 ½ 1.5R / ½ 3R · 최대 24시간 · " + STAT[tr1]
    if n < 400:
        return dict(trend=tr1, item=oneplan.item(side, nm, "none", cond="데이터 준비 중", win=WIN[tr1], tip=tip), lines=[])
    O = [b["o"] for b in D]; H = [b["h"] for b in D]; L = [b["l"] for b in D]; C = [b["c"] for b in D]
    tr = [0.0] + [max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])) for i in range(1, n)]
    atr = _ema(tr, 27); e20 = _ema(C, 20)
    import bisect
    def s1(i):                                        # 15분봉 i 마감 시각에 마감돼 있던 1시간봉 추세
        j = bisect.bisect_right(end1, D[i]["ts"] + 900000) - 1
        return t1[j] if j >= 0 else 0
    f = lambda ms: time.strftime("%m/%d %H:%M", time.gmtime(ms / 1000))
    i = 300; cur = None
    while i < n:
        sd = s1(i)
        if sd == 1:
            ok = min(L[i - 1:i + 1]) <= e20[i] and C[i] > H[i - 1] and C[i] > e20[i]
        elif sd == -1:
            ok = max(H[i - 1:i + 1]) >= e20[i] and C[i] < L[i - 1] and C[i] < e20[i]
        else:
            ok = False
        if not ok:
            i += 1; continue
        ep = O[i + 1] if i + 1 < n else (live["o"] if live else None)
        if ep is None:
            break
        R = 3 * atr[i]; sl = ep - sd * R; tp1 = ep + sd * 1.5 * R; tp2 = ep + sd * 3 * R
        hit1 = False; end = None
        seq = [(H[m], L[m]) for m in range(i + 1, min(n, i + 97))]
        if i + 96 >= n and live:
            seq.append((max(live["h"], price), min(live["l"], price)))
        for q, (hi, lo) in enumerate(seq):
            if (lo <= sl) if sd == 1 else (hi >= sl):
                end = "stop"; break
            if q > 0:
                if (hi >= tp1) if sd == 1 else (lo <= tp1): hit1 = True
                if (hi >= tp2) if sd == 1 else (lo <= tp2): end = "tp"; break
        if end is None and i + 96 < n:
            end = "time"
        if end is None:
            cur = dict(sd=sd, ep=ep, sl=sl, tp1=tp1, tp2=tp2, hit1=hit1, t_in=D[i]["ts"] + 900000, t_out=D[i]["ts"] + 97 * 900000)
            break
        # 끝난 거래 → 다음 신호부터 (백테스트와 같게 청산 봉 다음부터)
        m_end = i + 1 + (q if end != "time" else 95)
        i = m_end + 1
    if cur:
        s = "long" if cur["sd"] == 1 else "short"; nm2 = "추세 " + ("롱" if cur["sd"] == 1 else "숏")
        it = oneplan.item(s, nm2, "open", cur["ep"], cur["sl"], cur["tp1"], cur["tp2"], win=WIN[cur["sd"]],
                          sub="%s 진입 · %s 청산%s" % (f(cur["t_in"]), f(cur["t_out"]), " · 1차 익절됨" if cur["hit1"] else ""), tip=tip)
        col = "#1fb57f" if cur["sd"] == 1 else "#e5534b"
        return dict(trend=tr1, item=it, lines=[
            dict(px=round(cur["ep"], 4), c=col, dash=[4, 3], t="%s 진입 %.4f" % (nm2, cur["ep"]), fit=1),
            dict(px=round(cur["sl"], 4), c="#f0883e", dash=[2, 2], t="%s 손절 %.4f" % (nm2, cur["sl"]), fit=1),
            dict(px=round(cur["tp1"], 4), c="#3fb950", dash=[4, 3], t="%s 익절1 %.4f" % (nm2, cur["tp1"]), fit=1),
            dict(px=round(cur["tp2"], 4), c="#3fb950", dash=[4, 3], t="%s 익절2 %.4f" % (nm2, cur["tp2"]), fit=0)])
    j = n - 1
    lv = live or D[j]
    if tr1 == 1:
        pulled = min(lv["l"], price) <= e20[j] or L[j] <= e20[j]
        cond = ("%.4f 위 마감 시" % max(H[j], e20[j])) if pulled else ("EMA20 %.4f 되돌림 대기" % e20[j])
    else:
        pulled = max(lv["h"], price) >= e20[j] or H[j] >= e20[j]
        cond = ("%.4f 아래 마감 시" % min(L[j], e20[j])) if pulled else ("EMA20 %.4f 되돌림 대기" % e20[j])
    return dict(trend=tr1, item=oneplan.item(side, nm, "wait", cond=cond, win=WIN[tr1], tip=tip, hot=pulled), lines=[])
