
# 분할 진입 계획 v5 (2026-10-18 사용자 결정: 진입·손절·익절은 모두 15분봉, 1시간봉은 방향 참조)
# 15분 파동 = 15분 슈퍼트렌드 반대색 구간의 마지막 꼭지(숏: 고점) → 그 뒤 극값(숏: 저점)
# 진입: 0.5·0.618 되돌림 + 꼬리 여유, 세 번째는 마지막 꼭지 + 꼬리 여유
# 손절: 마지막 꼭지 + max(1시간 ATR, 15분 ATR 1.5배) (넓게)
# 익절: 첫 번째 = 15분 파동 끝 바로 앞, 두·세 번째 = 1시간 1.272 확장(더 멀면)
def _pnl(notional, entry, exit_):
    return notional * abs(exit_ - entry) / entry

def _lev(cfg, dists, at, p):
    need = max(max(dists + [0.001]) * 1.3, 4 * at / p)
    cap = float(cfg.get("leverage", 20))
    for cand in (20, 15, 10, 8, 5, 3, 2):
        if cand <= cap and 1.0 / cand - 0.005 >= need:
            return cand
    return 2

def split_plan(A, cfg):
    p = A["price"]; at = A["atr1h"]; a15 = A.get("atr15", at / 2)
    bal = float(cfg.get("balance", 0))
    ws = cfg.get("split", [30, 30, 30])
    fm = float(cfg.get("fee_maker", 0.0002)); ft = float(cfg.get("fee_taker", 0.0005))
    down = A["st1h"][0] == -1
    sgn = 1 if down else -1
    # 2026-10-18 사용자 승인("넣어"): 일봉 반대 방향 매매는 손실 한도 2%
    counter = A.get("st1d", (0,))[0] == sgn          # 숏인데 일봉 상승 / 롱인데 일봉 하락
    # 2026-10-25 사용자 요청: 4시간 슈퍼트렌드와 같은 방향의 계획만 (일봉 역방향일 때만 보던 조건을 항상 적용)
    try:
        import xrp_alert as _x
        t4 = _x.supertrend([c for c in _x.candles("4H") if c["done"]])[-1][0]
    except Exception:
        t4 = None
    if t4 is None:
        return dict(text="⏸ 관망 — 4시간 추세 확인 실패, 다음 회차에 다시 계산", entries=[])
    if t4 != -sgn:
        return dict(text="⏸ 관망 — 4시간 추세 반대", entries=[])   # 1시간·4시간 방향 줄은 알림 본문(TT)이 붙임
    top = A.get("last_ext15"); end = A.get("leg15_end")
    if top is None or end is None:
        return dict(text="⏸ 관망\n15분 파동을 아직 못 찾음 — 다음 신호 대기", entries=[])
    rng = (top - end) * sgn
    if rng < 1.5 * a15:
        return dict(text="⏸ 관망\n15분 파동이 너무 작음 — 다음 신호 대기", entries=[])
    r = lambda f: end + sgn * f * rng
    # 세 번째 진입·손절 기준: 15분 첫 번째 고점(가장 최근 꼭지). 두 번째 고점 기준은 시험 후 되돌림
    p2 = A.get("piv15_2")
    anchor = top                                 # 2026-10-18 사용자 확정: 15분 "첫 번째 고점"(가장 최근 꼭지) 기준 — 두 번째 고점(p2)은 미사용
    sl = anchor + sgn * max(at, 1.5 * a15)       # 꼭지들 위로 넉넉히 (꼬리 사냥 방지)
    e1, e2, e3 = r(0.5) + sgn * 0.25 * a15, r(0.618) + sgn * 0.25 * a15, anchor + sgn * 0.1 * a15
    # 2026-10-19 사용자 요청("다 반영"): 청산 물량대·EMA를 숫자에 반영
    # (1) 손절: 손절 근처~세 번째 진입 사이에 청산 물량대(50만 달러 이상)가 있으면 그 물량대 너머 0.4%로 (꼬리 사냥 방지, 원래 손절에서 1시간 ATR 이내까지만)
    # (3) 진입: 진입가 바로 안쪽(0.2% 이내)에 EMA가 있으면 그 EMA보다 깊게
    try:
        import liq as _lq
        lq_up, lq_dn = _lq.clusters(p)
    except Exception:
        lq_up, lq_dn = [], []
    hunt = [k for k, v in (lq_up if down else lq_dn) if v >= 5e5]
    # 2026-10-19 (4): 전일 고점·저점(PDH/PDL)도 유동성 자리로 취급, FVG는 진입에 반영
    fv = []
    try:
        import xrp_alert as _x, smc as _s
        pdh, pdl = _s.pdhl(_x.candles("1Dutc"))
        if pdh:
            hunt.append(pdh if down else pdl)
        fv = _s.fvgs(_x.candles("15m")) + _s.fvgs(_x.candles("1H"))
    except Exception:
        pass
    sl0 = sl
    for _ in range(4):
        hit = [k for k in hunt if (k - e3) * sgn > 0 and (k - sl) * sgn <= 0.006 * sl and (k + sgn * 0.004 * k - sl) * sgn > 0]
        if not hit:
            break
        k = max(hit, key=lambda z: z * sgn)
        new = k + sgn * 0.004 * k
        if (new - sl) * sgn <= 0 or (new - sl0) * sgn > at:
            break
        sl = new
    emas = [A.get(k) for k in ("e20_15", "e50_15", "e20_1h", "e50_1h", "e20_1d", "e50_1d") if A.get(k)]
    def _deep(e):
        for m in sorted(emas, key=lambda z: abs(z - e)):
            if 0 < (m - e) * sgn < 0.002 * e:
                e2_ = m + sgn * 0.25 * a15
                return e2_ if (sl - e2_) * sgn > 0 else e
        return e
    e1, e2 = _deep(e1), _deep(e2)
    # (4) 진입가가 같은 방향 FVG(롱=상승 FVG) 안에 있으면 FVG 중앙(C.E.)이 더 깊을 때 그쪽으로
    same = [g for g in fv if g["kind"] == ("bear" if down else "bull")]
    def _fvg(e):
        for g in same:
            if g["lo"] * 0.9985 <= e <= g["hi"] * 1.0015 and (g["ce"] - e) * sgn > 0 and (sl - g["ce"]) * sgn > 0:
                return g["ce"]
        return e
    e1, e2 = _fvg(e1), _fvg(e2)
    # 2026-10-25 사용자 요청: 익절은 진입마다 손절 거리(R) 기준 절반 1.5R / 절반 3R, 1R 미만 익절은 절대 내지 않음
    def _tps(e):
        R = (sl - e) * sgn
        t1, t2 = e - sgn * 1.5 * R, e - sgn * 3 * R
        assert (e - t1) * sgn >= R and (e - t2) * sgn >= R
        return t1, t2
    side = "숏" if down else "롱"; kind = "short" if down else "long"
    ok = [(nm, e, _tps(e), w) for nm, e, w in zip(("1", "2", "3"), (e1, e2, e3), ws)
          if (e - p) * sgn > p * 0.001 and (sl - e) * sgn > 0]
    if not ok:
        return dict(text="⏸ 관망\n진입가를 이미 지나침 — 추격 금지", entries=[])
    lev = _lev(cfg, [abs(sl - e) / e for _, e, _, _ in ok], at, p)
    L = ["%s %s (15분 · 1시간 %s 추세)" % ("📉" if down else "📈", side, "하락" if down else "상승"),
         "레버리지 %d배" % lev, ""]
    entries = []; loss = gain = 0; tot = 0
    # 2026-10-18 사용자 결정: 주문당 잃는 돈 = 잔고의 risk_pct%(기본 4%), 손절 거리로 금액 역산
    rp = float(cfg.get("risk_pct", 4)) / 100
    if counter:
        rp = min(rp, float(cfg.get("risk_pct_counter", 2)) / 100)
    sizes = []
    for nm, e, t, w in ok:
        n = bal * rp / (abs(sl - e) / e + fm + ft)
        sizes.append(n)
    cap_cost = bal * 0.9                          # 증거금 합계는 잔고의 90% 이내
    tot_cost = sum(n / lev for n in sizes)
    k = min(1.0, cap_cost / tot_cost) if tot_cost else 1.0
    for (nm, e, t, w), n in zip(ok, sizes):
        n *= k; c = n / lev; fee = n * (fm + ft)
        loss += _pnl(n, e, sl) + fee; gain += (_pnl(n, e, t[0]) + _pnl(n, e, t[1])) / 2 - fee; tot += c / bal * 100
        L.append("진입 %.4f" % e)
        L.append("  손절 %.4f / 익절 절반 %.4f (1.5R) · 절반 %.4f (3R)" % (sl, t[0], t[1]))
        entries.append(("%s%s" % (side, nm), e, kind))
    L += ["", "주문 유효 6시간"]
    tp1, tp2 = ok[0][2]                           # 가장 가까운 진입 기준 (지금 진입 알림이 씀)
    return dict(text="\n".join(L), entries=entries, sl=sl, tp1=tp1, tp2=tp2, top=top, end=end)
