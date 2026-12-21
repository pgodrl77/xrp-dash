# -*- coding: utf-8 -*-
# 2026-11-10 (2차) 사용자 "이거 벌써 진행중인 것이잖아 … 수익이 나도록 설정, 손절 당하지 않게"
#   자료를 늘려 다시 검증 (15분봉 2023-01~2026-11 13.5만 개, 1시간봉 2020-01~2026-11 6만 개, 수수료 포함, 계산은 클라우드에서):
#   · 아침에 넣은 '추세 되돌림 3분할'은 처음 보는 구간(2023-02~2025-08)에서 234회 · 승률 39% · -24.4R → 우위 없음, 표시 중단
#     (192개 조합 전부 4년에 돌려도 4개 구간 모두 플러스는 2개뿐 = 우연 수준. 1시간·4시간 추세 방향의 24시간 뒤 평균 수익 +0.03%)
#     이전 코드는 plan15.py.bak_20261110_trend
#   · 7년 내내 일관된 것은 '급락 과매도 뒤 반등 롱' 뿐 (숏 쪽 거울은 효과 없음) → 그 지정가를 '지금 걸 수 있는 주문'으로 표시
#   규칙: 1시간 EMA20 아래 4.5·5.5·6.5 ATR 에 지정가 3분할 / 익절 각 +2 ATR / 손절 1차 대비 -25%(넓게, 고정)
#         / 체결 뒤 72시간 안에 안 끝나면 정리 / 레버리지 3배 이하(20배면 꼬리에서 청산돼 우위가 사라짐)
#   2026-11-10 (3차) 사용자 "익절이 너무 짧다, 2.4불 정도에서 매도하려고": 익절을 절반 +2ATR(단기) / 절반 config plan_tp_long(=2.40, 장기)으로 표시.
#     장기 절반은 단기 절반이 익절된 뒤 손절을 진입가(본전)로 올려 보유 — 7년 630건 중 +120% 도달 3.5%, 83%는 본전, 평균 +2.8%(전량 단기 익절 +1.1%).
#     손절을 -25%로 넓게 두고 들고 가면 도달 32%·손절 47%·평균 +25.6%지만 2025·2026년 진입분은 도달 0건(전부 손절·미결) → 기본은 본전 손절.
#   7년 결과(매시간 갱신 ~ 12시간마다 갱신): 연 45~65회 · 이익 85~88% · 손절 2~4% · 1회 평균 +0.3~0.7%(전체 비중 기준)
import bisect, calendar, json, os, threading, time

KS = (4.5, 5.5, 6.5)
TP_ATR = 2.0
SL_PCT = 25.0
T_H = 72
FEE = 0.00051


def _ema(vals, n):
    k = 2.0 / (n + 1); e = None; out = []
    for v in vals:
        e = v if e is None else v * k + e * (1 - k); out.append(e)
    return out


def _atr(cs, n=14):
    out = []; a = None
    for i, c in enumerate(cs):
        pc = cs[i - 1]["c"] if i else c["c"]
        t = max(c["h"] - c["l"], abs(c["h"] - pc), abs(c["l"] - pc))
        a = t if a is None else (a * (n - 1) + t) / n
        out.append(a)
    return out


def replay(h1, lo=60):
    """마감된 1시간봉으로 같은 규칙을 따라가 본 기록 (검증 계산과 같은 판정, 한 번에 한 건)"""
    E = _ema([c["c"] for c in h1], 20); A = _atr(h1); n = len(h1); out = []; j = lo
    while j < n:
        a0 = A[j - 1]; lv = [E[j - 1] - k * a0 for k in KS]
        if h1[j]["l"] > lv[0]:
            j += 1; continue
        fills = [None] * 3; done = [False] * 3; slx = lv[0] * (1 - SL_PCT / 100.0)
        q = j; pnl = 0.0; kind = None
        while q < min(n, j + T_H):
            c = h1[q]; newf = []
            for z in range(3):
                if fills[z] is None and c["l"] <= lv[z]:
                    fills[z] = min(lv[z], c["o"]); newf.append(z)
            if c["l"] <= slx:
                for z in range(3):
                    if fills[z] is not None and not done[z]:
                        pnl += (slx / fills[z] - 1 - FEE) / 3; done[z] = True
                kind = "sl"; break
            for z in range(3):
                if fills[z] is not None and not done[z] and z not in newf and c["h"] >= fills[z] + TP_ATR * a0:
                    pnl += ((fills[z] + TP_ATR * a0) / fills[z] - 1 - FEE) / 3; done[z] = True
            if any(done) and all(done[z] for z in range(3) if fills[z] is not None):
                kind = "tp"; break
            q += 1
        if kind is None:
            if j + T_H <= n:
                q = j + T_H - 1; cl = h1[q]["c"]
                for z in range(3):
                    if fills[z] is not None and not done[z]:
                        pnl += (cl / fills[z] - 1 - FEE) / 3; done[z] = True
                kind = "to"
            else:
                kind = "open"; q = n - 1
        out.append(dict(ts=h1[j]["ts"], fills=fills, done=done, kind=kind, pnl=pnl * 100, a=a0))
        if kind == "open":
            break
        j = q + 1
    return out


_LOCK = threading.Lock()
_C = {"t": 0, "v": None}
_H = {"t": 0, "v": None}


def _h1(X):
    """1시간봉 300개(약 12일) — 1분에 한 번만 받음. 실패하면 차트가 쓰는 150개로"""
    if _H["v"] is not None and time.time() - _H["t"] < 60:
        return _H["v"]
    try:
        d = X.get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=1H&limit=300" % X.INST)["data"]
        v = [dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]), done=x[8] == "1") for x in reversed(d)]
        if len(v) < 100:
            raise ValueError("short")
    except Exception:
        v = X.candles("1H")
    _H.update(t=time.time(), v=v)
    return v


def live(X, price):
    """dash.py 가 부름: 지금 걸 수 있는 지정가(반등 롱)·익절·손절을 화면용으로 돌려줌"""
    with _LOCK:
        if _C["v"] is not None and time.time() - _C["t"] < 8:
            return _C["v"]
        bars = _h1(X)
        done = [k for k in bars if k["done"]]
        cur = bars[-1] if bars and not bars[-1]["done"] else None
        try:
            cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8-sig"))
        except Exception:
            cfg = {}
        try:
            tl = float(cfg.get("plan_tp_long") or 0)
        except Exception:
            tl = 0.0
        v = _view(done, cur, price, tl)
        try:
            lh, extra = _long_view(cfg.get("plan_long"), price, done + ([cur] if cur else []))
            v["lines"] = v["lines"] + extra
            rh, rl = _reentry(done + ([cur] if cur else []), price, orders=cfg.get("orders"))
            v["lines"] = v["lines"] + rl
            try:   # 2026-12-07 사용자 "가독성 있게, 한곳으로 몰아서 다시 만들어줘": 매매 계획 = 표 한 장(oneplan.py). 숏 재진입·손절가 숏 칸(rh)도 표의 줄로
                import bounce15, oneplan
                pp = bounce15.parts(X, price, done)
                try:   # 2026-12-09 "1시간 추세 15분 봉으로 차트 업데이트 해줘. 그리고 내가 거래는 결정할게."
                    tv = None   # 2026-12-11 "하나만 보여줘": 1시간 추세·15분 진입 칸(t15view) 끔 — 백테스트 15분 숏 하나만
                except Exception as e2:
                    tv = dict(trend=0, item=oneplan.item("long", "15분", "none", cond="오류", tip=str(e2)))
                    tv["trend"] = 1
                allit = pp["items"] + oneplan.from_html(rh)
                try:   # 2026-12-17 "이익이 나오게 설정해봐, 계속 마이너스야": 매매 계획은 엔진 하나로(engine.py) — 엄격 검증 통과 규칙만, 한 번에 한 포지션
                    import engine
                    ei = engine.items(X, price)
                    if ei is not None:
                        allit = [i for i in allit if i.get("side") == "hold"] + ei
                except Exception as e5:
                    v["eng_err"] = str(e5)[:200]
                    allit = [i for i in allit if i.get("side") == "hold"] + [oneplan.item(sd, "엔진", "wait", cond="계산 오류 — 알려 주세요", tip=str(e5)[:200]) for sd in ("long", "short")]
                try:   # 2026-12-15 "잘 설정해서 업데이트 해봐": 내 실제 포지션(mypos.json) — 들어간 때 상황 백테스트로 정한 익절·손절 고정
                    import posmgr
                    mp = posmgr.item(done + ([cur] if cur else []), price)
                    if mp:
                        allit = [i for i in allit if i.get("side") != mp["side"]] + [mp]
                except Exception as e4:
                    v["pos_err"] = str(e4)[:200]
                v["html2"] = oneplan.render_simple(allit, price, tv) + lh   # 2026-12-09 "너무 복잡해 롱/숏 하나로만"
                v["picked"] = oneplan.pick(allit, price)   # 2026-12-14 "왜 서로 달라? 깔끔하게": 차트 선은 표에 보이는 줄만
                v["lines"] = v["lines"] + pp["lines"]
            except Exception as e1:   # 표를 못 만들면 예전 방식(칸을 이어 붙임)으로
                v["html2"] = lh + rh
                try:   # 2026-12-04 반등 롱(bounce15.py, 매시 현재가 기준 재계산)
                    import bounce15
                    bh, bl = bounce15.view(X, price, done)
                    v["html2"] = bh + v["html2"]
                    v["lines"] = v["lines"] + bl
                except Exception as e:
                    v["html2"] = '<div class="mut">반등 롱 계산 오류: %s</div>' % e + v["html2"]
                v["html2"] = '<div class="mut">표 오류 — 예전 방식으로 표시: %s</div>' % e1 + v["html2"]
        except Exception as e:
            v["html2"] = '<div class="mut">장기 계획 표시 오류: %s</div>' % e
        _C.update(t=time.time(), v=v)
        return v


_PT = {"p": None, "m": 0, "v": None}


def _ptab(pl):
    """2026-12-03 사용자 "다시 계산해서 업데이트": 클라우드 모델 확률표(_plan/cloud_bt/f28·f30, 18만 경로, 변동성 70%, 하락35·중립40·회복25).
    로그 수익률 모델이라 확률이 '가격 비율'에만 달려 현재가가 바뀌어도 표에서 바로 계산. 파일이 없으면 None(확률 줄 안 나옴)"""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), (pl or {}).get("prob_table") or "_plan/prob_table_20261203.json")
    try:
        m = os.path.getmtime(p)
        if _PT["v"] is None or _PT["p"] != p or _PT["m"] != m:
            _PT.update(p=p, m=m, v=json.load(open(p, encoding="utf-8")))
        return _PT["v"]
    except Exception:
        return None


def _lin(xs, ys, x):
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect.bisect_right(xs, x) - 1
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])


def _pdown(tb, r, h):
    """h일 안에 현재가×r 이하를 찍을 확률(%)"""
    return 100.0 if r >= 1 else _lin(tb["r"], tb["down"][str(h)], r)


def _pfirst(tb, u, d):
    """2년 안에 현재가×u 이상이 현재가×d 이하보다 먼저 올 확률(%) — 같은 날이면 아래(청산) 먼저로 셈"""
    if d >= 1:
        return 0.0
    if u <= 1:
        return 100.0
    U, D, F = tb["u"], tb["d"], tb["first730"]
    u = min(max(u, U[0]), U[-1]); d = min(max(d, D[0]), D[-1])
    i = min(bisect.bisect_right(U, u) - 1, len(U) - 2); j = min(bisect.bisect_right(D, d) - 1, len(D) - 2)
    a = (u - U[i]) / (U[i + 1] - U[i]); b = (d - D[j]) / (D[j + 1] - D[j])
    return F[i][j] * (1 - a) * (1 - b) + F[i + 1][j] * a * (1 - b) + F[i][j + 1] * (1 - a) * b + F[i + 1][j + 1] * a * b


def _long_view(pl, price, bars=None):
    """2026-11-10 (4차) 사용자 "맞게 조정해줘, 너가 자료를 찾고 예측해봐": 장기 롱 계획(config.json plan_long) 표시.
    근거(_plan/cloud_bt/README 6절): 일봉 2017~ 부트스트랩(변동성 70%, 하락 35·중립 40·회복 25), 과거 주기 고점 뒤 480일째 비교, OKX 파생 지표"""
    if not pl or not pl.get("entries") or pl.get("show") is False:   # 2026-12-04 사용자 요청으로 장기 롱 칸 숨김
        return "", []
    f4 = lambda x: "%.4f" % x
    row = lambda a, b, col="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % col) if col else "", b)
    UP, TP, SLc, MUT = "#1fb57f", "#3fb950", "#f0883e", "#8a94a3"
    ents = [float(e) for e in pl["entries"]]; tps = [float(t) for t in (pl.get("tps") or [])]
    lev = float(pl.get("lev") or 2); pf = pl.get("p_fill_3m") or []
    # 2026-11-10 "너무 길게 쓰지 말고 설명할 필요없어 보기 좋게": 진입·익절·청산만 짧게, 설명 줄(notes) 숨김
    lines = []
    md = " 격리" if pl.get("mode") == "isolated" else ""
    html = row(("<b>롱</b> %g배%s" % (lev, md)) if len(ents) == 1 else ("<b>롱</b> 1/%d · %g배%s" % (len(ents), lev, md)), ('<span class="mut">3개월 체결</span>' if pf else ''), MUT)
    filled = [float(x) for x in (pl.get("filled") or [])]  # 2026-11-20 "이건 벌써 지나간거잖아": 체결된 차수는 '체결'로 표시
    # 2026-12-03 사용자 "다시 계산해서 업데이트": 지정가에 닿은 자리는 '도달'로 표시(거래소 체결은 확인 전이라 '체결'로 쓰지 않음).
    #   config plan_long.touched 에 적힌 것 + 받은 1시간봉에서 asof 뒤 저가가 진입가 이하인 첫 봉
    tch = {}
    for t_ in (pl.get("touched") or []):
        try:
            tch[round(float(t_["px"]), 6)] = str(t_.get("t", ""))
        except Exception:
            pass
    try:
        a0 = calendar.timegm(time.strptime(str(pl.get("asof") or "2000-01-01")[:10], "%Y-%m-%d")) * 1000
    except Exception:
        a0 = 0
    for e in ents:
        if round(e, 6) in tch or any(abs(e - x) < 1e-6 for x in filled):
            continue
        hb = next((b for b in (bars or []) if b and b["ts"] >= a0 and b["l"] <= e), None)
        if hb:
            tch[round(e, 6)] = time.strftime("%m/%d %H시 UTC", time.gmtime(hb["ts"] / 1000))
    act = []   # 체결됐거나 닿은 자리 (청산가·확률 계산용)
    for z, e in enumerate(ents):
        if any(abs(e - x) < 1e-6 for x in filled):
            html += row("%d차" % (z + 1), '%s <span class="mut">체결</span>' % f4(e), UP)
            lines.append(dict(px=round(e, 4), c=UP, dash=[], t="장기 롱 %d차 체결 %s (평단)" % (z + 1, f4(e)), fit=0))
            act.append(e)
            continue
        if round(e, 6) in tch:
            html += row("%d차" % (z + 1), '%s <span class="mut">%s 도달</span>' % (f4(e), tch[round(e, 6)].replace(" UTC", "")), UP)
            lines.append(dict(px=round(e, 4), c=UP, dash=[1, 3], t="장기 롱 %d차 %s (%s 도달)" % (z + 1, f4(e), tch[round(e, 6)]), fit=0))
            act.append(e)
            continue
        html += row("%d차" % (z + 1), "%s%s" % (f4(e), (' <span class="mut">%d%%</span>' % pf[z]) if z < len(pf) else ""), UP)
        lines.append(dict(px=round(e, 4), c=UP, dash=[1, 3], t="장기 롱 %d차 %s" % (z + 1, f4(e)), fit=0))
    # 2026-12-04 사용자 "도달 했어면, 더 밑에 가격을 제시해야지": 모든 차수가 도달·체결이면 config plan_long.ladder 의 다음 아래 자리를 보여 줌.
    #   그 자리도 1시간봉 저가가 닿으면 '도달'로 표시하고 그다음 자리로 넘어감(숫자는 ladder 에 적힌 백테스트 값 그대로).
    if ents and all((round(e, 6) in tch) or any(abs(e - x) < 1e-6 for x in filled) for e in ents):
        for lz in (pl.get("ladder") or []):
            try:
                lp = float(lz["px"])
            except Exception:
                continue
            if lp >= min(ents):
                continue
            hb = next((b for b in (bars or []) if b and b["ts"] >= a0 and b["l"] <= lp), None)
            if hb:
                html += row("반등 자리", '%s <span class="mut">%s 도달</span>' % (f4(lp), time.strftime("%m/%d %H시", time.gmtime(hb["ts"] / 1000))), UP)
                lines.append(dict(px=round(lp, 4), c=UP, dash=[1, 3], t="장기 롱 반등 자리 %s (도달)" % f4(lp), fit=0))
                continue
            html += row("반등 자리", '<b>%s</b>' % f4(lp), UP)
            html += row('<span class="mut">백테스트</span>', '<span class="mut">도달 %s · %s</span>' % (lz.get("reach", ""), lz.get("liq10", "")), MUT)
            lines.append(dict(px=round(lp, 4), c=UP, dash=[1, 3], t="장기 롱 반등 자리 %s" % f4(lp), fit=0))
            break
    if tps:
        html += row("익절", " / ".join("%.2f" % t for t in tps), TP)
    tb = _ptab(pl)
    lqa = (len(act) / sum(1.0 / e for e in act)) * (1 - 1.0 / lev + 0.005) if act and lev > 1 else None
    if tb and tps and lqa and price > lqa:
        # 2026-12-03: 익절가마다 '청산가보다 먼저 닿을 확률'(2년, 손절 없음이라 청산 전에 못 닿으면 그 익절은 없음)
        html += row('<span class="mut">확률</span>', '<span class="mut">청산 전 도달 %s</span>' % " · ".join("%.0f%%" % _pfirst(tb, t / price, lqa / price) for t in tps), MUT)
    # 2026-11-20 사용자 "10배 격리", "2차를 1차로 하고 3차 추가": 같은 금액씩 차례로 체결될 때 합친 포지션의 평단·청산가 (격리, 유지증거금 0.5% 가정)
    if lev > 1:
        MM = 0.005
        for k in range(1, len(ents) + 1):
            avg = k / sum(1.0 / e for e in ents[:k]); lq = avg * (1 - 1.0 / lev + MM)
            nxt = ents[k] if k < len(ents) else None
            bad = nxt is not None and nxt <= lq * 1.01
            lab = "청산" if len(ents) == 1 else "청산 (%s)" % ("1차만" if k == 1 else "1~%d차" % k)
            val = '%s <span class="mut">평단 %s</span>' % (f4(lq), f4(avg))
            if bad:
                val += ' <b style="color:#e5534b">⚠ %d차 못 들어감</b>' % (k + 1)
            html += row(lab, val, SLc)
            if any(abs(e - x) < 1e-6 for x in filled) and k == len([e for e in ents if any(abs(e - x) < 1e-6 for x in filled)]):
                lines.append(dict(px=round(lq, 4), c=SLc, dash=[2, 2], t="⚠ 실제 청산 %s (%g배 격리)" % (f4(lq), lev), fit=0))
    if tb and lqa and price > 0:
        if price <= lqa:
            html += row('<span style="color:#e5534b">경고</span>', '<b style="color:#e5534b">현재가가 청산가 %s 아래</b>' % f4(lqa), "#e5534b")
        else:
            html += row('<span class="mut">확률</span>', '<span class="mut">%s 닿음 30일 %.0f%% · 1년 %.0f%%</span>' % (f4(lqa), _pdown(tb, lqa / price, 30), _pdown(tb, lqa / price, 365)), MUT)
    html += row('<span class="mut">손절</span>', '<span class="mut">없음</span>', MUT)
    return html, lines


def _P(key):
    """bt_hourly.py 가 매시간 저장하는 재진입 비율·확률. 파일 없으면 기존 값(0.705 / 2% / 3R)."""
    d = dict(enabled=(key == "short"), f=0.705, b=0.02, tp=3.0)
    try:
        j = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "reentry_params.json"), encoding="utf-8"))
        d.update(j.get(key) or {}); d["_ts"] = j.get("ts", "")
    except Exception:
        pass
    return d


def _J():
    try:
        return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "reentry_params.json"), encoding="utf-8"))
    except Exception:
        return {}


_LOW = {"ts": None, "px": None}


def _skip():
    """2026-11-29 사용자 "규칙 최적화": 250일 최저가 뒤 45일 안이면 숏 재진입·급반등 숏 쉼 (6년 체결 해마다 손실 → 빼면 6년 +19R → +56R).
    반환: (최저가, 최저가 시각 ms, 재개 시각 ms) 또는 None"""
    j = _J(); ts, px = j.get("low_ts"), j.get("low_px"); d = j.get("skip_days", 45)
    if _LOW["px"] and (not px or _LOW["px"] < px):
        ts, px = _LOW["ts"], _LOW["px"]
    if not ts or not px:
        return None
    end = ts + d * 86400000
    return (px, ts, end) if time.time() * 1000 < end else None


def _skip_html(sk, row):
    px, ts, end = sk
    h = ('<div style="margin-top:6px;border-top:1px solid #30363d;padding-top:6px;display:flex;justify-content:space-between;align-items:center">'
         '<b style="color:#8a94a3;white-space:nowrap">숏 재진입</b><span style="border:1px solid #8a94a3;color:#8a94a3;border-radius:4px;padding:0 5px;font-size:11px;white-space:nowrap">쉼</span></div>')
    h += row("재개", "~%s UTC" % time.strftime("%m/%d", time.gmtime(end / 1000)), "#d29922")   # 2026-12-04 "긴 설명은 필요없어": 이유·근거 줄 뺌
    return h


def _stop_short(B):
    """2026-11-29 사용자 "롱 익절하고 급반등 숏을 급반등 손절가에 진입" → 규칙 최적화: 숏 재진입 손절가 S 에 닿은 뒤 7일 안,
    S*0.88 로 떨어지기 전에 S*1.04 에 닿으면 숏 · 손절 +6% · 익절 절반 1.5R(-9%) · 절반 3R(-18%) · 진입 뒤 7일 시한.
    2020~2023 으로 고르고 2024~2026 확인(47건 승률 70%). 저점 뒤 일수와 상관없이 냄. 신호 목록은 bt_hourly.py 가 매시간 저장."""
    j = _J(); sigs = j.get("sigs") or []; ss = j.get("stop_short") or {}
    now = time.time() * 1000; H1 = 3600000; seen = set()
    f4 = lambda x: "%.4f" % x
    for g in sorted(sigs, key=lambda z: -z["t"]):
        S = g["S"]
        if round(S, 6) in seen:
            continue
        seen.add(round(S, 6))
        dl = None   # 2026-12-03: 조건 대기 시한 (그때까지 조건을 못 채우면 카드가 사라짐)
        en, L = g["en"], g["L"]; E = S * 1.04; SL = E * 1.06; T1 = E * 0.91; T2 = E * 0.82
        aft = [k for k in B if k["ts"] > g["t"]]
        ft = None
        for k in aft:
            if k["ts"] > g["t"] + 72 * H1: break
            if k["l"] < L: break
            if k["h"] >= en: ft = k; break
        if ft is None:
            if now < g["t"] + 73 * H1 and not any(k["l"] < L for k in aft):
                st, valid = "cond", "숏 재진입 %s 닿고 %s 넘은 뒤 7일" % (f4(en), f4(S))   # 2026-12-04 사용자 "해결해줘": 조건 전엔 '주문 가능' 아님
                dl = time.strftime("%m/%d %H:%M", time.gmtime((g["t"] + 72 * H1) / 1000))
            else:
                continue
        else:
            fast = ft["ts"] - g["i"] <= 12 * H1; win = (72 if fast else 168) * H1; tp0 = en - 3 * (S - en); k1 = None
            for k in B:
                if k["ts"] < ft["ts"] or k["ts"] >= ft["ts"] + win: continue
                if k["h"] >= S: k1 = k; break
                if not fast and k["ts"] > ft["ts"] and k["l"] <= tp0: break
            if k1 is None:
                if now < ft["ts"] + win and not (not fast and any(k["ts"] > ft["ts"] and k["l"] <= tp0 for k in B)):
                    st, valid = "cond", "%s 넘은 뒤 7일" % f4(S)
                    dl = time.strftime("%m/%d %H:%M", time.gmtime((ft["ts"] + win) / 1000))
                else:
                    continue
            else:
                st, ein, t1 = "wait", None, False
                for k in B:
                    if k["ts"] < k1["ts"]: continue
                    if ein is None:
                        if k["h"] >= E: ein = k["ts"]; st = "in"
                        elif k["ts"] > k1["ts"] and k["l"] <= S * 0.88: st = "dead"; break
                    if ein is not None:
                        if k["h"] >= SL or k["l"] <= T2 or k["ts"] >= ein + 168 * H1: st = "dead"; break
                        if k["l"] <= T1: t1 = True
                if st == "dead" or (ein is None and now > k1["ts"] + 168 * H1):
                    continue
                valid = ("진입 뒤 ~%s UTC" % time.strftime("%m/%d %H:%M", time.gmtime((ein + 168 * H1) / 1000))) if ein else ("~%s UTC" % time.strftime("%m/%d %H:%M", time.gmtime((k1["ts"] + 168 * H1) / 1000)))
                if t1: st = "t1"
        col = "#ff7b72"
        row = lambda a, b, c="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % c) if c else "", b)
        bl = {"cond": "조건 대기", "wait": "주문 가능", "in": "진입가 도달", "t1": "1차 익절"}[st]
        if st == "cond":   # 2026-12-04: 조건 전에는 회색 테두리 배지 — 지정가를 걸 단계가 아님
            bs = 'border:1px solid #8a94a3;color:#8a94a3'
        else:
            bs = 'background:%s;color:#0d1117;font-weight:700' % col
        h = ('<div style="margin-top:6px;border-top:1px dashed #30363d;padding-top:6px;display:flex;justify-content:space-between;align-items:center">'
             '<b style="color:%s;white-space:nowrap">손절가 숏</b><span style="%s;border-radius:4px;padding:0 5px;font-size:11px;white-space:nowrap">%s</span></div>') % (col, bs, bl)
        if st == "cond":
            h += row("주문", "아직 걸지 않음 · %s 넘으면 주문" % f4(S), "#8a94a3")
        h += row("진입", "<b>%s</b>" % f4(E), col)
        h += row("손절", f4(SL), "#f0883e")
        h += row("익절", "%s / %s" % (f4(T1), f4(T2)), "#3fb950")
        h += row("유효", valid, "#d29922")
        if dl:
            h += row("시한", "~%s UTC" % dl, "#d29922")   # 그때까지 조건을 못 채우면 카드가 사라짐 (값은 한 줄로)
        h += row('<span class="mut">확률</span>', '<span class="mut">%s 넘은 뒤 이 자리 도달 60%% · 승률 %s%%(6년 %s건) · 평균 %+.2fR</span>' % (f4(S), ss.get("win", 60), ss.get("n", 131), ss.get("R", 0.32)), "#8a94a3")
        ln = [dict(px=round(E, 4), c=col, dash=[6, 3] if st != "cond" else [1, 4], t="손절가 숏 %s%s" % (f4(E), " (조건 대기)" if st == "cond" else ""), fit=0),
              dict(px=round(SL, 4), c="#f0883e", dash=[6, 4], t="손절가 숏 손절 %s" % f4(SL), fit=0)]
        return h, ln
    return "", []


def _prob(key):
    d = _P(key)
    if "fill_1y" not in d:
        return "체결 26~29% · 승률 36~52%"
    return "체결 %d%% · 승률 %d%%(1년)·%d%%(6년) · 백테스트 %s" % (d["fill_1y"], d["win_1y"], d["win_all"], d.get("_ts", "")[11:16] + " UTC")


def _fast_warn(low_ts):
    """저점 봉 시작 + 13시간(= 저점 뒤 12봉 안 체결) 전이면 급반등 경고 줄"""
    end = low_ts / 1000 + 13 * 3600
    if time.time() < end:
        return ('<div class="row"><span style="color:#f85149">경고</span><span style="color:#f85149">급반등 — 숏 보류 ~%s UTC</span></div>'
                % time.strftime("%m/%d %H:%M", time.gmtime(end)))
    return ""


def _fast_alt(B, low_ts, en, sl0):
    """2026-11-25 사용자 "1.0462(손절가)를 진입가로" → bt_fast_rebound_alt.py: 급반등(저점 뒤 12봉 안 진입가 도달)이면
    원래 진입 대신 원래 손절가에서 숏, 손절 +4%, 익절 3R (6년 50건 평균 +0.17R). 보류 시간 중이거나, 보류 중 진입가에 닿았으면 닿은 뒤 72시간 유효.
    반환: (html, lines) 또는 ("", [])"""
    f4 = lambda x: "%.4f" % x
    if _skip():
        return "", []
    e2 = sl0; s2 = e2 * 1.04; tp2 = e2 - 3 * (s2 - e2); tp1 = e2 - 1.5 * (s2 - e2)   # 2026-11-29 익절 절반 1.5R · 절반 3R
    wend = low_ts + 13 * 3600 * 1000
    now = time.time() * 1000
    ft = next((k["ts"] for k in B if low_ts < k["ts"] < wend and k["h"] >= en), None)
    if ft is None:
        if now >= wend:
            return "", []
        exp = None
    else:
        exp = ft + 73 * 3600 * 1000
        if now > exp:
            return "", []
    st = "wait"
    for k in B:
        if ft is None or k["ts"] < ft:
            continue
        if st == "wait" and k["h"] >= e2:
            st = "in"
        if st == "in":
            if k["h"] >= s2:
                return "", []
            if k["l"] <= tp2:
                return "", []
    col = "#ff7b72"
    row = lambda a, b, c="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % c) if c else "", b)
    badge = '<span style="background:%s;color:#0d1117;border-radius:4px;padding:0 5px;font-size:11px;font-weight:700;white-space:nowrap">%s</span>' % (col, "진입가 도달" if st == "in" else "주문 가능")
    h = ('<div style="margin-top:6px;border-top:1px dashed #30363d;padding-top:6px;display:flex;justify-content:space-between;align-items:center">'
         '<b style="color:%s;white-space:nowrap">급반등 숏</b>%s</div>') % (col, badge)
    h += row("진입", "<b>%s</b>" % f4(e2), col)
    h += row("손절", f4(s2), "#f0883e")
    h += row("익절", "%s / %s" % (f4(tp1), f4(tp2)), "#3fb950")
    if exp:
        h += row("유효", "~%s UTC" % time.strftime("%m/%d %H:%M", time.gmtime(exp / 1000)), "#d29922")
    else:
        h += row("유효", "~%s UTC · 그 전에 %s 닿으면 닿은 뒤 72시간" % (time.strftime("%m/%d %H:%M", time.gmtime(wend / 1000)), f4(en)), "#d29922")
    fa = _J().get("fast_alt") or {}
    h += row('<span class="mut">확률</span>', '<span class="mut">급반등 때 체결 53%% · 승률 %s%%(6년 %s건) · 평균 %+.2fR</span>' % (fa.get("win", 59), fa.get("n", 39), fa.get("R", 0.34)), "#8a94a3")
    ln = [dict(px=round(e2, 4), c=col, dash=[6, 3], t="급반등 숏 %s" % f4(e2), fit=1),
          dict(px=round(s2, 4), c="#f0883e", dash=[6, 4], t="급반등 숏 손절 %s" % f4(s2), fit=0)]
    return h, ln


def _held_short(B):
    """2026-11-23: 하락 추세에서 나온 숏 재진입 신호를 추세가 엇갈려도 저점 깨짐·72시간 전까지 유지 (백테스트와 같은 규칙)"""
    Bd = [k for k in B if k.get("done", True)]
    n = len(Bd)
    if n < 260:
        return None
    C = [k["c"] for k in Bd]
    e20, e50, e200 = _ema(C, 20), _ema(C, 50), _ema(C, 200)
    best = None
    for t in range(max(250, n - 80), n):
        if not (e20[t] < e50[t] and C[t] < e200[t]):
            continue
        i = min(range(t - 47, t), key=lambda j: Bd[j]["l"]); L = Bd[i]["l"]
        if Bd[t]["l"] < L or C[t] < L * 1.01:
            continue
        H = max(Bd[j]["h"] for j in range(i - 48, i + 1))
        if (H - L) / L < 0.04:
            continue
        if best is None or i != best[1]:
            best = (t, i, L, H)
    if not best:
        return None
    t, i, L, H = best
    P = _P("short")
    en = L + P["f"] * (H - L); sl = H * (1 + P["b"]); r = sl - en; tp = en - P["tp"] * r
    exp = Bd[t]["ts"] / 1000 + 3600 + 72 * 3600
    st = "open"; fts = None; ets = None
    rest = B[t + 1:]
    for j, k in enumerate(rest):
        if k["l"] < L:
            st = "dead"; break
        if k["h"] >= en:
            st = "filled"; fts = k["ts"]
            # 2026-11-24 사용자 "바로 업데이트 되게": 체결 뒤 손절·익절에 닿으면 끝난 주문으로 처리 (같은 봉은 손절 먼저 — 보수적)
            for kk in rest[j:]:
                if kk["h"] >= sl:
                    st = "stopped"; ets = kk["ts"]; break
                if kk["l"] <= tp:
                    st = "tp"; ets = kk["ts"]; break
            break
    if st == "open" and time.time() > exp:
        st = "expired"
    return dict(L=L, H=H, en=en, sl=sl, tp=tp, exp=exp, st=st, low_ts=Bd[i]["ts"], fill_ts=fts, end_ts=ets)


def _reentry(bars, price, look=48, orders=None):
    """2026-11-29 규칙 최적화: 250일 최저가 뒤 45일 안이면 숏 재진입 대신 '쉼', 손절가 숏은 항상 덧붙임"""
    B = [k for k in bars if k]
    try:
        j = _J(); px = j.get("low_px")
        if px:
            lo = min(B, key=lambda k: k["l"])
            if lo["l"] < px:
                _LOW.update(ts=lo["ts"], px=lo["l"])      # 매시간 백테스트 전에 새 최저가가 나오면 바로 반영
    except Exception:
        pass
    h, ln = _reentry0(bars, price, look, orders)
    sk = _skip()
    if sk and ("숏 재진입" in h or "급반등" in h or "직전 숏" in h):
        row = lambda a, b, c="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % c) if c else "", b)
        h = _skip_html(sk, row)
        try:   # 2026-11-29 사용자 "이것도 추가해야지": 쉼 상태에서도 추세 줄 표시
            if len(B) >= 210:
                cl = [k["c"] for k in B]
                e20, e50, e200 = _ema(cl, 20)[-1], _ema(cl, 50)[-1], _ema(cl, 200)[-1]
                tr = "하락" if (e20 < e50 and price < e200) else ("상승" if (e20 > e50 and price > e200) else "엇갈림")
                pass   # 2026-12-04 쉼 동안 추세 줄 뺌
        except Exception:
            pass
        ln = [x for x in ln if "재진입" not in x.get("t", "") and "급반등" not in x.get("t", "")]
    try:
        sh, sl = _stop_short(B)
    except Exception as e:
        sh, sl = '<div class="mut">손절가 숏 오류: %s</div>' % e, []
    return h + sh, ln + sl


def _reentry0(bars, price, look=48, orders=None):
    """2026-11-20 사용자 "반등 후 추세에 맞는 재진입가": 추세 방향으로만. 하락 추세 → 반등 끝(하락 파동 0.618 되돌림)에서 숏,
    상승 추세 → 눌림 끝(상승 파동 0.618 되돌림)에서 롱. 손절 0.786 너머 1%, 익절 절반 1.5R · 절반 3R(10-24 지정)."""
    f4 = lambda x: "%.4f" % x
    MUT = "#8a94a3"
    row = lambda a, b, col="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % col) if col else "", b)
    B = [k for k in bars if k]
    if len(B) < 210:
        return "", []
    cl = [k["c"] for k in B]
    e20, e50, e200 = _ema(cl, 20)[-1], _ema(cl, 50)[-1], _ema(cl, 200)[-1]
    dn = e20 < e50 and price < e200
    up = e20 > e50 and price > e200
    head = '<div class="mut" style="margin-top:6px;border-top:1px solid #30363d;padding-top:4px">추세 재진입 (반등·눌림)</div>'
    if not dn and not (up and _P("long").get("enabled")):
        hs = _held_short(B)
        if hs and hs["st"] in ("open", "filled"):
            col = "#e5534b"
            fil = hs["st"] == "filled"
            badge = '<span style="background:%s;color:#0d1117;border-radius:4px;padding:0 5px;font-size:11px;font-weight:700;white-space:nowrap">%s</span>' % (col, "진입가 도달" if fil else "주문 유지")
            html = ('<div style="margin-top:6px;border-top:1px solid #30363d;padding-top:6px;display:flex;justify-content:space-between;align-items:center">'
                    '<b style="color:%s;white-space:nowrap">숏 재진입</b>%s</div>') % (col, badge)
            html += row("진입", '<b>%s</b> <span class="mut">%+.1f%%</span>' % (f4(hs["en"]), (hs["en"] / price - 1) * 100), col)
            html += row("손절", f4(hs["sl"]), "#f0883e")
            html += row("익절", f4(hs["tp"]), "#3fb950")
            if not fil:
                html += row("유효", "~%s UTC" % time.strftime("%m/%d %H:%M", time.gmtime(hs["exp"])), "#d29922")
                html += row("취소", "저점 %s ↓ 또는 유효 마감" % f4(hs["L"]), MUT)
            html += row('<span class="mut">추세</span>', '<span class="mut">%s · 추세 엇갈려도 유지</span>' % ("상승" if up else "엇갈림"), MUT)
            fw = "" if fil else _fast_warn(hs["low_ts"])
            if fw:
                html = html.replace(">주문 유지<", ">급반등 보류<") + fw
            html += row('<span class="mut">확률</span>', '<span class="mut">%s</span>' % _prob("short"), MUT)
            ah, al = _fast_alt(B, hs["low_ts"], hs["en"], hs["sl"])
            html += ah
            if fil:
                return html, [dict(px=round(hs["sl"], 4), c="#f0883e", dash=[6, 4], t="숏 재진입 손절 %s%s" % (f4(hs["sl"]), " = 급반등 숏 진입" if al else ""), fit=0)] + al[1:]
            same = [o for o in (orders or []) if abs(float(o.get("px") or 0) / hs["en"] - 1) < 0.003]
            if same:
                html += row("주문", "OKX %s 대기 중" % f4(float(same[0]["px"])), MUT)
                return html, al
            return html, [dict(px=round(hs["en"], 4), c=col, dash=[6, 3], t="숏 재진입 %s (유지)" % f4(hs["en"]), fit=1),
                          dict(px=round(hs["sl"], 4), c="#f0883e", dash=[6, 4], t="숏 재진입 손절 %s%s" % (f4(hs["sl"]), " = 급반등 숏 진입" if al else ""), fit=0)] + al[1:]
        msg = "상승 · 롱 재진입은 백테스트 손실이라 안 냄" if up else "엇갈림 · 재진입 없음"
        out = head + row("추세", '<span class="mut">%s</span>' % msg)
        if hs and hs["st"] in ("stopped", "tp") and hs.get("end_ts"):
            out += row("직전", '<span class="mut">숏 %s 종료(%s) %s UTC</span>' % (
                f4(hs["en"]), "손절" if hs["st"] == "stopped" else "익절",
                time.strftime("%m/%d %H:%M", time.gmtime(hs["end_ts"] / 1000))), MUT)
        return out, []
    W = B[-look:]
    if dn:
        i = min(range(len(W)), key=lambda j: W[j]["l"]); L = W[i]["l"]
        gi = len(B) - len(W) + i
        H = max(k["h"] for k in B[max(0, gi - 48):gi + 1])
        ev = next((k for k in B[gi + 1:] if k["c"] > L * 1.01), None)
        rng = H - L
        P = _P("short")
        en = L + P["f"] * rng; sl = H * (1 + P["b"])
        r = sl - en; t1 = en - P["tp"] * r; t2 = None
        nm, col, sg = "숏", "#e5534b", -1
    else:
        i = max(range(len(W)), key=lambda j: W[j]["h"]); H = W[i]["h"]
        gi = len(B) - len(W) + i
        L = min(k["l"] for k in B[max(0, gi - 48):gi + 1])
        ev = next((k for k in B[gi + 1:] if k["c"] < H * 0.99), None)
        rng = H - L
        P = _P("long")
        en = H - P["f"] * rng; sl = L * (1 - P["b"])
        r = en - sl; t1 = en + P["tp"] * r; t2 = None
        nm, col, sg = "롱", "#1fb57f", 1
    # 2026-11-21 사용자 "깔끔하게 다시 만들어줘": 제목에 방향·상태 배지, 줄 이름은 두 글자, 값은 한 줄에 들어가게
    gap = (en / price - 1) * 100
    if ev:
        badge = '<span style="background:%s;color:#0d1117;border-radius:4px;padding:0 5px;font-size:11px;font-weight:700;white-space:nowrap">주문 가능</span>' % col
    else:
        badge = '<span style="border:1px solid #d29922;color:#d29922;border-radius:4px;padding:0 5px;font-size:11px;white-space:nowrap">확인 대기</span>'
    html = ('<div style="margin-top:6px;border-top:1px solid #30363d;padding-top:6px;display:flex;justify-content:space-between;align-items:center">'
            '<b style="color:%s;white-space:nowrap">%s 재진입</b>%s</div>') % (col, nm, badge)
    html += row("진입", '<b>%s</b> <span class="mut">%+.1f%%</span>' % (f4(en), gap), col)
    html += row("손절", f4(sl), "#f0883e")
    html += row("익절", f4(t1), "#3fb950")
    if ev:
        html += row("유효", "~%s UTC" % time.strftime("%m/%d %H:%M", time.gmtime(ev["ts"] / 1000 + 3600 + 72 * 3600)), "#d29922")
    else:
        html += row("확정", "1H 종가 %s %s" % (f4(L * 1.01 if dn else H * 0.99), "↑" if dn else "↓"), "#d29922")
    html += row("취소", "%s %s %s" % ("저점" if dn else "고점", f4(L if dn else H), "↓" if dn else "↑"), MUT)
    fw = _fast_warn(B[gi]["ts"]) if dn else ""
    if fw:
        html = html.replace(">주문 가능<", ">급반등 보류<").replace(">확인 대기<", ">급반등 보류<") + fw
    html += row('<span class="mut">확률</span>', '<span class="mut">%s</span>' % _prob("short" if dn else "long"), MUT)
    ah, al = _fast_alt(B, B[gi]["ts"], en, sl) if dn else ("", [])
    html += ah
    same = [o for o in (orders or []) if abs(float(o.get("px") or 0) / en - 1) < 0.003]
    if same:
        html += row("주문", 'OKX %s 대기 중' % f4(float(same[0]["px"])), MUT)
        return html, al
    lines = [dict(px=round(en, 4), c=col, dash=[6, 3] if ev else [1, 4], t="%s 재진입 %s (%s)" % (nm, f4(en), "추세" if ev else "예상 · 반등 확인 전"), fit=1),
             dict(px=round(sl, 4), c="#f0883e", dash=[6, 4], t="%s 재진입 손절 %s%s" % (nm, f4(sl), " = 급반등 숏 진입" if al else ""), fit=0)]
    return html, lines + al[1:]


def _view(h1, cur, price, tl=0.0):
    f4 = lambda x: "%.4f" % x
    row = lambda a, b, col="": '<div class="row"><span>%s</span><span%s>%s</span></div>' % (a, (' style="color:%s"' % col) if col else "", b)
    UP, DN, TP, SLc, MUT = "#1fb57f", "#e5534b", "#3fb950", "#f0883e", "#8a94a3"
    E = _ema([c["c"] for c in h1], 20)[-1]; A = _atr(h1)[-1]
    lv = [E - k * A for k in KS]; tps = [e + TP_ATR * A for e in lv]; sl = lv[0] * (1 - SL_PCT / 100.0)
    lo_now = min(price, cur["l"]) if cur else price
    dist = SL_PCT / 100.0
    lev = next((v for v in (20, 15, 10, 8, 5, 3) if 1.0 / v - 0.005 >= dist * 1.3), 2)
    lines = []
    # 2026-11-10 "이것도 길다, 짧게": 진입→익절 한 줄씩, 설명 문장 삭제
    half = bool(tl and tl > tps[0] * 1.05)
    html = row("<b>롱</b> 각 30%% · %d배" % lev, '<span class="mut">진입 → 익절</span>', MUT)
    for z in range(3):
        hit = lo_now <= lv[z]
        html += row("%d차%s" % (z + 1, " ✓" if hit else ""), '%s <span class="mut">→</span> <span style="color:%s">%s</span>' % (f4(lv[z]), TP, f4(tps[z])), UP)
        pass  # 2026-11-20 "차트에서 없애줘": 반등 롱 선 차트 표시 끔 (카드는 유지)
        # lines.append(dict(px=round(lv[z], 4), c=UP, dash=[3, 3], t="반등 롱 %d차 %s" % (z + 1, f4(lv[z])), fit=1))
    if half:
        html += row("나머지 ½", "%.2f" % tl, TP)
    html += row("손절", f4(sl), SLc)
    # lines.append(dict(px=round(sl, 4), c=SLc, dash=[6, 4], t="반등 롱 손절 %s" % f4(sl), fit=0))
    html += row('<span class="mut">1차까지</span>', '<span class="mut">%+.1f%% · 시한 72h</span>' % ((lv[0] / price - 1) * 100), MUT)
    try:
        rp = replay(h1)
    except Exception:
        rp = []
    if rp:
        r = rp[-1]; t = time.strftime("%m/%d %H:%M", time.gmtime(r["ts"] / 1000))
        if r["kind"] == "open":
            u = r["pnl"] + sum((price / r["fills"][z] - 1 - FEE) / 3 * 100 for z in range(3) if r["fills"][z] is not None and not r["done"][z])
            txt = "미결 %+.1f%%" % u
        else:
            txt = "%s %+.1f%%" % ({"tp": "익절", "sl": "손절", "to": "시한 정리"}[r["kind"]], r["pnl"])
        html += row('<span class="mut">최근</span>', '<span class="mut">%s · %s</span>' % (t, txt), MUT)
    return dict(html=html, lines=lines, dir=1, why="", lv=lv, tp=tps, sl=sl, atr=A, ema=E)
