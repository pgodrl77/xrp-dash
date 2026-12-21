# 2026-12-07 사용자 "수익나도록 설정해봐"
#   15분봉·1시간봉 「하락 추세 숏(꺾임 확인)」 자리. 규칙·백테스트 숫자는 trendsig_params.json.
#   미래를 모르는 방식의 백테스트에서 이익이 난 설정만 표시한다. 되돌림 지정가(12/04 방식)와 롱은 이익이 나지 않아 자리를 내지 않는다.
#   신호 = 추세 하락 + 최근 look봉 고가가 EMA20 이상으로 되돌린 뒤 종가가 직전 봉 저가·EMA20 아래로 마감.
#   15분봉 칸은 15분·1시간·4시간 추세가 모두 하락일 때만, 1시간봉 칸은 최근 6봉 안에 직전 24봉 저가 아래 마감(돌파)이 있었을 때만.
import bisect, json, os, time
BASE = os.path.dirname(os.path.abspath(__file__))
_HK = {"h": None, "v": []}                       # hist_1H.json 꼬리(EMA 예열용, 시간당 한 번 읽음)
_M15 = {"t": 0, "d": {}, "paged": False, "pt": 0}  # 15분봉(ts → 봉). 최신 300개는 30초마다, 옛 봉은 시작할 때 한 번
H1, H4 = 3600000, 14400000
# 2026-12-14 _tmp/bt_reentry.py (15분봉 2025-08-29~2026-11-29, 한 번에 한 거래, 수수료 0.07%):
#   전체 293건 승률 40% 건당 +0.17R · 직전 거래 익절 뒤 다시 걸린 되돌림 숏 117건 승률 38% 건당 +0.16R
RE_WIN = 38
RE_TIP = " · 익절 후 되돌림 숏 백테스트(2025-08~2026-11): 117건 승률 38% 건당 +0.16R"


def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o


def _states(C):
    """EMA20·50·200 추세: -1 하락, 1 상승, 0 엇갈림 (봉마다)"""
    e20, e50, e200 = _ema(C, 20), _ema(C, 50), _ema(C, 200)
    return [(-1 if (e20[i] < e50[i] and C[i] < e200[i]) else (1 if (e20[i] > e50[i] and C[i] > e200[i]) else 0)) for i in range(len(C))], e20


def _hist1h():
    h = time.strftime("%Y%m%d%H", time.gmtime())
    if _HK["h"] != h:
        try:
            d = json.load(open(os.path.join(BASE, "hist_1H.json"), encoding="utf-8"))
            _HK["v"] = [dict(ts=int(x["ts"]), h=float(x["h"]), l=float(x["l"]), c=float(x["c"])) for x in d[-1500:]]
        except Exception:
            pass
        _HK["h"] = h
    return _HK["v"]


def _row15(x, done=None):
    return dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]), done=(x[8] == "1") if done is None else done)


def _bars15(X):
    now = time.time()
    d = _M15["d"]
    if now - _M15["t"] >= 30 or not d:
        r = X.get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=15m&limit=300" % X.INST)["data"]
        for x in r:
            d[int(x[0])] = _row15(x)
        _M15["t"] = now
        if not _M15["paged"] and now >= _M15["pt"]:   # EMA200 예열용 옛 봉(100개씩) — 처음 한 번만
            try:
                for _ in range(8):
                    if len(d) >= 1000:
                        break
                    r = X.get("https://www.okx.com/api/v5/market/history-candles?instId=%s&bar=15m&after=%d&limit=100" % (X.INST, min(d)))["data"]
                    if not r:
                        break
                    for x in r:
                        d[int(x[0])] = _row15(x, True)
                _M15["paged"] = len(d) >= 700
            except Exception:
                pass
            if not _M15["paged"]:
                _M15["pt"] = now + 300
        if len(d) > 1700:
            for k in sorted(d)[:-1500]:
                del d[k]
    return [d[k] for k in sorted(d)]


def _ctx1h(B1):
    """1시간 마감 봉들로 1시간·4시간 추세 시계열을 만든다. (마감 시각 목록, 상태 목록) 두 쌍"""
    C1 = [b["c"] for b in B1]
    s1, _ = _states(C1)
    end1 = [b["ts"] + H1 for b in B1]
    end4 = []; c4 = []
    for b in B1:                       # UTC 4시간 묶음: 마지막 1시간봉(…+3h)이 있는 묶음만 마감으로 침
        if (b["ts"] // H1) % 4 == 3:
            end4.append(b["ts"] + H1); c4.append(b["c"])
    s4 = _states(c4)[0] if len(c4) >= 2 else []
    return end1, s1, end4, s4


def _at(ends, states, tc, warm):
    k = bisect.bisect_right(ends, tc) - 1
    return states[k] if k >= warm else 0


def _stline(H, L, C, n=14, m=3.0):
    """슈퍼트렌드(14,3) 추세(1/-1)와 선 가격 — xrp_alert.supertrend 와 같은 식"""
    t = []; ln = []; a = None; up = dn = None; tt = 1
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
        t.append(tt); ln.append(up if tt == 1 else dn)
    return t, ln


def core(Bc, live, price, s, tfms, B1=None):
    """Bc: 이 칸 시간대의 마감 봉(오래된 것부터). live: 진행 중 봉 또는 None. s: 규칙 값. B1: 1시간 마감 봉(15분봉 칸의 1시간·4시간 추세용).
    돌려주는 dict 의 st: none(자리 없음) / watch(신호 대기) / wait·filled(신호, 진입 자리 표시) / stopped / tp / cancel"""
    n = len(Bc)
    C = [b["c"] for b in Bc]; Hh = [b["h"] for b in Bc]; L = [b["l"] for b in Bc]
    st_tf, e20 = _states(C)
    V, look, b, k = int(s["V"]), int(s["look"]), float(s["b"]), float(s["k"])
    cap, rmin = float(s["cap"]), float(s.get("rmin", 0))
    al = s.get("align", ["tf"]); br = s.get("br")
    ctx = _ctx1h(B1) if (B1 and ("1H" in al or "4h" in al)) else None

    def aligned(j):
        if "tf" in al and st_tf[j] != -1:
            return False
        if ctx:
            tc = Bc[j]["ts"] + tfms
            if "1H" in al and _at(ctx[0], ctx[1], tc, 200) != -1:
                return False
            if "4h" in al and _at(ctx[2], ctx[3], tc, 200) != -1:
                return False
        if br:
            N, W = int(br[0]), int(br[1]); ok = False
            for m in range(max(N, j - W + 1), j + 1):
                if C[m] < min(L[m - N:m]):
                    ok = True; break
            if not ok:
                return False
        return True

    i = n - 1
    out = dict(st="none", e20=e20[i], al=aligned(i))
    off = s.get("entry_off")                       # 2026-12-11: 진입 = 15분 슈퍼트렌드(14,3) 선 × (1 - off), 그 선이 하락일 때만
    if off is not None:
        stt, stl = _stline(Hh, L, C)
    for j in range(n - 1, n - V - 1, -1):          # 신호 봉 j 의 주문은 그 뒤 V봉 동안 유효
        if j < max(look + 1, 210):
            break
        if not (max(Hh[j - look + 1:j + 1]) >= e20[j] and C[j] < L[j - 1] and C[j] < e20[j]):
            continue
        sl = max(Hh[j - look:j + 1]) * (1 + b); en = C[j]
        if off is not None:
            if stt[j] != -1:
                continue
            en = stl[j] * (1 - float(off))
            if sl <= en:
                continue
        rp = (sl - en) / en
        if rp <= rmin or rp > cap:
            continue
        if not aligned(j):
            continue
        tp = en - k * (sl - en)
        st = "wait"; fill = None
        seq = [(Hh[m], L[m]) for m in range(j + 1, n)]
        if live:
            seq.append((max(live["h"], price), min(live["l"], price)))
        elif price:
            seq.append((price, price))
        follow = off is not None and s.get("entry_follow")
        for q, (hi, lo) in enumerate(seq):
            if fill is None:
                if follow:                         # 2026-12-11: 진입가가 직전 마감 봉의 15분선 -off 를 따라감
                    m1 = min(j + q, n - 1)
                    en = stl[m1] * (1 - float(off)); tp = en - k * (sl - en)
                    if sl <= en or not (rmin < (sl - en) / en <= cap):
                        st = "cancel"; break
                if hi >= en:
                    fill = q
                elif lo <= tp:
                    st = "cancel"; break
            if fill is not None:
                if hi >= sl:
                    st = "stopped"; break
                if q > fill and lo <= tp:
                    st = "tp"; break
                st = "filled"
        out.update(st=st, en=en, sl=sl, tp=tp, sig_ts=Bc[j]["ts"], until=Bc[j]["ts"] + (V + 1) * tfms)
        return out
    if out["al"]:                                   # 신호 없음 + 조건은 맞음: 다음 신호 조건 미리보기
        hi = max(Hh[i], live["h"] if live else Hh[i], price or Hh[i])
        out.update(st="watch", pulled=hi >= e20[i], trig=min(L[i], e20[i]))
    return out


def _load(X, tf):
    """(마감 봉, 진행 중 봉, 1시간 마감 봉) — 1시간 봉은 hist_1H.json 꼬리로 앞을 채움"""
    try:
        import plan15
        b1 = plan15._h1(X)
    except Exception:
        b1 = X.candles("1H")
    d1 = [b for b in b1 if b and b.get("done", True)]
    l1 = ([b for b in b1 if b and not b.get("done", True)] or [None])[-1]
    if len(d1) < 60:
        return None
    B1 = [b for b in _hist1h() if b["ts"] < d1[0]["ts"]] + d1
    if tf == "1H":
        return B1, l1, B1
    b15 = _bars15(X)
    d15 = [b for b in b15 if b["done"]]
    l15 = ([b for b in b15 if not b["done"]] or [None])[-1]
    return d15, l15, B1


def view(X, price, row, tf):
    MUT, DN, TPC, SLC = "#8a94a3", "#e5534b", "#3fb950", "#f0883e"
    name = {"15m": "15분봉", "1H": "1시간봉"}[tf]
    try:
        s = json.load(open(os.path.join(BASE, "trendsig_params.json"), encoding="utf-8"))[tf]
    except Exception:
        return "", []
    html = '<div style="margin-top:8px;border-top:1px solid #30363d;padding-top:6px">'
    lines = []
    ld = _load(X, tf)
    need = 560 if tf == "15m" else 260
    if not ld or len(ld[0]) < need or len(ld[2]) < 1000:
        return html + row("<b>%s 숏</b>" % name, '<span class="mut">데이터 준비 중</span>', MUT) + "</div>", lines
    Bc, live, B1 = ld
    v = core(Bc, live, price, s, 900000 if tf == "15m" else H1, B1)
    st = v["st"]
    if st == "none":
        why = "하락 정렬 아님" if tf == "15m" else "하락 돌파 아님"
        return html + row("<b>%s 숏</b>" % name, '<span class="mut">%s · 자리 없음</span>' % why, MUT) + "</div>", lines
    html += '<div class="row"><span><b style="color:%s">하락 추세 숏</b></span><span class="mut">%s</span></div>' % (DN, name)
    if st == "watch":
        if v["pulled"]:
            html += row('<span class="mut">대기</span>', '<span class="mut">이번 봉 %.4f 아래 마감 시 신호</span>' % v["trig"], MUT)
        else:
            html += row('<span class="mut">대기</span>', '<span class="mut">EMA20 %.4f 되돌림 대기</span>' % v["e20"], MUT)
        return html + "</div>", lines
    if st in ("stopped", "tp", "cancel"):
        msg = {"stopped": "손절가 닿음 · 종료", "tp": "익절가 도달 · 종료", "cancel": "익절가 먼저 닿음 · 취소"}[st]
        return html + row("상태", '<span class="mut">%s</span>' % msg, MUT) + "</div>", lines
    en, sl, tp = v["en"], v["sl"], v["tp"]
    html += row("진입", "<b>%.4f</b>" % en, DN)
    html += row("손절", "%.4f" % sl, SLC)
    html += row("익절", "%.4f" % tp, TPC)
    html += row('<span class="mut">확률</span>', '<span class="mut">승률 %d%% · 최근 1년 %d%%</span>' % (s["win"], s["win_1y"]), MUT)
    html += row('<span class="mut">본전</span>', '<span class="mut">승률 %d%%</span>' % s["be"], MUT)
    html += row('<span class="mut">취소</span>', '<span class="mut">%s UTC까지 미체결 시</span>' % time.strftime("%H:%M", time.gmtime(v["until"] / 1000)), MUT)
    html += "</div>"
    t = "15분 숏" if tf == "15m" else "1시간 숏"
    lines += [dict(px=round(en, 4), c=DN, dash=[4, 3], t="%s 진입 %.4f" % (t, en), fit=0),
              dict(px=round(sl, 4), c=SLC, dash=[2, 2], t="%s 손절 %.4f" % (t, sl), fit=0),
              dict(px=round(tp, 4), c=TPC, dash=[4, 3], t="%s 익절 %.4f" % (t, tp), fit=0)]
    return html, lines


def item(X, price, tf):
    """2026-12-07 사용자 "가독성 있게, 한곳으로 몰아서 다시 만들어줘": 매매 계획 표(oneplan.py) 한 줄과 차트 선. 계산은 view() 와 같음(core)"""
    import oneplan
    nm = {"15m": "15분", "1H": "1시간"}[tf]
    s = json.load(open(os.path.join(BASE, "trendsig_params.json"), encoding="utf-8"))[tf]
    win = s.get("win")
    tip = "%s · 승률 %s%% · 최근 1년 %s%% · 본전 승률 %s%%" % (s.get("rule", ""), win, s.get("win_1y"), s.get("be"))
    ld = _load(X, tf)
    need = 560 if tf == "15m" else 260
    if not ld or len(ld[0]) < need or len(ld[2]) < 1000:
        return oneplan.item("short", nm, "none", cond="데이터 준비 중", win=win, tip=tip), []
    Bc, live, B1 = ld
    if s.get("pre"):                               # 2026-12-11: 미리 거는 지정가(15분선 -0.5%)
        v = pre_core(Bc, live, price, s, 900000 if tf == "15m" else H1, B1)
        t = "15분 숏" if tf == "15m" else "1시간 숏"
        if v["st"] == "none":
            return oneplan.item("short", nm, "none", cond="하락 정렬 아님", win=win, tip=tip), []
        en, sl, tp = v["en"], v["sl"], v["tp"]
        arm = v.get("arm")
        if v["st"] == "filled":
            tr = ("손절 따라 내리는 중 (최저가+1R)" if v.get("moved") else "%.4f 닿으면 손절 따라 내림" % arm) if arm else ""
            it = oneplan.item("short", nm + " 되돌림", "open", en, sl, tp, win=win, sub="%s 체결%s · 익절·청산 뒤 되돌림 숏 다시 표시" % (time.strftime("%m/%d %H:%M", time.gmtime(v["t_in"] / 1000)), (" · " + tr) if tr else ""), tip=tip + RE_TIP)
        else:
            nx = (int(time.time() * 1000) // 900000 + 1) * 900000
            tr = (" · %.4f 닿으면 손절 따라 내림" % arm) if arm else ""
            again = v.get("last") == "win"         # 2026-12-14 사용자 "익절 후 되돌림 숏도 보여줘"
            it = oneplan.item("short", nm + (" 익절 후 되돌림" if again else " 되돌림"), "order", en, sl, tp, win=RE_WIN if again else win,
                              sub="%s미리 걸기 · %s까지 유효%s" % ("익절 후 다시 · " if again else "", time.strftime("%H:%M", time.gmtime(nx / 1000)), tr), tip=tip + RE_TIP)
        ln = [dict(px=round(en, 4), c="#e5534b", dash=[4, 3], t="%s 진입 %.4f" % (t, en), fit=0),
              dict(px=round(sl, 4), c="#f0883e", dash=[2, 2], t="%s 손절 %.4f" % (t, sl), fit=0)]
        if tp is not None:
            ln.append(dict(px=round(tp, 4), c="#3fb950", dash=[4, 3], t="%s 익절 %.4f" % (t, tp), fit=0))
        if arm and not v.get("moved"):
            ln.append(dict(px=round(arm, 4), c="#3fb950", dash=[1, 3], t="%s 손절 따라가기 시작 %.4f" % (t, arm), fit=0))
        return it, ln
    v = core(Bc, live, price, s, 900000 if tf == "15m" else H1, B1)
    st = v["st"]
    if st == "none":
        return oneplan.item("short", nm, "none", cond="하락 정렬 아님" if tf == "15m" else "하락 돌파 아님", win=win, tip=tip), []
    if st == "watch":
        cond = ("%.4f 아래 마감 시" % v["trig"]) if v["pulled"] else ("EMA20 %.4f 되돌림 대기" % v["e20"])
        return oneplan.item("short", nm, "wait", cond=cond, win=win, tip=tip), []
    en, sl, tp = v["en"], v["sl"], v["tp"]
    if st in ("stopped", "tp", "cancel"):
        cond = {"stopped": "손절 · 종료", "tp": "익절 · 종료", "cancel": "미체결 · 취소"}[st]
        return oneplan.item("short", nm, "done", cond=cond, win=win, tip=tip + " · 직전 신호: 진입 %.4f 손절 %.4f 익절 %.4f" % (en, sl, tp)), []
    until = time.strftime("%H:%M", time.gmtime(v["until"] / 1000))
    it = oneplan.item("short", nm, "open" if st == "filled" else "order", en, sl, tp, win=win,
                      sub="" if st == "filled" else "%s까지 미체결이면 취소" % until, tip=tip)
    t = "15분 숏" if tf == "15m" else "1시간 숏"
    return it, [dict(px=round(en, 4), c="#e5534b", dash=[4, 3], t="%s 진입 %.4f" % (t, en), fit=0),
                dict(px=round(sl, 4), c="#f0883e", dash=[2, 2], t="%s 손절 %.4f" % (t, sl), fit=0),
                dict(px=round(tp, 4), c="#3fb950", dash=[4, 3], t="%s 익절 %.4f" % (t, tp), fit=0)]

def pre_core(Bc, live, price, s, tfms, B1):
    """미리 거는 지정가 방식. 돌려주는 st: order(다음 봉에 걸 지정가) / filled(진행 중) / none"""
    n = len(Bc)
    C = [b["c"] for b in Bc]; Hh = [b["h"] for b in Bc]; L = [b["l"] for b in Bc]
    st_tf, e20 = _states(C)
    stt, stl = _stline(Hh, L, C)
    ctx = _ctx1h(B1)
    off = float(s.get("entry_off", 0.005)); k = float(s["k"]); b = float(s["b"])
    rmin, cap = float(s.get("rmin", 0.002)), float(s.get("cap", 0.06))

    def setup(i):
        if st_tf[i] != -1 or stt[i] != -1:
            return None
        tc = Bc[i]["ts"] + tfms
        if _at(ctx[0], ctx[1], tc, 200) != -1 or _at(ctx[2], ctx[3], tc, 200) != -1:
            return None
        en = stl[i] * (1 - off); sl = max(max(Hh[i - 2:i + 1]), en) * (1 + b)
        if sl <= en or not (rmin < (sl - en) / en <= cap):
            return None
        return en, sl, en - k * (sl - en)

    bars = [(Hh[m], L[m]) for m in range(n)]
    if live:
        bars.append((max(live["h"], price), min(live["l"], price)))
    trail = s.get("trail")                         # 2026-12-11: +trail·R 간 뒤 손절 = 그 뒤 최저가 + trail·R (고정 익절 없음)
    m = max(260, n - 400); cur = None
    last = None                                    # 2026-12-14: 직전 거래 결과("win"/"loss") — 익절 후 되돌림 숏 표시용
    while m < len(bars):
        if cur is None:
            z = setup(m - 1)
            if z and bars[m][0] >= z[0]:
                cur = dict(en=z[0], sl=z[1], tp=z[2], m=m, R=z[1] - z[0], best=z[0])
                if bars[m][0] >= z[1]:            # 같은 봉에서 손절까지(보수적으로 손절)
                    cur = None; last = "loss"
            m += 1
            continue
        hi, lo = bars[m]
        if hi >= cur["sl"] or lo <= cur["tp"]:
            last = "loss" if (hi >= cur["sl"] and cur["sl"] >= cur["en"]) else "win"
            cur = None
        elif trail:
            cur["best"] = min(cur["best"], lo)
            if cur["en"] - cur["best"] >= float(s.get("arm", trail)) * cur["R"]:
                cur["sl"] = min(cur["sl"], cur["best"] + float(trail) * cur["R"])
        m += 1
    if cur:
        return dict(st="filled", en=cur["en"], sl=cur["sl"], tp=cur["tp"], arm=cur["en"] - float(s.get("arm", trail) or 0) * cur["R"],
                    moved=cur["sl"] < cur["en"] + cur["R"] - 1e-9, t_in=(Bc[cur["m"]]["ts"] if cur["m"] < n else live["ts"]))
    z = setup(n - 1)
    if z:
        return dict(st="order", en=z[0], sl=z[1], tp=z[2], arm=z[0] - float(s.get("arm", trail) or 0) * (z[1] - z[0]), last=last)
    return dict(st="none", al=st_tf[n - 1] == -1, last=last)
