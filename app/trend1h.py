# 2026-12-07 사용자 "1시간봉도 백테스트 해서 만들어 줄 수 있어?"
#   1시간봉 하락 추세 숏(꺾임 확인) 자리. 규칙·백테스트 숫자는 trend1h_params.json.
#   15분봉 칸과 같은 '되돌림 지정가' 규칙은 미래를 모르는 조건으로 다시 계산하니 1시간봉에서 기대값이 없어 쓰지 않음.
#   롱은 어떤 방식도 최근 1년 손실이라 자리를 내지 않음. EMA 는 hist_1H.json 꼬리로 예열(시간당 한 번 읽음).
import json, os, time
BASE = os.path.dirname(os.path.abspath(__file__))
_HK = {"h": None, "v": []}


def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o


def _hist():
    h = time.strftime("%Y%m%d%H", time.gmtime())
    if _HK["h"] != h:
        try:
            d = json.load(open(os.path.join(BASE, "hist_1H.json"), encoding="utf-8"))
            _HK["v"] = [dict(ts=int(x["ts"]), h=float(x["h"]), l=float(x["l"]), c=float(x["c"])) for x in d[-1500:]]
        except Exception:
            pass
        _HK["h"] = h
    return _HK["v"]


def calc(B, live, price, s):
    """B: 마감된 1시간봉(오래된 것부터), live: 진행 중 봉(없으면 None), s: 규칙 값.
    돌려주는 값: dict(tr=추세, st=상태, …). 백테스트와 같은 순서로 판정."""
    n = len(B)
    C = [b["c"] for b in B]; H = [b["h"] for b in B]; L = [b["l"] for b in B]
    e20, e50, e200 = _ema(C, 20), _ema(C, 50), _ema(C, 200)
    i = n - 1
    tr = -1 if (e20[i] < e50[i] and C[i] < e200[i]) else (1 if (e20[i] > e50[i] and C[i] > e200[i]) else 0)
    out = dict(tr=tr, st="none", e20=e20[i], e50=e50[i], e200=e200[i])
    V, look, b, k, cap = int(s["V"]), int(s["look"]), float(s["b"]), float(s["k"]), float(s["cap"])
    for j in range(n - 1, n - V - 1, -1):   # 신호 봉 j 의 주문은 그 뒤 V봉 동안 유효
        if j < look + 1:
            break
        if not (e20[j] < e50[j] and C[j] < e200[j]):
            continue
        if not (max(H[j - look + 1:j + 1]) >= e20[j] and C[j] < L[j - 1] and C[j] < e20[j]):
            continue
        sl = max(H[j - look:j + 1]) * (1 + b); en = C[j]; rp = (sl - en) / en
        if rp <= 0 or rp > cap:
            continue
        tp = en - k * (sl - en)
        st = "wait"; fill = None
        seq = [(H[m], L[m]) for m in range(j + 1, n)]
        if live:
            seq.append((max(live["h"], price), min(live["l"], price)))
        elif price:
            seq.append((price, price))
        for q, (hi, lo) in enumerate(seq):
            if fill is None:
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
        out.update(st=st, en=en, sl=sl, tp=tp, sig_ts=B[j]["ts"], until=B[j]["ts"] + (V + 1) * 3600000)
        return out
    if tr < 0:   # 신호 없음: 다음 신호 조건 미리보기
        hi = max(H[i], live["h"] if live else H[i], price or H[i])
        out.update(st="watch", pulled=hi >= e20[i], trig=min(L[i], e20[i]))
    return out


def view(X, price, row):
    UP, TPC, SLC, MUT, DN = "#1fb57f", "#3fb950", "#f0883e", "#8a94a3", "#e5534b"
    try:
        P = json.load(open(os.path.join(BASE, "trend1h_params.json"), encoding="utf-8"))
        s = P["short"]
    except Exception:
        return "", []
    try:
        import plan15
        bars = plan15._h1(X)
    except Exception:
        bars = X.candles("1H")
    done = [b for b in bars if b and b.get("done", True)]
    live = ([b for b in bars if b and not b.get("done", True)] or [None])[-1]
    if len(done) < 60:
        return "", []
    t0 = done[0]["ts"]
    B = [b for b in _hist() if b["ts"] < t0] + done
    if len(B) < 260:
        return "", []
    v = calc(B, live, price, s)
    html = '<div style="margin-top:8px;border-top:1px solid #30363d;padding-top:6px">'
    lines = []
    st = v["st"]
    if st == "none":
        if v["tr"] > 0:
            return html + row("<b>1시간봉 상승 추세</b>", '<span class="mut">롱 자리 없음 · 백테스트 미달</span>', MUT) + "</div>", lines
        return html + row("<b>1시간봉 추세</b>", '<span class="mut">엇갈림 · 자리 없음</span>', MUT) + "</div>", lines
    html += '<div class="row"><span><b style="color:%s">하락 추세 숏</b></span><span class="mut">1시간봉</span></div>' % DN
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
    lines += [dict(px=round(en, 4), c=DN, dash=[4, 3], t="1시간 숏 진입 %.4f" % en, fit=0),
              dict(px=round(sl, 4), c=SLC, dash=[2, 2], t="1시간 숏 손절 %.4f" % sl, fit=0),
              dict(px=round(tp, 4), c=TPC, dash=[4, 3], t="1시간 숏 익절 %.4f" % tp, fit=0)]
    return html, lines
