# 2026-12-04 사용자 "반등 자리 알려주고 확률 계산해서 가격 제시하고 차트 업데이트 해줘 실시간으로 바뀌게 설정도 해"
#   반등 롱 자리 = 일봉 2013~ 백테스트로 고른 진입(현재가 대비 할인)·손절·익절. 매시(UTC 정시 뒤 첫 요청) 현재가 기준으로 다시 계산.
#   국면: 일봉 종가가 250일 최저 종가의 +3% 안 + 1년 고점 대비 -50% 이하인 날(지금과 같은 국면).
#   조합: 할인 0~20%(1.5%씩)·손절 5/8/10/12/15%·익절 6/10/15/20/30%. 30일 안 체결, 체결 뒤 60일 안 손절·익절 중 먼저 닿은 것(같은 날이면 손절),
#   60일 안에 둘 다 안 닿으면 60일째 종가로 정리. 기대값 = 체결 확률 × 체결당 평균 수익.
#   고르는 조건: 할인 3% 이상(지금 가격 추격 금지), 표본 30건 이상, 승률 45% 이상 중 기대값 최고.
import json, os, time, datetime as _dt, threading
BASE = os.path.dirname(os.path.abspath(__file__))
_C = {"h": None, "v": None}
_LK = threading.Lock()

def _daily(X):
    D = {}
    try:
        for r in json.load(open(os.path.join(BASE, "hist_1D_cmc.json"), encoding="utf-8")):
            D[r[0]] = (float(r[2]), float(r[3]), float(r[4]))
    except Exception:
        pass
    try:
        for r in json.load(open(os.path.join(BASE, "hist_1D_okx_swap.json"), encoding="utf-8")):
            D[_dt.datetime.utcfromtimestamp(r[0] / 1000).strftime("%Y-%m-%d")] = (float(r[2]), float(r[3]), float(r[4]))
    except Exception:
        pass
    try:
        for x in X.get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=1Dutc&limit=300" % X.INST)["data"]:
            D[_dt.datetime.utcfromtimestamp(int(x[0]) / 1000).strftime("%Y-%m-%d")] = (float(x[2]), float(x[3]), float(x[4]))
    except Exception:
        pass
    ks = sorted(D)
    return [D[k][0] for k in ks], [D[k][1] for k in ks], [D[k][2] for k in ks]

def solve(H, L, C):
    n = len(C)
    ev = [i for i in range(400, n - 31) if C[i] <= min(C[i - 250:i]) * 1.03 and C[i] / max(H[i - 365:i]) - 1 <= -0.5]
    i = n - 1
    now_ok = C[i] <= min(C[i - 250:i]) * 1.03 and C[i] / max(H[i - 365:i]) - 1 <= -0.5
    if len(ev) < 30:
        return None, now_ok
    best = None
    for d10 in range(30, 201, 15):
        disc = d10 / 1000.0
        fills = []
        for i in ev:
            p = C[i] * (1 - disc)
            f = next((d for d in range(i + 1, i + 31) if L[d] <= p), None)
            fills.append((f, p))
        pr = sum(1 for f, _ in fills if f is not None) / float(len(ev))
        for sl in (0.05, 0.08, 0.10, 0.12, 0.15):
            for tp in (0.06, 0.10, 0.15, 0.20, 0.30):
                w = l = o = 0; ret = 0.0
                for f, p in fills:
                    if f is None:
                        continue
                    x = None
                    for m in range(f, min(n, f + 60)):
                        if L[m] <= p * (1 - sl): x = "l"; break
                        if m > f and H[m] >= p * (1 + tp): x = "w"; break
                    if x == "w": w += 1; ret += tp
                    elif x == "l": l += 1; ret -= sl
                    else: o += 1; ret += C[min(n - 1, f + 59)] / p - 1
                k = w + l + o
                if k < 30 or w / float(k) < 0.45:
                    continue
                e = pr * ret / k
                if best is None or e > best["ev"]:
                    best = dict(disc=disc, sl=sl, tp=tp, reach=pr, win=w / float(k), loss=l / float(k), n=k, ev=e, sig=len(ev))
    return best, now_ok

def stat_at(H, L, C, disc, sl, tp):
    """같은 국면·같은 손절·익절에서 진입 할인폭만 바꿨을 때 성적(solve 와 같은 계산)"""
    n = len(C)
    ev = [i for i in range(400, n - 31) if C[i] <= min(C[i - 250:i]) * 1.03 and C[i] / max(H[i - 365:i]) - 1 <= -0.5]
    if not ev:
        return None
    fills = [(next((d for d in range(i + 1, i + 31) if L[d] <= C[i] * (1 - disc)), None), C[i] * (1 - disc)) for i in ev]
    pr = sum(1 for f, _ in fills if f is not None) / float(len(ev))
    w = l = o = 0; ret = 0.0
    for f, p in fills:
        if f is None:
            continue
        x = None
        for m in range(f, min(n, f + 60)):
            if L[m] <= p * (1 - sl): x = "l"; break
            if m > f and H[m] >= p * (1 + tp): x = "w"; break
        if x == "w": w += 1; ret += tp
        elif x == "l": l += 1; ret -= sl
        else: o += 1; ret += C[min(n - 1, f + 59)] / p - 1
    k = w + l + o
    return dict(disc=disc, sl=sl, tp=tp, reach=pr, win=w / float(k), loss=l / float(k), n=k, ev=pr * ret / k) if k else None

_BT = {"t": 0, "p": None}
def _btc_now(X):
    if time.time() - _BT["t"] > 30:
        try:
            r = X.get("https://www.okx.com/api/v5/market/ticker?instId=BTC-USDT-SWAP")
            _BT.update(t=time.time(), p=float(r["data"][0]["last"]))
        except Exception:
            _BT["t"] = time.time()
    return _BT["p"]


def _btc35(row, X):
    c = json.load(open(os.path.join(BASE, "btc35.json"), encoding="utf-8"))
    col = ["#d29922", "#e5534b", "#a371f7", "#58a6ff", "#bc8cff"]
    bp = _btc_now(X)
    h = '<div style="margin-top:8px;border-top:1px solid #30363d;padding-top:6px"><div class="row"><span><b>BTC 35k / 31.8k 시 XRP</b></span><span class="mut">백테스트</span></div>'
    if bp:
        h += row("BTC", "%s · 35k %.0f%% · 31.8k %.0f%%" % (format(round(bp), ","), (35000 / bp - 1) * 100, (31862 / bp - 1) * 100))
    L = []
    for i, l in enumerate(c["levels"]):
        h += row("<span style=\"white-space:nowrap\">%s</span>" % l["t"].replace("BTC", ""), "<b>%.4f</b> <span class=\"mut\">%s</span>" % (l["px"], l["p"]), col[i])
        L.append(dict(px=l["px"], c=col[i], dash=[6, 4], t="%s %.4f" % (l["t"], l["px"]), fit=0))
    return h + "</div>", L


def _state(X, price):
    """반등 롱 값 — 매시 한 번 다시 계산(현재가 기준), 그 사이에는 같은 숫자. 보유 숏 익절 아래로 내리는 조정 포함. view()·parts() 가 같이 씀"""
    h = time.strftime("%Y%m%d%H", time.gmtime())
    with _LK:
        if _C["h"] != h or _C["v"] is None:
            H, L, C = _daily(X)
            b, ok = solve(H, L, C)
            v = dict(ts=time.strftime("%m/%d %H:%M UTC", time.gmtime()), ref=price, ok=ok, b=b)
            if b:
                e = price * (1 - b["disc"]); v.update(entry=round(e, 4), stop=round(e * (1 - b["sl"]), 4), take=round(e * (1 + b["tp"]), 4))
            try:
                json.dump(v, open(os.path.join(BASE, "bounce_params.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            except Exception:
                pass
            _C.update(h=h, v=v, hlc=(H, L, C), cap={})
        v = _C["v"]
        # 2026-12-04 사용자 "숏 익절 0.75 안 겹치도록 너가 해결해봐": 보유 숏의 익절가가 반등 롱 진입보다 아래면
        #   롱 진입을 숏 익절 -0.1% 로 내림(숏이 먼저 익절된 뒤 롱 체결). 손절·익절 비율은 그대로, 성적은 그 할인폭으로 다시 계산해 표시.
        #   백테스트(12/04): 할인 7.5%→10.5% 로 내려도 기대값 +9.1%→+7.8%, 승률 63%→64% 로 거의 같음.
        try:
            hd0 = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8-sig")).get("hold") or {}
            tp0 = min(float(t["price"]) for t in (hd0.get("tps") or []) if t.get("price")) if hd0.get("dir") == "short" else None
        except Exception:
            tp0 = None
        if tp0 and v.get("b") and v.get("entry") and tp0 <= v["entry"]:
            ck = round(tp0, 6)
            if ck not in _C.get("cap", {}):
                e2 = round(tp0 * 0.999, 4); d2 = 1 - e2 / v["ref"]; b0 = v["b"]
                st = stat_at(*_C["hlc"], d2, b0["sl"], b0["tp"]) if _C.get("hlc") else None
                _C.setdefault("cap", {})[ck] = dict(v, b=st or b0, entry=e2, stop=round(e2 * (1 - b0["sl"]), 4), take=round(e2 * (1 + b0["tp"]), 4), capped=True)
            v = _C["cap"][ck]
    return v


def view(X, price, bars=None):
    """html, lines. 매시 한 번 다시 계산(현재가 기준), 그 사이에는 같은 숫자."""
    v = _state(X, price)
    row = lambda a, b, col="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % col) if col else "", b)
    UP, TP, SL, MUT = "#1fb57f", "#3fb950", "#f0883e", "#8a94a3"
    html = '<div style="margin-top:8px;border-top:1px solid #30363d;padding-top:6px"><div class="row"><span><b>반등 롱</b></span><span class="mut">%s 계산</span></div>' % v["ts"][6:]
    lines = []
    b = v.get("b")
    if not b:
        return html + row("상태", '<span class="mut">백테스트 조건을 넘는 자리 없음</span>', MUT) + "</div>", lines
    html += row("진입", "<b>%.4f</b>" % v["entry"], UP)
    html += row("손절", "%.4f" % v["stop"], SL)
    html += row("익절", "%.4f" % v["take"], TP)
    html += row('<span class="mut">확률</span>', '<span class="mut">체결 %.0f%% · 익절 %.0f%% · 손절 %.0f%%</span>' % (b["reach"] * 100, b["win"] * 100, b["loss"] * 100), MUT)
    if v.get("capped"):
        html += row('<span class="mut">조정</span>', '<span class="mut">숏 익절 아래로 내림</span>', MUT)
    if not v.get("ok"):
        html += row('<span class="mut">주의</span>', '<span class="mut">국면 밖</span>', MUT)
    html += "</div>"
    for _tf in ("15m", "1H"):   # 2026-12-07 사용자 "수익나도록 설정해봐": 미래를 모르는 백테스트에서 이익이 난 숏 자리만(trendsig.py). 12/04 trend15.py(되돌림 지정가)·trend1h.py 는 쓰지 않음
        try:
            import trendsig
            th, tl = trendsig.view(X, price, row, _tf)
            html += th; lines += tl
        except Exception as e:
            html += '<div class="mut">%s 자리 오류: %s</div>' % (_tf, e)
    try:   # 2026-12-07 사용자 "롱도 나와야 거래를 하지": 4시간봉 롱 2가지(htflong.py, 학습·검증 모두 이익)
        import htflong
        hh_, hl_ = htflong.view(X, price, row)
        html += hh_; lines += hl_
    except Exception as e:
        html += '<div class="mut">4시간 롱 오류: %s</div>' % e
    try:   # 2026-12-05 사용자 "BTC 35,000 시 XRP 백테스트 … 차트에 적용시켜줘": btc35.json 의 레벨 + BTC 실시간
        bh2, bl2 = _btc35(row, X)
        html += bh2; lines += bl2
    except Exception as e:
        html += '<div class="mut">BTC35k 오류: %s</div>' % e
    html += "<div>"
    # 2026-12-04 사용자 "내 포지션을 밑에 나타나게 업데이트 하고, 비교해서 가격이 제시 가격이 맞는지 확인": config.json hold 를 바로 아래에 붙이고 겹침 점검
    try:
        hd = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8-sig")).get("hold") or {}
    except Exception:
        hd = {}
    if hd.get("entry"):
        tps = [float(t["price"]) for t in (hd.get("tps") or []) if t.get("price")]
        dr = "숏" if hd.get("dir") == "short" else "롱"
        html += '<div class="row" style="margin-top:4px"><span><b>내 포지션</b> %s%s</span><span></span></div>' % (dr, (" %g배" % hd["lev"]) if hd.get("lev") else "")
        html += row("진입", "%.4f" % float(hd["entry"]))
        if hd.get("sl"): html += row("손절", "%.4f" % float(hd["sl"]), SL)
        if tps: html += row("익절", " / ".join("%.4f" % t for t in tps), TP)
        if hd.get("dir") == "short" and tps and min(tps) < v["entry"]:
            html += row('<span style="color:#e5534b">⚠ 겹침</span>', '<b style="color:#e5534b">숏 익절 → %.4f</b>' % (v["entry"] + 0.001), "#e5534b")
        elif hd.get("dir") == "short" and tps:
            html += row('<span class="mut">점검</span>', '<span class="mut">겹침 없음</span>', MUT)
    html += "</div>"
    lines += [dict(px=v["entry"], c=UP, dash=[4, 3], t="반등 롱 진입 %.4f" % v["entry"], fit=0),
              dict(px=v["stop"], c=SL, dash=[2, 2], t="반등 롱 손절 %.4f" % v["stop"], fit=0),
              dict(px=v["take"], c=TP, dash=[4, 3], t="반등 롱 익절 %.4f" % v["take"], fit=0)]
    return html, lines


def _hold():
    try:
        return json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8-sig")).get("hold") or {}
    except Exception:
        return {}


def _btc_tab(X):
    """매매 계획 표의 「BTC 하락 시 XRP」 칸(oneplan.render 의 btc)과 차트 선 — btc35.json 의 고정 레벨 + BTC 실시간 가격"""
    c = json.load(open(os.path.join(BASE, "btc35.json"), encoding="utf-8"))
    col = ["#d29922", "#e5534b", "#a371f7", "#58a6ff", "#bc8cff"]
    tg = {"35k": float(c.get("btc_target") or 35000), "31.8k": 31862.0}
    cols, rows, L = [], {}, []
    for i, l in enumerate(c["levels"]):
        nm, _, kind = l["t"].replace("BTC", "").partition(" ")
        if kind not in cols:
            cols.append(kind)
        rows.setdefault(nm, {})[kind] = (l["px"], col[i % len(col)], l.get("p", ""))
        L.append(dict(px=l["px"], c=col[i % len(col)], dash=[6, 4], t="%s %.4f" % (l["t"], l["px"]), fit=0))
    tip = " / ".join(x for x in (c.get("note"), c.get("note2")) if x)
    return dict(px=_btc_now(X), tip=tip, cols=cols, rows=[dict(name=nm, target=tg.get(nm), cells=[r.get(k) for k in cols]) for nm, r in rows.items()]), L


def _trend_dir(X):
    """1시간봉 EMA20·50·200 추세(-1 하락 / 1 상승 / 0 없음). 1시간봉이 0이면 4시간봉. trendsig 와 같은 판정"""
    import trendsig
    try:
        ld = trendsig._load(X, "1H")
        B1 = ld[2]
        s1 = trendsig._states([b["c"] for b in B1])[0][-1]
        _, _, _, s4 = trendsig._ctx1h(B1)
        s4 = s4[-1] if s4 else 0
    except Exception as e:
        return 0, "추세 계산 오류: %s" % e
    nm = {-1: "하락", 1: "상승", 0: "없음"}
    d = s1 if s1 else s4
    return d, "1시간봉 추세 %s · 4시간봉 추세 %s (EMA20·50·200) → 역추세 자리는 표시 안 함" % (nm[s1], nm[s4])


def parts(X, price, bars=None):
    """2026-12-07 사용자 "가독성 있게, 한곳으로 몰아서 다시 만들어줘": 매매 계획 표(oneplan.py)에 넣을 줄 · 차트 선 · BTC 칸.
    숫자는 view() 와 같은 계산(_state · trendsig · htflong · btc35.json). 돌려주는 값 dict(items, lines, btc)"""
    import oneplan
    UP, TP, SL = "#1fb57f", "#3fb950", "#f0883e"
    v = _state(X, price)
    b = v.get("b")
    items, lines = [], []
    hd = _hold()
    if hd.get("entry"):                                # 내 포지션(config.json hold) — 반등 롱 진입과 겹치는지 점검
        tps = [float(t["price"]) for t in (hd.get("tps") or []) if t.get("price")]
        sh = hd.get("dir") == "short"
        clash = bool(sh and tps and b and min(tps) < v["entry"])
        items.append(oneplan.item("hold", ("숏" if sh else "롱") + ((" %g배" % hd["lev"]) if hd.get("lev") else ""), "open",
                                  float(hd["entry"]), float(hd["sl"]) if hd.get("sl") else None, tps[0] if tps else None, tps[1] if len(tps) > 1 else None,
                                  sub=("⚠ 반등 롱 진입과 겹침 — 숏 익절을 %.4f 위로" % (v["entry"] + 0.001)) if clash else "", warn=clash, tag="",
                                  tip="내 포지션(config.json hold)" + ((" · 익절 " + " / ".join("%.4f" % t for t in tps)) if tps else "")))
    if not b:
        items.append(oneplan.item("long", "반등", "none", cond="자리 없음", tip="일봉 백테스트 조건(표본 30건 · 승률 45% 이상)을 넘는 자리 없음"))
    else:
        ok = bool(v.get("ok"))
        tip = "일봉 2013~ 같은 국면 %d건: 체결 %.0f%% · 익절 %.0f%% · 손절 %.0f%% · %s 계산" % (b["n"], b["reach"] * 100, b["win"] * 100, b["loss"] * 100, v["ts"][6:])
        if not ok:
            tip += " · 지금은 그 국면(250일 최저 종가 +3% 안 · 1년 고점 -50% 이하)이 아님"
        sub = (["숏 익절 아래로 내림"] if v.get("capped") else []) + ([] if ok else ["참고용"])
        items.append(oneplan.item("long", "반등", "order" if ok else "cond", v["entry"], v["stop"], v["take"], win=b["win"] * 100,
                                  sub=" · ".join(sub), tip=tip, tag=None if ok else "국면 밖"))
        lines += [dict(px=v["entry"], c=UP, dash=[4, 3], t="반등 롱 진입 %.4f" % v["entry"], fit=0),
                  dict(px=v["stop"], c=SL, dash=[2, 2], t="반등 롱 손절 %.4f" % v["stop"], fit=0),
                  dict(px=v["take"], c=TP, dash=[4, 3], t="반등 롱 익절 %.4f" % v["take"], fit=0)]
    try:                                               # 4시간봉 롱 2가지 + 숏 1가지(htflong.py)
        import htflong
        hi, hl = htflong.items(X, price)
    except Exception as e:
        hi, hl = [oneplan.item("long", "4H", "none", cond="오류", tip=str(e))], []
    lines += hl
    items += [i for i in hi if i["side"] == "long"]
    try:                                               # 2026-12-09 사용자 "항상 수익이 나도록 설정해줘, 백테스트해서": 1시간봉 롱 2가지(h1long.py)
        import h1long
        ji, jl = h1long.items(X, price)
        items += ji; lines += jl
    except Exception as e:
        items.append(oneplan.item("long", "1H 롱", "none", cond="오류", tip=str(e)))
    for tf in ("15m", "1H"):                           # 15분·1시간 하락 추세 숏(trendsig.py)
        try:
            import trendsig
            it, tl = trendsig.item(X, price, tf)
            items.append(it); lines += tl
        except Exception as e:
            items.append(oneplan.item("short", {"15m": "15분", "1H": "1시간"}[tf], "none", cond="오류", tip=str(e)))
    items += [i for i in hi if i["side"] != "long"]
    # 2026-12-14 사용자 "롱, 숏, 진입가가 서로 모순" → "모순되지 않게 진행해. 하락 추세일 때는 숏으로 보여주고, 되돌림 숏도 보여줘"
    #   역추세 매매 안 함: 1시간봉 EMA 추세(없으면 4시간봉)가 하락이면 롱 줄을 빼고, 상승이면 숏 줄을 뺌. 추세 없음이면 둘 다 뺌(관망).
    #   내 포지션(hold) 줄은 그대로 둠. 빠진 쪽의 차트 선도 같이 뺌.
    d, why = _trend_dir(X)
    keep = {-1: "short", 1: "long"}.get(d)
    drop_names = set()
    out = []
    for it in items:
        if it["side"] in ("long", "short") and it["side"] != keep:
            drop_names.add(it["side"]); continue
        out.append(it)
    items = out
    if d != 1:                                         # 반등 롱을 안 보이니 '반등 롱과 겹침' 경고도 뺌
        for it in items:
            if it["side"] == "hold" and it.get("warn"):
                it["warn"] = False; it["sub"] = ""
    if d == -1:
        lines = [l for l in lines if "롱" not in str(l.get("t", ""))]
        items.insert(1 if items and items[0]["side"] == "hold" else 0, oneplan.item("long", "롱", "rest", cond="하락 추세 · 롱 안 함", tag="", tip=why))
    elif d == 1:
        lines = [l for l in lines if "숏" not in str(l.get("t", ""))]
        items.append(oneplan.item("short", "숏", "rest", cond="상승 추세 · 숏 안 함", tag="", tip=why))
    else:
        lines = [l for l in lines if "롱" not in str(l.get("t", "")) and "숏" not in str(l.get("t", ""))]
        items.append(oneplan.item("short", "추세", "rest", cond="추세 없음 · 관망", tag="", tip=why))
    btc = None
    try:
        btc, bl = _btc_tab(X)
        lines += bl
    except Exception:
        pass
    return dict(items=items, lines=lines, btc=btc)
