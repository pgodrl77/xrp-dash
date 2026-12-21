# 2026-12-04 사용자 "반등롱 후 밑에 하락 추세에서 숏 자리, 상승 추세에서 롱 자리 백테스트 해서 차트에 표시하도록 설정"
#   규칙·백테스트 숫자는 trend_params.json (12/04 15분봉으로 변경, 클라우드에서 384조합 비교). 매 요청마다 OKX 15분봉으로 자리를 다시 계산(30초 캐시).
#   2026-12-07: 확률 숫자를 미래를 모르는 방식으로 다시 계산(12/04 계산은 과대평가였음 — trend_params.json 의 fix 참고). 확률 줄에 본전 승률, 건당 손익이 마이너스면 주의 줄.
import json, os, time
_K = {"t": 0, "v": None}

def _m15(X):
    if _K["v"] is not None and time.time() - _K["t"] < 30:
        return _K["v"]
    r = X.get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=15m&limit=300" % X.INST)["data"]
    v = [dict(ts=int(x[0]), h=float(x[2]), l=float(x[3]), c=float(x[4]), done=x[8] == "1") for x in reversed(r)]
    _K.update(t=time.time(), v=v)
    return v
BASE = os.path.dirname(os.path.abspath(__file__))

def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o

def view(bars, price, row, X=None):
    # 2026-12-04 사용자 "15분봉으로 계산": X 가 있으면 OKX 15분봉 300개로 계산
    if X is not None:
        try:
            bars = _m15(X)
        except Exception:
            return "", []
    UP, TP, SL, MUT, DN = "#1fb57f", "#3fb950", "#f0883e", "#8a94a3", "#e5534b"
    try:
        P = json.load(open(os.path.join(BASE, "trend_params.json"), encoding="utf-8"))
    except Exception:
        return "", []
    B = [b for b in bars if b and b.get("done", True)]
    live = [b for b in bars if b and not b.get("done", True)][-1:]   # 2026-12-04 "지나가기 전에 다음 진입자리": 진행 중 봉의 고가·저가도 넣어 새 저점·고점이 나오면 바로 새 자리
    if len(B) < 210:
        return "", []
    C = [b["c"] for b in B]
    e20, e50, e200 = _ema(C, 20)[-1], _ema(C, 50)[-1], _ema(C, 200)[-1]
    tr = -1 if (e20 < e50 and C[-1] < e200) else (1 if (e20 > e50 and C[-1] > e200) else 0)
    html = '<div style="margin-top:8px;border-top:1px solid #30363d;padding-top:6px">'
    lines = []
    if tr == 0:
        return html + row("<b>추세</b>", '<span class="mut">엇갈림 · 자리 없음</span>', MUT) + "</div>", lines
    p = P["short" if tr < 0 else "long"]
    W = (B + live)[-p["N"]:]
    hh, ll = max(b["h"] for b in W), min(b["l"] for b in W)
    if tr < 0:
        en = ll + p["f"] * (hh - ll); sl = hh * (1 + p["b"]); tp = en - p["k"] * (sl - en); ok = en > price
        name, col = "하락 추세 숏", DN
    else:
        en = hh - p["f"] * (hh - ll); sl = ll * (1 - p["b"]); tp = en + p["k"] * (en - sl); ok = en < price
        name, col = "상승 추세 롱", UP
    html += '<div class="row"><span><b style="color:%s">%s</b></span><span class="mut">15분봉</span></div>' % (col, name)
    ll = min(ll, price); hh = max(hh, price)
    if tr < 0:
        en = ll + p["f"] * (hh - ll); sl = hh * (1 + p["b"]); tp = en - p["k"] * (sl - en); ok = en > price
    else:
        en = hh - p["f"] * (hh - ll); sl = ll * (1 - p["b"]); tp = en + p["k"] * (en - sl); ok = en < price
    if False:   # 진행 중 봉이 저점(숏)/고점(롱)을 깸 → 백테스트 규칙상 취소, 봉 마감 뒤 새 자리
        return html + row("상태", '<span class="mut">%s 깨짐 · 봉 마감 뒤 새 자리</span>' % ("저점 %.4f" % ll if tr < 0 else "고점 %.4f" % hh), MUT) + "</div>", lines
    if not ok:
        return html + row("상태", '<span class="mut">진입가 지남 · 다음 봉 대기</span>', MUT) + "</div>", lines
    html += row("진입", "<b>%.4f</b>" % en, col)
    html += row("손절", "%.4f" % sl, SL)
    html += row("익절", "%.4f" % tp, TP)
    # 다음 자리 미리보기: 가격이 익절가까지 가서 새 저점(고점)이 되면 같은 규칙으로 바뀔 진입가
    if tr < 0:
        en2 = tp + p["f"] * (hh - tp); sl2 = hh * (1 + p["b"])
    else:
        en2 = tp - p["f"] * (tp - ll); sl2 = ll * (1 - p["b"])
    if (tr < 0 and tp < price) or (tr > 0 and tp > price):
      html += row('<span class="mut">다음</span>', '<span class="mut">%s %.4f 가면 → 진입 %.4f</span>' % ("저점" if tr < 0 else "고점", tp, en2), MUT)
    html += row('<span class="mut">확률</span>', '<span class="mut">승률 %d%% · 최근 120일 %d%%</span>' % (p["win"], p["win_1y"]), MUT)
    if p.get("be"):   # 본전 승률(수수료 포함) — 한 줄에 넣으면 칸이 넘쳐서 따로
        html += row('<span class="mut">본전</span>', '<span class="mut">승률 %d%%</span>' % p["be"], MUT)
    if "ev" in p:   # 2026-12-07 다시 계산한 숫자: 건당 손익이 마이너스면 빨간 주의
        if min(p.get("ev", 0), p.get("ev_1y", 0)) < 0:
            html += row('<span style="color:%s">주의</span>' % DN, '<span style="color:%s">본전 미달 · 건당 %+.2fR</span>' % (DN, min(p.get("ev", 0), p.get("ev_1y", 0))), DN)
    elif p.get("R_1y", 0) < 0:
        html += row('<span style="color:%s">주의</span>' % DN, '<span style="color:%s">최근 120일 %+.1fR</span>' % (DN, p["R_1y"]), DN)
    html += row('<span class="mut">취소</span>', '<span class="mut">%s %.4f 깨지면 · 24시간</span>' % ("저점" if tr < 0 else "고점", ll if tr < 0 else hh), MUT)
    html += "</div>"
    t = "추세 숏" if tr < 0 else "추세 롱"
    lines += [dict(px=round(en, 4), c=col, dash=[4, 3], t="%s 진입 %.4f" % (t, en), fit=0),
              dict(px=round(sl, 4), c=SL, dash=[2, 2], t="%s 손절 %.4f" % (t, sl), fit=0),
              dict(px=round(tp, 4), c=TP, dash=[4, 3], t="%s 익절 %.4f" % (t, tp), fit=0)]
    return html, lines
