# 2026-10-21 사용자: "중간중간 상황 보고 전략 업데이트 — 지정된 익절가·손절가가 맞는지 모든 청산 물량까지 반영해 확인"
# 보유 포지션의 익절·손절을 지금 데이터(청산 물량, 4시간 공급·수요, 일봉 EMA, RSI 과열 가격, 1시간 변동폭·스윙)로 다시 계산해
# 권장값과 비교한다. 순수 계산만 (알림은 xrp_alert 가 보냄)

def _atr(cs, n=14):
    d = [c for c in cs if c["done"]][-n:]
    return sum(c["h"] - c["l"] for c in d) / len(d)

def _rsi_px(cl, R, n=14):
    g = l = 0.0
    for i in range(1, n + 1):
        ch = cl[i] - cl[i - 1]; g += max(ch, 0); l += max(-ch, 0)
    g /= n; l /= n
    for i in range(n + 1, len(cl)):
        ch = cl[i] - cl[i - 1]
        g = (g * (n - 1) + max(ch, 0)) / n; l = (l * (n - 1) + max(-ch, 0)) / n
    rs = R / (100 - R)
    if R >= 50:
        return cl[-1] + max(rs * l * (n - 1) - g * (n - 1), 0)
    return cl[-1] - max(g * (n - 1) / rs - l * (n - 1), 0)

def check(X, hold, price):
    import liq, ob
    lg = hold.get("dir", "long") == "long"
    sg = 1 if lg else -1
    c1h, c4h, c1d = X.candles("1H"), X.candles("4H"), X.candles("1Dutc")
    a1 = _atr(c1h)
    up, dn = liq.clusters(price)
    sup, dem = ob.zones(c4h)
    cl1d = [c["c"] for c in c1d]
    e20d, e50d = X.ema(cl1d, 20)[-1], X.ema(cl1d, 50)[-1]
    walls = []   # (가격, 이름) — 익절 방향의 막힘 자리
    for p_, v in (up if lg else dn):
        if v >= 1e6 and (p_ - price) * sg > 0:
            walls.append((p_, "청산 %.1f백만" % (v / 1e6)))
    for z in (sup if lg else dem):
        edge = z["lo"] if lg else z["hi"]
        if (edge - price) * sg > 0:
            walls.append((edge, "4시간 %s %.4f~%.4f" % ("공급" if lg else "수요", z["lo"], z["hi"])))
    for e, nm in ((e20d, "일봉 EMA20"), (e50d, "일봉 EMA50")):
        if (e - price) * sg > 0:
            walls.append((e, nm))
    walls = sorted(walls, key=lambda w: (w[0] - price) * sg)
    walls = [w for w in walls if abs(w[0] / price - 1) <= 0.06]
    tp_now = (max if lg else min)([t["price"] for t in hold.get("tps", [])] or [0])
    rec_tp = None; why_tp = ""
    # 2026-10-21 교훈: 청산 물량은 "막는 벽"이 아니라 가격을 끌어당겨 쓸고 가는 자석 —
    #   익절 기준은 구조적인 벽(4시간 공급·수요, 일봉 EMA)의 바로 앞. 청산 물량은 그 벽보다 앞에 있으면 지나간다고 봄
    hard = [w for w in walls if not w[1].startswith("청산")]
    if hard:
        w = hard[0]
        rec_tp = w[0] * (1 - 0.0008 * sg)              # 구조적 벽 0.08% 앞
        why_tp = w[1]
    r80 = _rsi_px([c["c"] for c in X.candles("15m") if c["done"]], 80 if lg else 20)
    # 손절: 1시간 최근 스윙 저점(고점) − 1시간 변동폭 0.5배, 본전보다 불리하면 본전 유지
    d1 = [c for c in c1h if c["done"]][-12:]
    sw = min(c["l"] for c in d1) if lg else max(c["h"] for c in d1)
    rec_sl = sw - sg * 0.5 * a1
    be = hold["entry"] * (1 + 0.0009 * sg)
    sl_now = hold.get("sl")
    out = dict(price=price, tp_now=tp_now, sl_now=sl_now, rec_tp=rec_tp, why_tp=why_tp, rsi80=r80,
               rec_sl=rec_sl, be=be, atr1h=a1, walls=walls[:4])
    msgs = []
    if rec_tp and tp_now:
        diff = (tp_now - rec_tp) * sg / price * 100
        if diff > 0.25:
            # 2026-10-21: 숏은 익절을 '올려야' 가까워짐 + 진입가보다 불리한 자리면 익절이 아니라 손실 줄이는 청산
            mv = "내리기" if lg else "올리기"
            if (rec_tp - hold["entry"]) * sg > 0:
                msgs.append("익절 %.4f 은 벽(%s) 너머 — %.4f 로 %s 권장" % (tp_now, why_tp, rec_tp, mv))
            else:
                msgs.append("익절 %.4f 까지 가기 전에 벽(%s)에서 반등 가능 — 지금은 진입가(%.4f)보다 불리해 이익 익절이 아님. %.4f 에서 청산하면 손실만 줄임" % (
                    tp_now, why_tp, hold["entry"], rec_tp))
        elif diff < -0.6:
            msgs.append("익절 %.4f 앞에 구조적 벽 없음 — %s 앞 %.4f 까지 올려도 됨 (청산 물량은 쓸고 갈 자리)" % (tp_now, why_tp, rec_tp))
    if sl_now and (rec_sl - sl_now) * sg > 0.003 * price and (rec_sl - be) * sg > 0:
        msgs.append("손절 %.4f → %.4f 로 올리기 가능 (1시간 스윙 %.4f − 변동폭 0.5배)" % (sl_now, rec_sl, sw))
    out["msgs"] = msgs
    return out
