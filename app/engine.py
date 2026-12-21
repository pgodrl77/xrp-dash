# -*- coding: utf-8 -*-
# 2026-12-17 사용자 "이익이 나오게 설정해봐, 계속 마이너스야" / "서로 말이 안 맞잖아, 모순되는데"
#   매매 계획을 엔진 하나로: 한 번에 한 포지션만, 1시간봉 마감 기준으로 규칙을 순서대로 훑는다.
#   · 20배 격리(청산 약 4.5%)에서 실제로 지켜지는 손절만: 손절폭은 진입가의 cap(4%) 이내 — 넘으면 4%로 당기고, 지정가 숏(F)은 그 신호를 버림
#   · 진입·손절·익절은 진입 때 한 번 정하고 바꾸지 않음. 포지션이 있는 동안 다른 신호(반대 방향 포함)는 보지 않음 → 롱·숏 숫자가 부딪히지 않음
#   · 백테스트(클라우드)와 대시보드가 이 파일의 run() 을 같이 씀 → 계산이 서로 다를 수 없음. 규칙 값·백테스트 숫자는 engine.json
#   규칙: E 48H 돌파 롱(1시간 종가가 직전 N봉 고점 위 → 다음 봉 시가) · A 4H 돌파 롱(4시간 종가가 직전 N봉 고점 위)
#         C 4H 교차 숏(4시간 EMA20 이 EMA50 아래로 교차 + 종가<EMA200) · F 1시간 숏(하락 추세 되돌림 뒤 재하락 마감 → 그 종가 지정가, V봉 유효)
import json, os, time
BASE = os.path.dirname(os.path.abspath(__file__))
H1, H4 = 3600000, 14400000
NAME = {"E": "48H 돌파", "A": "4H 돌파", "C": "4H 교차", "F": "1시간"}
_HK = {"h": None, "v": []}
_PK = {"m": None, "v": None}


def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o


def params():
    f = os.path.join(BASE, "engine.json")
    m = os.path.getmtime(f)
    if _PK["m"] != m:
        _PK["v"] = json.load(open(f, encoding="utf-8")); _PK["m"] = m
    return _PK["v"]


def prep(D):
    n = len(D)
    O = [b["o"] for b in D]; H = [b["h"] for b in D]; L = [b["l"] for b in D]; C = [b["c"] for b in D]; T = [b["ts"] for b in D]
    tr = [0.0] + [max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])) for i in range(1, n)]
    g = {}
    for i, b in enumerate(D):                          # UTC 4시간 묶음(1시간봉 4개가 다 있는 것만)
        k = b["ts"] // H4; r = g.get(k)
        if r is None:
            g[k] = [b["h"], b["l"], b["c"], 1, i]
        else:
            r[0] = max(r[0], b["h"]); r[1] = min(r[1], b["l"]); r[2] = b["c"]; r[3] += 1; r[4] = i
    ks = [k for k in sorted(g) if g[k][3] == 4]
    H4_ = [g[k][0] for k in ks]; L4_ = [g[k][1] for k in ks]; C4_ = [g[k][2] for k in ks]
    tr4 = [0.0] + [max(H4_[j] - L4_[j], abs(H4_[j] - C4_[j - 1]), abs(L4_[j] - C4_[j - 1])) for j in range(1, len(ks))]
    at4 = {}
    for j, k in enumerate(ks):
        at4[g[k][4]] = j                               # 그 4시간봉의 마지막 1시간봉 번호 → 4시간봉 번호
    last4 = [-1] * n; j = -1                           # 1시간봉 i 가 마감했을 때 이미 마감돼 있던 마지막 4시간봉 번호
    for i in range(n):
        if i in at4:
            j = at4[i]
        last4[i] = j
    return dict(n=n, O=O, H=H, L=L, C=C, T=T, atr=_ema(tr, 27), e20=_ema(C, 20), e50=_ema(C, 50), e200=_ema(C, 200),
                H4=H4_, L4=L4_, C4=C4_, atr4=_ema(tr4, 27) if ks else [], f20=_ema(C4_, 20) if ks else [], f50=_ema(C4_, 50) if ks else [],
                f200=_ema(C4_, 200) if ks else [], at4=at4, last4=last4, k4=ks)


def _sig(X, P, r, i):
    """봉 i 가 막 마감했을 때 규칙 r 의 시장가 신호가 났는가"""
    C = X["C"]; H = X["H"]
    if r == "E":
        N = P["E"]["N"]
        if not (i >= N and C[i] > max(H[i - N:i])):
            return False
        if P["E"].get("trend"):                        # 롱은 4시간 EMA200 위에서만(숏 C 의 '종가<EMA200' 과 짝)
            j = X["last4"][i]
            return j >= 0 and C[i] > X["f200"][j]
        return True
    j = X["at4"].get(i)
    if j is None:
        return False
    if r == "A":
        N = P["A"]["N"]
        return j >= N and X["C4"][j] > max(X["H4"][j - N:j])
    if r == "C":
        return j >= 1 and X["f20"][j] < X["f50"][j] and X["f20"][j - 1] >= X["f50"][j - 1] and X["C4"][j] < X["f200"][j]
    return False


def _sigF(X, P, i):
    """1시간 숏: 봉 i 마감이 신호면 지정가 주문(진입 = 그 종가)을 돌려줌"""
    s = P["F"]; C = X["C"]; H = X["H"]; L = X["L"]; e20 = X["e20"]
    look = s["look"]; N = s["brN"]; W = s["brW"]
    if i < N + W + 2:
        return None
    if not (e20[i] < X["e50"][i] and C[i] < X["e200"][i]):
        return None
    if not (max(H[i - look + 1:i + 1]) >= e20[i] and C[i] < L[i - 1] and C[i] < e20[i]):
        return None
    ok = False
    for m in range(i - W + 1, i + 1):
        if C[m] < min(L[m - N:m]):
            ok = True; break
    if not ok:
        return None
    en = C[i]; sl = max(H[i - look:i + 1]) * (1 + s["b"]); rp = (sl - en) / en
    if rp <= 0 or rp > P["cap"]:
        return None
    return dict(j=i, en=en, sl=sl, tp=en - s["k"] * (sl - en), until=X["T"][i] + (s["V"] + 1) * H1)


def _open(X, P, r, i, ep, e):
    """봉 i 마감 신호 r → 봉 e 시가 ep 에 진입. 손절은 cap 이내로 당김(익절은 원래 손절폭 기준 그대로)"""
    s = P[r]; cap = P["cap"]; T = X["T"]
    side = -1 if r == "C" else 1
    a = X["atr"][i] if r == "E" else X["atr4"][X["at4"][i]]
    R = s["slm"] * a
    sl = ep - side * R
    tp = ep - s["k"] * R if (r == "C" and s.get("k")) else None
    sl = max(sl, ep * (1 - cap)) if side == 1 else min(sl, ep * (1 + cap))
    return dict(rule=r, side=side, ep=ep, sl=sl, tp=tp, e=e, x=e + s["mb"] - 1, t_in=T[i] + H1, t_out=T[i] + (s["mb"] + 1) * H1)


def _hit(pos, hi, lo, i):
    if pos["side"] == 1:
        if lo <= pos["sl"]:
            return ("stop", pos["sl"])
        if pos["tp"] and i > pos["e"] and hi >= pos["tp"]:
            return ("tp", pos["tp"])
    else:
        if hi >= pos["sl"]:
            return ("stop", pos["sl"])
        if pos["tp"] and i > pos["e"] and lo <= pos["tp"]:
            return ("tp", pos["tp"])
    return None


def _close(trades, pos, how, px, t, fee):
    trades.append(dict(rule=pos["rule"], side=pos["side"], t_in=pos["t_in"], t_out=t, ep=pos["ep"], sl=pos["sl"], tp=pos["tp"], px=px, how=how,
                       ret=pos["side"] * (px - pos["ep"]) / pos["ep"] - fee))


def run(D, P, live=None, price=None, trace=None):
    """D: 마감된 1시간봉(오래된 것부터, dict ts·o·h·l·c). live: 진행 중 봉 또는 None.
    돌려줌: dict(st=flat|order|open|ended|fresh, pos, pend, how, trades, X). trace 에 목록을 주면 봉마다 상태를 적음(검증용)"""
    X = prep(D); n = X["n"]; O = X["O"]; H = X["H"]; L = X["L"]; C = X["C"]; T = X["T"]
    fee = P["fee"]; V = P["F"]["V"]
    trades = []; pos = None; pend = None; fresh = None
    start = P["start"] if n > P["start"] + 200 else max(300, n // 2)
    for i in range(start, n):
        if pos:
            r = _hit(pos, H[i], L[i], i)
            if r is None and i >= pos["x"]:
                r = ("time", C[i])
            if r:
                _close(trades, pos, r[0], r[1], T[i] + H1, fee); pos = None
            if trace is not None:
                trace.append((T[i], pos["rule"] if pos else "", round(pos["ep"], 6) if pos else 0))
            continue                                   # 청산 봉의 신호는 버림
        if pend:
            if H[i] >= pend["en"]:                     # 지정가 체결(체결 봉 손절 포함)
                pos = dict(rule="F", side=-1, ep=pend["en"], sl=pend["sl"], tp=pend["tp"], e=i, x=10 ** 9, t_in=T[i], t_out=None)
                pend = None
                if H[i] >= pos["sl"]:
                    _close(trades, pos, "stop", pos["sl"], T[i] + H1, fee); pos = None
                if trace is not None:
                    trace.append((T[i], pos["rule"] if pos else "", round(pos["ep"], 6) if pos else 0))
                continue
            if L[i] <= pend["tp"] or i >= pend["j"] + V:
                pend = None                            # 익절가에 먼저 닿아 취소 · 유효 시간 끝
        s = None
        for r_ in P["prio"]:
            if P[r_]["on"] and _sig(X, P, r_, i):
                s = r_; break
        if s:
            pend = None
            if i + 1 < n:
                pos = _open(X, P, s, i, O[i + 1], i + 1)
            elif live:
                pos = _open(X, P, s, i, live["o"], n)
            else:
                fresh = dict(rule=s, side=-1 if s == "C" else 1, t_in=T[i] + H1)
        elif pend is None and P["F"]["on"]:
            pend = _sigF(X, P, i)
        if trace is not None:
            trace.append((T[i], ("p%d" % T[pend["j"]]) if pend else "", round(pend["en"], 6) if pend else 0))
    out = dict(st="flat", pos=None, pend=None, how=None, trades=trades, X=X)
    hi = lo = None
    if live:
        hi = max(live["h"], price or live["h"]); lo = min(live["l"], price or live["l"])
    if pos:
        out.update(st="open", pos=pos)
        if live:
            r = _hit(pos, hi, lo, n)
            if r:
                out.update(st="ended", how=r[0])
    elif pend:
        out.update(st="order", pend=pend)
        if live:
            if hi >= pend["en"]:
                pos = dict(rule="F", side=-1, ep=pend["en"], sl=pend["sl"], tp=pend["tp"], e=n, x=10 ** 9, t_in=live["ts"], t_out=None)
                out.update(st="ended" if hi >= pend["sl"] else "open", pos=pos, pend=None, how="stop" if hi >= pend["sl"] else None)
            elif lo <= pend["tp"]:
                out.update(st="flat", pend=None)
    elif fresh:
        out.update(st="fresh", pos=fresh)
    return out


def _hist():
    h = time.strftime("%Y%m%d%H", time.gmtime())
    if _HK["h"] != h:
        try:
            _HK["v"] = [dict(ts=int(x["ts"]), o=float(x["o"]), h=float(x["h"]), l=float(x["l"]), c=float(x["c"]))
                        for x in json.load(open(os.path.join(BASE, "hist_1H.json"), encoding="utf-8"))[-7000:]]
        except Exception:
            pass
        _HK["h"] = h
    return _HK["v"]


def _bars(X):
    """마감된 1시간봉 = hist_1H.json 꼬리(매시 bt_hourly.py 가 이어 붙임) + OKX 최근 300봉(plan15._h1), 진행 중 봉은 따로"""
    import plan15
    b = plan15._h1(X)
    d = {x["ts"]: x for x in _hist()}
    for x in b:
        if x.get("done", True):
            d[x["ts"]] = dict(ts=x["ts"], o=x["o"], h=x["h"], l=x["l"], c=x["c"])
    live = ([x for x in b if not x.get("done", True)] or [None])[-1]
    return [d[k] for k in sorted(d)], live


def _tip(P, r):
    s = (P.get("stats") or {}).get(r) or {}
    return "%s · 백테스트 %s건 승률 %s%% · 건당 %+.2f%% · %s" % (s.get("rule", ""), s.get("n", "?"), s.get("win", "?"), s.get("ev", 0), s.get("years", ""))


def _late(P, p, price, now):
    """2026-12-20 사용자 "매매를 해서 수익이 나도록 해줘": 신호를 늦게 봤을 때 지금 들어가도 되는지 한마디(진행 중 줄의 작은 글씨).
    백테스트(2020-04~2026-12-20, 숏 C·F 234건): 진입 1~18시간 뒤 그때 가격으로 들어가도(같은 손절·익절, 손절까지 4% 이내일 때만)
    건당 +0.6~+1.1%, 2020-24·2025-26 둘 다 이익(12시간 늦게 106건 승률 42% +1.05%). 24시간 뒤는 +0.57%로 약해져 12시간까지만. 값은 engine.json late"""
    try:
        s = P.get("late") or {}
        if not s.get("on") or p["rule"] not in s.get("rules", []) or not price:
            return ""
        d = p["side"] * (price - p["sl"]) / price
        if d <= 0 or (p.get("tp") and p["side"] * (price - p["tp"]) >= 0):
            return ""
        hh = s.get("hours", 12)
        if (now - p["t_in"]) / H1 > hh:
            return " · 지금 진입 안 함(%d시간 지남)" % hh
        if d > P["cap"]:
            return " · 지금 진입 안 함(손절까지 %.1f%%)" % (100 * d)
        return " · 지금 진입 가능(손절까지 %.1f%%)" % (100 * d)
    except Exception:
        return ""


def items(X, price):
    """매매 계획 표(oneplan)에 넣을 줄 2개(롱·숏). engine.json 의 on 이 꺼져 있으면 None(예전 방식)"""
    import oneplan
    P = params()
    if not P.get("on"):
        return None
    S = P.get("stats") or {}
    win = lambda r: (S.get(r) or {}).get("win")
    f = lambda ms: time.strftime("%m/%d %H:%M", time.gmtime(ms / 1000))
    D, live = _bars(X)
    D = D[-6500:]; n = len(D)
    if n < 4000 or any(D[i]["ts"] - D[i - 1]["ts"] != H1 for i in range(n - 3500, n)):
        e = oneplan.item("long", "엔진", "wait", cond="데이터 점검 필요", tip="1시간봉 자료가 모자라거나 끊김(hist_1H.json)")
        return [e, dict(e, side="short")]
    v = run(D, P, live, price)
    Xp = v["X"]; rec = v["trades"][-10:]; rt = ""
    if rec:
        rt = " · 이 엔진 최근 %d건: %d승 %d패 합 %+.1f%%" % (len(rec), sum(1 for t in rec if t["ret"] > 0), sum(1 for t in rec if t["ret"] <= 0),
                                                   100 * sum(t["ret"] for t in rec))
    one = "한 번에 한 포지션 — 포지션이 있는 동안 다른 신호(반대 방향 포함)는 보지 않음(백테스트와 같은 순서)"
    out = []
    if v["st"] in ("open", "ended", "fresh"):
        p = v["pos"]; r = p["rule"]; side = "long" if p["side"] == 1 else "short"; other = "short" if side == "long" else "long"
        if v["st"] == "open":
            sub = "%s 진입" % f(p["t_in"]) + ((" · %s 청산" % f(p["t_out"])) if p.get("t_out") else "") + " · 숫자 고정"
            sub += _late(P, p, price, (live or {}).get("ts") or (D[-1]["ts"] + H1))
            out.append(oneplan.item(side, NAME[r], "open", p["ep"], p["sl"], p["tp"], win=win(r), sub=sub, tip=_tip(P, r) + rt))
        elif v["st"] == "ended":
            out.append(oneplan.item(side, NAME[r], "wait", cond=("손절" if v["how"] == "stop" else "익절") + " 닿음 · 종료", win=win(r), tip=_tip(P, r) + rt))
        else:
            out.append(oneplan.item(side, NAME[r], "wait", cond="신호 · 다음 봉 시가 진입", win=win(r), tip=_tip(P, r) + rt, hot=True))
        out.append(oneplan.item(other, "—", "wait", cond="진행 중 포지션 끝난 뒤", tip=one))
        return out
    N = P["E"]["N"]; lv = max(Xp["H"][n - N:n])           # 포지션 없음: 롱 = 48H 돌파 조건, 숏 = 걸린 지정가 또는 대기
    if P["E"].get("on"):
        out.append(oneplan.item("long", NAME["E"], "wait", cond="%.4f 위 마감 시" % lv, win=win("E"),
                                sub="1시간봉 마감 기준 · 다음 봉 시가 진입", tip=_tip(P, "E") + rt))
    else:   # 2026-12-19 사용자 "이건 삭제, 맞지가 않아"
        out.append(oneplan.item("long", "—", "wait", cond="롱 규칙 없음 (48H 돌파 끔)", tip=P["E"].get("off_why", "")))
    if v["st"] == "order":
        q = v["pend"]
        out.append(oneplan.item("short", NAME["F"], "order", q["en"], q["sl"], q["tp"], win=win("F"),
                                sub="지정가 · %s까지 유효 · 숫자 고정" % f(q["until"]), tip=_tip(P, "F") + rt))
    else:
        i = n - 1
        dn = Xp["e20"][i] < Xp["e50"][i] and Xp["C"][i] < Xp["e200"][i]
        out.append(oneplan.item("short", NAME["F"], "wait", cond="되돌림 뒤 재하락 마감 시" if dn else "1시간 하락 추세 대기", win=win("F"),
                                tip=_tip(P, "F") + " / " + _tip(P, "C") + rt))
    return out
