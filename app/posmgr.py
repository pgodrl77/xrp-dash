# -*- coding: utf-8 -*-
# 2026-12-15 사용자 "상황을 보고 얼마까지 내려갈 건가를 확인하고 백테스트를 해서 익절가를 정해줘야지" → "잘 설정해서 업데이트 해봐".
#   내가 실제로 들고 있는 포지션(mypos.json)을 표에 「내 숏/내 롱 · 진행 중」 한 줄로 보여 줌.
#   익절·손절은 포지션을 넣은 그 순간의 상황(1H EMA 추세 · 72시간 고점 대비 낙폭(롱은 저점 대비 상승) · 1H RSI)으로
#   posmgr.json(클라우드 백테스트 표: OKX 1H 2020~2026, 비슷한 상황 하루 1번씩, 48시간 보유, 수수료 포함) 칸을 찾아 한 번 정하고 고정(mypos.json 에 저장).
#   그 뒤로는 바뀌지 않음 — 새 주문 줄처럼 따라 내려가지 않음. 손절·익절에 닿으면 끝남으로 기록하고 표는 원래대로.
import json, os, time
BASE = os.path.dirname(os.path.abspath(__file__))
PF = os.path.join(BASE, "mypos.json")
TF = os.path.join(BASE, "posmgr.json")


def _ema(v, p):
    k = 2.0 / (p + 1); e = v[0]; o = []
    for x in v:
        e = x * k + e * (1 - k); o.append(e)
    return o


def state(bars):
    C = [b["c"] for b in bars]; H = [b["h"] for b in bars]; L = [b["l"] for b in bars]
    e20, e50, e200 = _ema(C, 20)[-1], _ema(C, 50)[-1], _ema(C, 200)[-1]
    d = [0.0] + [C[i] - C[i - 1] for i in range(1, len(C))]
    au = _ema([max(x, 0) for x in d], 27)[-1]; ad = _ema([max(-x, 0) for x in d], 27)[-1]
    rsi = 100 - 100 / (1 + au / max(ad, 1e-12))
    c = C[-1]
    return dict(dn=e20 < e50 and c < e200, up=e20 > e50 and c > e200,
                fall=c / max(H[-73:]) - 1, rise=c / min(L[-73:]) - 1, rsi=rsi)


def lookup(side, s):
    T = json.load(open(TF, encoding="utf-8"))
    sd = -1 if side == "short" else 1
    if (sd < 0 and not s["dn"]) or (sd > 0 and not s["up"]):
        return None, "1H 추세가 포지션 방향과 다름 — 표에 해당 칸 없음"
    f = s["fall"] if sd < 0 else s["rise"]
    for t in T["tab"]:
        if t["side"] == sd and t["f"][0] <= f < t["f"][1] and t["r"][0] <= s["rsi"] < t["r"][1]:
            if not t["best"]:
                return None, "비슷한 상황 %d건에서 손절·익절 조합 모두 이익 없음" % t["n"]
            return t["best"], ""
    return None, "표에 해당 칸 없음"


def item(bars, price):
    """bars: 1시간봉(마감+진행 중). mypos.json 이 없거나 끝났으면 None"""
    try:
        p = json.load(open(PF, encoding="utf-8-sig"))
    except Exception:
        return None
    if not p.get("en") or p.get("closed"):
        return None
    import oneplan
    side = p.get("side", "short"); sh = side == "short"
    if p.get("tp") is None and p.get("sl") is None and not p.get("noedge"):
        s = state(bars); b, why = lookup(side, s)
        base = price
        p.update(base=base, set_t=time.strftime("%m/%d %H:%M", time.gmtime()), st=dict(fall=round(s["fall"], 4), rise=round(s["rise"], 4), rsi=round(s["rsi"], 1)))
        if b:
            p.update(sl=round(base * (1 + b["sl"]) if sh else base * (1 - b["sl"]), 4),
                     tp=round(base * (1 - b["tp"]) if sh else base * (1 + b["tp"]), 4),
                     win=round(b["win"] * 100), ev=round(b["ev"] * 100, 2), n=b["n"])
        else:
            p.update(noedge=why)
        json.dump(p, open(PF, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    nm = "내 숏" if sh else "내 롱"
    if p.get("noedge"):
        return oneplan.item(side, nm, "open", en=p["en"], cond="정리 권장",
                            sub="평단 %.4f · %s → 더 들고 갈 근거 없음, 지금 정리" % (p["en"], p["noedge"]), tag="진행 중")
    # 고정 뒤 닿았는지(설정 시각 이후 1시간봉 + 현재가)
    hit = None
    for b in bars:
        if time.strftime("%m/%d %H:%M", time.gmtime(b["ts"] / 1000 + 3600)) <= p["set_t"]:
            continue
        hi, lo = b["h"], b["l"]
        if (hi >= p["sl"]) if sh else (lo <= p["sl"]):
            hit = "손절"; break
        fin = p.get("tp2") or p.get("tp")
        if fin is not None and ((lo <= fin) if sh else (hi >= fin)):
            hit = "익절"; break
    if hit is None and price:
        if (price >= p["sl"]) if sh else (price <= p["sl"]):
            hit = "손절"
        elif (p.get("tp2") or p.get("tp")) is not None and ((price <= (p.get("tp2") or p["tp"])) if sh else (price >= (p.get("tp2") or p["tp"]))):
            hit = "익절"
    if hit:
        p.update(closed="%s %s" % (hit, time.strftime("%m/%d %H:%M", time.gmtime())))
        json.dump(p, open(PF, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return None
    st = p.get("st") or {}
    # 2026-12-20 사용자 "롱 진입했어": 익절 없이 시간으로 정리하는 포지션도 표시. mypos.json 의 sub·tip 이 있으면 그 글을 쓰고,
    #   until(정리 시각, UTC ms)이 지나면 줄 아래에 "정리 시각 지남 → 지금 정리"를 노란 글씨로 알림(줄은 사용자가 끝났다고 할 때까지 남김)
    over = bool(p.get("until")) and time.time() * 1000 >= p["until"]
    if p.get("sub") is not None:
        sub = ("정리 시각(%s UTC) 지남 → 지금 정리 · " % p.get("until_s", "") if over else "") + p["sub"]
        return oneplan.item(side, nm, "open", en=p["en"], sl=p["sl"], tp=p.get("tp"), tp2=p.get("tp2"), win=p.get("win"),
                            sub=sub, tip=p.get("tip") or "", tag="진행 중", warn=over)
    tip = ("%s UTC 상황(72시간 %s %.1f%% · 1H RSI %.0f)과 비슷한 과거 %d건: 이 손절·익절로 48시간 보유 시 승률 %d%% · 건당 %+.2f%% (그 시점부터). 고정값 — 바꾸지 않음"
           % (p["set_t"], "고점 대비" if sh else "저점 대비", 100 * (st.get("fall") if sh else st.get("rise") or 0), st.get("rsi", 0), p.get("n", 0), p.get("win", 0), p.get("ev", 0)))
    return oneplan.item(side, nm, "open", en=p["en"], sl=p["sl"], tp=p["tp"], tp2=p.get("tp2"), win=p.get("win"),
                        sub=(p.get("split") or "") + "평단 %.4f · %s UTC 고정 · 따라 내리지 마세요 · 익절 뒤 바로 재진입 없음(되돌림 숏·롱 모두 손해) → 표 규칙 신호 기다림" % (p["en"], p["set_t"]), tip=tip + " · 2026-12-15 백테스트: 이 표의 숏이 익절된 1,368건 뒤 되돌림 숏 지정가(+0.5~3%, 손절 1.5~3%, 익절 1.5~5%) 60조합 모두 건당 -0.02% 이하, 익절 직후 롱도 -0.08% 이하", tag="진행 중")
