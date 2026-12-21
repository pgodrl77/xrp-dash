# 2026-10-19: 스마트머니 도구 — FVG(공정가치 갭)와 전일 고점·저점(PDH/PDL)
# FVG: 봉 3개 중 1번 고가 < 3번 저가 = 상승 FVG(빈 구간 = 1번 고가~3번 저가), 반대는 하락 FVG
#      이후 가격이 구간을 끝까지 메웠으면 제외, 일부만 메웠으면 남은 부분만 유지. C.E. = 남은 구간 중앙

def fvgs(cs, min_pct=0.0008, keep=8):
    out = []
    for i in range(2, len(cs)):
        a, c = cs[i - 2], cs[i]
        if c["l"] > a["h"]:
            out.append(["bull", a["h"], c["l"], i])
        elif c["h"] < a["l"]:
            out.append(["bear", c["h"], a["l"], i])
    res = []
    for kind, lo, hi, i in out:
        later = cs[i + 1:]
        if kind == "bull":
            mn = min([x["l"] for x in later] + [hi])
            if mn <= lo:
                continue
            hi = min(hi, mn)
        else:
            mx = max([x["h"] for x in later] + [lo])
            if mx >= hi:
                continue
            lo = max(lo, mx)
        if (hi - lo) / lo < min_pct:
            continue
        res.append(dict(kind=kind, lo=round(lo, 5), hi=round(hi, 5), ce=round((lo + hi) / 2, 5), i=i - 1, ts=cs[i - 1]["ts"]))
    return res[-keep:]

def pdhl(c1d):
    done = [c for c in c1d if c["done"]]
    if not done:
        return None, None
    return done[-1]["h"], done[-1]["l"]


def sweep_double(cs, dn_levels, up_levels, look=16, tol=0.002, min_usd=3e5, gap=12):
    """2026-10-19: 청산 물량 자리 스윕 → 쌍바닥(쌍봉) → 되돌림 확정.
    bull: 최근 look 봉 최저점이 롱 청산 물량 자리를 찌르고(0.15% 안쪽까지), 그 근처(tol)에서 바닥 2번 이상,
          이후 종가가 바닥 봉들의 고점과 물량 자리 위로 마감하면 확정. bear는 반대(숏 청산 물량, 쌍봉).
    반환: kind, level, usd, p1, p2, i1, i2, ic(확정 봉), conf, ts, inv(무효선), broken"""
    done = [c for c in cs if c["done"]]
    n = len(done)
    if n < look + 2:
        return None
    seg = list(range(n - look, n))
    out = []
    for bull in (True, False):
        ext = (lambda c: c["l"]) if bull else (lambda c: c["h"])
        mi = (min if bull else max)(seg, key=lambda i: ext(done[i]))
        m = ext(done[mi])
        if bull:
            lv = [(p, v) for p, v in dn_levels if v >= min_usd and m <= p * 1.0015 and m >= p * 0.985]
        else:
            lv = [(p, v) for p, v in up_levels if v >= min_usd and m >= p * 0.9985 and m <= p * 1.015]
        if not lv:
            continue
        p, v = min(lv, key=lambda z: abs(z[0] - m))
        bots = [i for i in seg if (ext(done[i]) <= m * (1 + tol) if bull else ext(done[i]) >= m * (1 - tol))]
        if len(bots) < 2 or bots[-1] - bots[0] > gap:
            continue
        i1, i2 = bots[0], bots[-1]
        edge = max(done[i]["h"] for i in bots) if bull else min(done[i]["l"] for i in bots)
        conf = [i for i in range(i2 + 1, n) if ((done[i]["c"] > edge and done[i]["c"] > p) if bull else (done[i]["c"] < edge and done[i]["c"] < p))]
        if not conf:
            continue
        ic = conf[0]
        broken = any(((done[i]["c"] < m) if bull else (done[i]["c"] > m)) for i in range(ic + 1, n))
        out.append(dict(kind="bull" if bull else "bear", level=p, usd=v, p1=ext(done[i1]), p2=ext(done[i2]), i1=i1, i2=i2,
                        ic=ic, conf=done[ic]["c"], ts=done[ic]["ts"], inv=m, broken=broken))
    return max(out, key=lambda d: d["ic"]) if out else None


def trend_sig_ok(done, i, b, t1, t4, look=48, near=0.007):
    """2026-10-19: 15분 추세선 전환 신호 거르기 (10/19 13:15 1.3123 매수 실패 사례 반영)
    ① 1시간·4시간 추세가 모두 같은 방향  ② 매수는 최근 12시간 고점이 0.7% 안 위에 있으면 저항 근접으로 제외(이미 뚫었으면 통과), 매도는 반대"""
    if t1 != b or t4 != b:
        return False, "1시간·4시간 추세 불일치"
    seg = done[max(0, i - look):i]
    if not seg:
        return True, ""
    c = done[i]["c"]
    if b == 1:
        hh = max(x["h"] for x in seg)
        if 0 < hh / c - 1 < near:
            return False, "위 저항 %.4f 근접" % hh
    else:
        ll = min(x["l"] for x in seg)
        if 0 < 1 - ll / c < near:
            return False, "아래 지지 %.4f 근접" % ll
    return True, ""
