# -*- coding: utf-8 -*-
# 2026-12-07 사용자 "롱도 나와야 거래를 하지" → 4시간봉(UTC) 롱 두 가지(A 고점 돌파 · B 과매도), "4시간 숏은?" → C 하락 교차 숏.
#   규칙·백테스트 숫자는 htflong.json. 신호 봉 마감 → 다음 봉 시가 진입(시장가).
# 2026-12-07 (2차) 사용자 "가독성 있게, 한곳으로 몰아서 다시 만들어줘": 매매 계획 표(oneplan.py)에 줄을 넘기는 items() 를 만들면서
#   계산 순서를 백테스트(클라우드 htf.py sim · htfs.py simS)와 똑같이 맞춤.
#   ① 한 번에 한 거래 — 거래 중에 나온 신호와 청산 봉의 신호는 버리고 청산 다음 봉부터 다시 찾음(전에는 가장 최근 신호 봉 하나만 봤음)
#   ② 시간 청산은 진입 뒤 mb번째 봉의 종가 — 그 봉이 끝나기 전에는 진행 중(전에는 한 봉 일찍 끝난 것으로 표시)
#   ③ EMA200 예열 — OKX 300봉 앞에 hist_1H.json 을 4시간으로 묶은 봉을 붙임(전에는 300봉만으로 계산)
#   대기 중일 때는 "이번 4시간봉이 얼마 위/아래로 마감하면 신호"인지를 가격으로 계산해 보여 줌(_next_px).
import json, os, time
BASE = os.path.dirname(os.path.abspath(__file__))
H4 = 14400000
NAME = {"A": "4H 돌파", "B": "4H 과매도", "C": "4H 교차"}
_C = {"t": 0, "v": None}
_HK = {"d": None, "v": []}          # hist_1H.json → 4시간봉(하루 한 번 읽음)


def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o


def _hist4():
    """hist_1H.json 끝 6000봉(250일)을 UTC 4시간봉으로 묶음 — 1시간봉 4개가 다 있는 묶음만"""
    d = time.strftime("%Y%m%d", time.gmtime())
    if _HK["d"] != d:
        try:
            g = {}
            for x in json.load(open(os.path.join(BASE, "hist_1H.json"), encoding="utf-8"))[-6000:]:
                k = int(x["ts"]) // H4; r = g.get(k)
                if r is None:
                    g[k] = [k * H4, float(x["o"]), float(x["h"]), float(x["l"]), float(x["c"]), 1]
                else:
                    r[2] = max(r[2], float(x["h"])); r[3] = min(r[3], float(x["l"])); r[4] = float(x["c"]); r[5] += 1
            _HK["v"] = [dict(ts=r[0], o=r[1], h=r[2], l=r[3], c=r[4]) for r in (g[k] for k in sorted(g)) if r[5] == 4]
        except Exception:
            pass                     # 못 읽으면 전에 읽은 것(없으면 OKX 300봉만)으로
        _HK["d"] = d
    return _HK["v"]


def _ind(D, N):
    """지표 — 백테스트와 같은 식: ATR14·RSI14 는 EMA(span 27), 첫 봉 TR·변화량은 0"""
    C = [b["c"] for b in D]; H = [b["h"] for b in D]; L = [b["l"] for b in D]; n = len(C)
    tr = [0.0] + [max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])) for i in range(1, n)]
    d = [0.0] + [C[i] - C[i - 1] for i in range(1, n)]
    au = _ema([max(x, 0.0) for x in d], 27); ad = _ema([max(-x, 0.0) for x in d], 27)
    hh = [None] * n                  # 직전 N봉 고가의 최댓값(그 봉은 빼고)
    for i in range(N, n):
        hh[i] = max(H[i - N:i])
    return dict(O=[b["o"] for b in D], C=C, H=H, L=L, atr=_ema(tr, 27), rsi=[100 - 100 / (1 + a / max(b, 1e-12)) for a, b in zip(au, ad)],
                e20=_ema(C, 20), e50=_ema(C, 50), e200=_ema(C, 200), hh=hh, au=au[-1], ad=ad[-1], N=N)


def _bars(X, N=55):
    """(마감 봉, 진행 중 봉 또는 None, 지표) — 오래된 것부터. 1분에 한 번만 받고, 못 받으면 전에 받은 것을 씀"""
    if _C["v"] is not None and time.time() - _C["t"] < 60:
        return _C["v"]
    try:
        d = X.get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=4H&limit=300" % X.INST)["data"]
        v = [dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]), done=x[8] == "1") for x in reversed(d)]
        if len(v) < 100:
            raise ValueError("4시간봉 %d개" % len(v))
    except Exception:
        if _C["v"] is None:
            raise
        _C["t"] = time.time() - 30   # 30초 뒤 다시 시도
        return _C["v"]
    live = v[-1] if not v[-1]["done"] else None
    done = v[:-1] if live else v     # 진행 중일 수 있는 것은 마지막 봉뿐
    done = [b for b in _hist4() if b["ts"] < done[0]["ts"]] + done
    _C.update(t=time.time(), v=(done, live, _ind(done, N)))
    return _C["v"]


def _sim(key, s, D, I, live, price):
    """백테스트와 같은 순서로 마감 봉을 앞에서부터 훑어 지금 상태를 돌려준다.
    st: flat(대기) / open(진행 중) / ended(진행 중 봉에서 손절·익절에 닿음 — 이번 봉 마감 신호는 버림). last: 가장 최근에 끝난 거래"""
    O, C, H, L, atr = I["O"], I["C"], I["H"], I["L"], I["atr"]
    n = len(D); short = key == "C"; mb = int(s["mb"]); k = s.get("k"); slm = float(s["slm"])
    if key == "A":
        hh = I["hh"]; sig = lambda i: C[i] > hh[i]
    elif key == "B":
        r = I["rsi"]; th = s["th"]; sig = lambda i: r[i] < th
    else:
        e20, e50, e200 = I["e20"], I["e50"], I["e200"]; sig = lambda i: e20[i] < e50[i] and e20[i - 1] >= e50[i - 1] and C[i] < e200[i]
    i = min(300, max(I["N"] + 5, n // 3)); last = None
    while i < n:
        if not sig(i):
            i += 1; continue
        if i + 1 < n:
            ep = O[i + 1]
        elif live:
            ep = live["o"]
        else:
            break                    # 신호 봉이 막 마감, 다음 봉이 아직 없음
        sl = ep + slm * atr[i] if short else ep - slm * atr[i]
        tp = (ep - k * (sl - ep) if short else ep + k * (ep - sl)) if k else None
        tr = dict(sig=i, ep=ep, sl=sl, tp=tp, t_in=D[i]["ts"] + H4, t_out=D[i]["ts"] + (mb + 1) * H4)
        out = None
        for m in range(i + 1, min(n, i + 1 + mb)):
            if (H[m] >= sl) if short else (L[m] <= sl):
                out = ("stop", m); break
            if tp and m > i + 1 and ((L[m] <= tp) if short else (H[m] >= tp)):
                out = ("tp", m); break
        if out is None and i + mb < n:
            out = ("time", i + mb)   # mb번째 봉까지 마감 → 그 종가에 시간 청산
        if out is None:              # 진행 중 — 진행 중 봉에서 손절·익절에 닿았는지
            if live:
                hi = max(live["h"], price or live["h"]); lo = min(live["l"], price or live["l"])
                if (hi >= sl) if short else (lo <= sl):
                    return dict(st="ended", how="stop", tr=tr, last=last)
                if tp and n > i + 1 and ((lo <= tp) if short else (hi >= tp)):
                    return dict(st="ended", how="tp", tr=tr, last=last)
            return dict(st="open", tr=tr, last=last)
        tr.update(how=out[0], m=out[1])
        last = tr; i = out[1] + 1    # 청산 봉의 신호도 버리고 그다음 봉부터
    return dict(st="flat", last=last)


def _next_px(key, s, I, n):
    """이번(진행 중) 4시간봉이 이 값 위(A)/아래(B·C)로 마감하면 신호. 이번 봉에서는 나올 수 없으면 None"""
    i = n - 1
    if key == "A":
        return max(I["H"][n - I["N"]:n])
    if key == "B":                   # RSI(마감) < th  ⇔  종가 < 이 값
        k = 2.0 / 28; q = s["th"] / (100.0 - s["th"]); x = I["au"] - q * I["ad"]
        return I["C"][i] - (1 - k) / k * x * ((1 / q) if x >= 0 else 1.0)
    e20, e50, e200 = I["e20"][i], I["e50"][i], I["e200"][i]
    if e20 < e50:
        return None                  # 이미 아래 — 위로 올라갔다가 다시 내려와야 새 교차
    k20, k50 = 2.0 / 21, 2.0 / 51    # EMA20 < EMA50 로 마감 ⇔ 종가 < (EMA50·(1-k50) - EMA20·(1-k20)) / (k20-k50), 그리고 종가 < EMA200
    return min((e50 * (1 - k50) - e20 * (1 - k20)) / (k20 - k50), e200)


def items(X, price):
    """매매 계획 표(oneplan.py)에 넣을 줄(돌파 롱 · 과매도 롱 · 교차 숏)과 차트 선"""
    import oneplan
    P = json.load(open(os.path.join(BASE, "htflong.json"), encoding="utf-8"))
    keys = [k for k in ("A", "B", "C") if P.get(k)]
    side = lambda k: "short" if k == "C" else "long"
    D, live, I = _bars(X, int((P.get("A") or {}).get("N", 55)))
    n = len(D)
    if n < 260:
        return [oneplan.item(side(k), NAME[k], "none", cond="데이터 준비 중", win=P[k].get("win")) for k in keys], []
    f = lambda ms: time.strftime("%m/%d %H:%M", time.gmtime(ms / 1000))
    UP, DN, TPC, SLC = "#1fb57f", "#e5534b", "#3fb950", "#f0883e"
    i = n - 1; out = []; lines = []
    for key in keys:
        s = P[key]; sd = side(key); sg = -1 if sd == "short" else 1; win = s.get("win")
        tip = "%s · 백테스트 %s건 승률 %s%% · 건당 %+.2f%% · %s" % (s.get("rule", ""), s.get("n"), win, s.get("ev", 0), s.get("test", ""))
        v = _sim(key, s, D, I, live, price)
        t = v.get("tr")
        if v["st"] == "open":
            sub = "%s 진입 · %s 청산" % (f(t["t_in"]), f(t["t_out"]))
            out.append(oneplan.item(sd, NAME[key], "open", t["ep"], t["sl"], t["tp"], win=win, sub=sub, tip=tip))
            nm = NAME[key] + (" 숏" if sd == "short" else " 롱")
            lines += [dict(px=round(t["ep"], 4), c=DN if sd == "short" else UP, dash=[4, 3], t="%s 진입 %.4f" % (nm, t["ep"]), fit=0),
                      dict(px=round(t["sl"], 4), c=SLC, dash=[2, 2], t="%s 손절 %.4f" % (nm, t["sl"]), fit=0)]
            if t["tp"]:
                lines.append(dict(px=round(t["tp"], 4), c=TPC, dash=[4, 3], t="%s 익절 %.4f" % (nm, t["tp"]), fit=0))
            continue
        if v["st"] == "ended":
            how = "손절" if v["how"] == "stop" else "익절"
            out.append(oneplan.item(sd, NAME[key], "done", cond="%s · 종료" % how, win=win,
                                    sub="%.4f 진입 → %s %.4f" % (t["ep"], how, t["sl"] if v["how"] == "stop" else t["tp"]), tip=tip))
            continue
        px = _next_px(key, s, I, n); hot = False
        far = px is not None and (px <= 0 or (price and abs(px / price - 1) > 0.4))
        if key == "A":
            cond = "%.4f 위 마감 시" % px; hot = bool(price and price > px)
            tip += " · 지금: 직전 %d봉 고점 %.4f · ATR %.4f" % (I["N"], px, I["atr"][i])
        elif key == "B":
            k = 2.0 / 28; d = (price - I["C"][i]) if price else 0.0
            au = max(d, 0.0) * k + I["au"] * (1 - k); ad = max(-d, 0.0) * k + I["ad"] * (1 - k)
            rl = 100 - 100 / (1 + au / max(ad, 1e-12))
            cond = ("RSI %.0f → %d 아래 대기" % (rl, s["th"])) if far else ("%.4f 아래 마감 시" % px)
            hot = rl < s["th"]
            tip += " · 지금: RSI %.1f(직전 마감 %.1f) · ATR %.4f" % (rl, I["rsi"][i], I["atr"][i])
        else:
            cond = "새 하락 교차 대기" if px is None else ("하락 교차 대기" if far else "%.4f 아래 마감 시" % px)
            hot = bool(px is not None and not far and price and price < px)
            tip += " · 지금: EMA20 %.4f · EMA50 %.4f · EMA200 %.4f · ATR %.4f" % (I["e20"][i], I["e50"][i], I["e200"][i], I["atr"][i])
        sub = ""
        ls = v.get("last")
        if ls and ls["m"] >= n - 2:  # 방금(두 봉 안) 끝난 거래
            xp = {"stop": ls["sl"], "tp": ls["tp"], "time": I["C"][ls["m"]]}[ls["how"]]
            sub = "직전 %.4f 진입 → %s %+.1f%%" % (ls["ep"], {"stop": "손절", "tp": "익절", "time": "시간 청산"}[ls["how"]], sg * (xp / ls["ep"] - 1) * 100)
        out.append(oneplan.item(sd, NAME[key], "wait", cond=cond, win=win, sub=sub, tip=tip, hot=hot))
    return out, lines


def view(X, price, row):
    """예전 방식 칸(html) — 표(oneplan.py)를 못 만들 때만 쓰임. 숫자는 items() 와 같음"""
    UP, DN, TPC, SLC, MUT = "#1fb57f", "#e5534b", "#3fb950", "#f0883e", "#8a94a3"
    try:
        its, lines = items(X, price)
    except Exception as e:
        return '<div class="mut">4시간 자리 오류: %s</div>' % e, []
    h = '<div style="margin-top:8px;border-top:1px solid #30363d;padding-top:6px">'
    for it in its:
        col = UP if it["side"] == "long" else DN
        h += '<div class="row"><span><b style="color:%s">%s %s</b></span><span class="mut">승률 %s%%</span></div>' % (col, it["name"], "롱" if it["side"] == "long" else "숏", it["win"])
        if it["en"] is not None:
            h += row("진입", "<b>%.4f</b>" % it["en"], col) + row("손절", "%.4f" % it["sl"], SLC) + row("익절", ("%.4f" % it["tp"]) if it["tp"] else "없음", TPC)
        else:
            h += row('<span class="mut">대기</span>', '<span class="mut">%s</span>' % it["cond"], MUT)
        if it["sub"]:
            h += row("", '<span class="mut">%s</span>' % it["sub"], MUT)
    return h + "</div>", lines
