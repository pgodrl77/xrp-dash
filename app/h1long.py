# -*- coding: utf-8 -*-
# 2026-12-09 사용자 "그래 항상 수익이 나도록 설정해줘, 백테스트해서" / "가만히 있으면 아무런 결과가 없어"
#   1시간봉 롱 두 가지(h1long.json D·E). 신호 봉 마감 → 다음 봉 시가 매수. 계산 순서는 백테스트(클라우드 lgrid.py)와 같게:
#   한 번에 한 거래, 청산 봉의 신호는 버림, 시간 청산은 진입 뒤 mb번째 봉 종가, 같은 봉이면 손절 먼저.
#   1시간봉 = hist_1H.json 꼬리 + OKX 최근 300봉(plan15._h1), 4시간 추세 = 그 1시간봉을 UTC 4시간으로 묶은 슈퍼트렌드(14,3).
import json, os, time
BASE = os.path.dirname(os.path.abspath(__file__))
H1, H4 = 3600000, 14400000
NAME = {"D": "1H 전환", "E": "48H 돌파"}
_HK = {"h": None, "v": []}


def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o


def _st(H, L, C, n=14, m=3.0):
    """슈퍼트렌드 추세(1/-1) 목록 — xrp_alert.supertrend 와 같은 식"""
    t = []; a = None; up = dn = None; tt = 1
    for i in range(len(C)):
        tr = (H[i] - L[i]) if i == 0 else max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1]))
        a = tr if a is None else (a * (n - 1) + tr) / n
        hl = (H[i] + L[i]) / 2; bu, bd = hl - m * a, hl + m * a
        if i:
            up = max(bu, up) if C[i - 1] > up else bu
            dn = min(bd, dn) if C[i - 1] < dn else bd
            if tt == -1 and C[i] > dn: tt = 1
            elif tt == 1 and C[i] < up: tt = -1
        else:
            up, dn = bu, bd
        t.append(tt)
    return t


def _hist():
    h = time.strftime("%Y%m%d%H", time.gmtime())
    if _HK["h"] != h:
        try:
            _HK["v"] = [dict(ts=int(x["ts"]), o=float(x["o"]), h=float(x["h"]), l=float(x["l"]), c=float(x["c"]))
                        for x in json.load(open(os.path.join(BASE, "hist_1H.json"), encoding="utf-8"))[-3000:]]
        except Exception:
            pass
        _HK["h"] = h
    return _HK["v"]


def _bars(X):
    import plan15
    b = plan15._h1(X)
    d = {x["ts"]: x for x in _hist()}
    for x in b:
        if x.get("done", True):
            d[x["ts"]] = dict(ts=x["ts"], o=x["o"], h=x["h"], l=x["l"], c=x["c"])
    live = ([x for x in b if not x.get("done", True)] or [None])[-1]
    D = [d[k] for k in sorted(d)]
    return D, live


def _ind(D):
    C = [b["c"] for b in D]; H = [b["h"] for b in D]; L = [b["l"] for b in D]; n = len(C)
    tr = [0.0] + [max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])) for i in range(1, n)]
    t1 = _st(H, L, C)
    g = {}
    for b in D:                                       # UTC 4시간 묶음(1시간봉 4개가 다 있는 것만)
        k = b["ts"] // H4; r = g.get(k)
        if r is None: g[k] = [b["h"], b["l"], b["c"], 1]
        else: r[0] = max(r[0], b["h"]); r[1] = min(r[1], b["l"]); r[2] = b["c"]; r[3] += 1
    ks = [k for k in sorted(g) if g[k][3] == 4]
    t4 = _st([g[k][0] for k in ks], [g[k][1] for k in ks], [g[k][2] for k in ks])
    end4 = [k * H4 + H4 for k in ks]
    import bisect
    s4 = []
    for b in D:                                       # 1시간봉 마감 시각에 마감돼 있던 마지막 4시간봉의 추세
        j = bisect.bisect_right(end4, b["ts"] + H1) - 1
        s4.append(t4[j] if j >= 0 else 0)
    return dict(O=[b["o"] for b in D], C=C, H=H, L=L, atr=_ema(tr, 27), t1=t1, s4=s4)


def _sim(key, s, D, I, live, price):
    O, C, H, L, atr = I["O"], I["C"], I["H"], I["L"], I["atr"]
    n = len(D); mb = int(s["mb"]); k = s.get("k"); slm = float(s["slm"])
    if key == "D":
        t1, s4 = I["t1"], I["s4"]; sig = lambda i: t1[i] == 1 and t1[i - 1] == -1 and s4[i] == 1
    else:
        N = int(s["N"]); sig = lambda i: C[i] > max(H[i - N:i])
    i = 300; last = None
    while i < n:
        if not sig(i):
            i += 1; continue
        if i + 1 < n: ep = O[i + 1]
        elif live: ep = live["o"]
        else: break
        sl = ep - slm * atr[i]; tp = ep + k * (ep - sl) if k else None
        tr = dict(ep=ep, sl=sl, tp=tp, t_in=D[i]["ts"] + H1, t_out=D[i]["ts"] + (mb + 1) * H1)
        out = None
        for m in range(i + 1, min(n, i + 1 + mb)):
            if L[m] <= sl: out = ("stop", m); break
            if tp and m > i + 1 and H[m] >= tp: out = ("tp", m); break
        if out is None and i + mb < n: out = ("time", i + mb)
        if out is None:
            if live:
                lo = min(live["l"], price or live["l"]); hi = max(live["h"], price or live["h"])
                if lo <= sl: return dict(st="ended", how="stop", tr=tr)
                if tp and n > i + 1 and hi >= tp: return dict(st="ended", how="tp", tr=tr)
            return dict(st="open", tr=tr)
        tr.update(how=out[0], m=out[1]); last = tr; i = out[1] + 1
    return dict(st="flat", last=last)


def items(X, price):
    import oneplan
    P = json.load(open(os.path.join(BASE, "h1long.json"), encoding="utf-8"))
    D, live = _bars(X)
    if len(D) < 600:
        return [oneplan.item("long", NAME[k], "none", cond="데이터 준비 중", win=P[k]["win"]) for k in ("D", "E")], []
    I = _ind(D); n = len(D); i = n - 1
    f = lambda ms: time.strftime("%m/%d %H:%M", time.gmtime(ms / 1000))
    out, lines = [], []
    for key in ("D", "E"):
        s = P[key]; win = s["win"]
        tip = "%s · 백테스트 %s건 승률 %s%% · 건당 %+.2f%% · %s · %s" % (s["rule"], s["n"], win, s["ev"], s["test"], s["years"])
        v = _sim(key, s, D, I, live, price); t = v.get("tr")
        if v["st"] == "open":
            out.append(oneplan.item("long", NAME[key], "open", t["ep"], t["sl"], t["tp"], win=win,
                                    sub="%s 진입 · %s 청산" % (f(t["t_in"]), f(t["t_out"])), tip=tip))
            lines += [dict(px=round(t["ep"], 4), c="#1fb57f", dash=[4, 3], t="%s 롱 진입 %.4f" % (NAME[key], t["ep"]), fit=0),
                      dict(px=round(t["sl"], 4), c="#f0883e", dash=[2, 2], t="%s 롱 손절 %.4f" % (NAME[key], t["sl"]), fit=0)]
            if t["tp"]:
                lines.append(dict(px=round(t["tp"], 4), c="#3fb950", dash=[4, 3], t="%s 롱 익절 %.4f" % (NAME[key], t["tp"]), fit=0))
            continue
        if v["st"] == "ended":
            out.append(oneplan.item("long", NAME[key], "done", cond=("손절" if v["how"] == "stop" else "익절") + " · 종료", win=win, tip=tip))
            continue
        if key == "D":
            if I["s4"][i] != 1:
                cond = "4H ▲ 대기"
            elif I["t1"][i] == 1:
                cond = "1H ▼ 뒤 다시 ▲ 대기"
            else:
                cond = "1H ▲ 전환 마감 시"
        else:
            px = max(I["H"][n - int(s["N"]):n]); cond = "%.4f 위 마감 시" % px
        sub = ""
        ls = v.get("last")
        if ls and ls["m"] >= n - 3:
            xp = {"stop": ls["sl"], "tp": ls["tp"], "time": I["C"][ls["m"]]}[ls["how"]]
            sub = "직전 %.4f 진입 → %s %+.1f%%" % (ls["ep"], {"stop": "손절", "tp": "익절", "time": "시간 청산"}[ls["how"]], (xp / ls["ep"] - 1) * 100)
        out.append(oneplan.item("long", NAME[key], "wait", cond=cond, win=win, sub=sub, tip=tip))
    return out, lines
