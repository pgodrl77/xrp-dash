# 2026-10-20 오더블록 함정 필터 (사용자 "ㅇㅇ")
# 강한 자리 = 4시간봉 오더블록: 강한 하락(상승) 직전 마지막 양봉(음봉), 아직 종가로 뚫리지 않은 것
# 신호가 강한 자리 안이면 확인, 아니고 위(아래)에 강한 자리가 있으면 "함정 주의 + 진짜 자리" 표시

def zones(cs, k=1.5, n=3):
    d = [c for c in cs if c["done"]]
    if len(d) < 20:
        return [], []
    sup, dem = [], []
    for i in range(1, len(d) - n):
        c = d[i]
        rng = [x["h"] - x["l"] for x in d[max(0, i - 14):i]]
        atr = sum(rng) / len(rng) if rng else c["h"] - c["l"]
        nx = d[i + 1:i + 1 + n]
        # 2026-10-20 (CryptoSoulz 영상): 오더블록 뒤에 갭(FVG, 불균형)이 남아야 진짜 오더블록
        fvg_dn = any(d[j + 1]["h"] < d[j - 1]["l"] for j in range(i + 1, min(i + 1 + n, len(d) - 1)))
        fvg_up = any(d[j + 1]["l"] > d[j - 1]["h"] for j in range(i + 1, min(i + 1 + n, len(d) - 1)))
        if c["c"] > c["o"] and fvg_dn and min(x["c"] for x in nx) < c["l"] - k * atr:
            z = dict(lo=c["o"], hi=c["h"], ts=c["ts"], i=i)
            if not any(x["c"] > z["hi"] for x in d[i + 1:]):          # 종가로 뚫리면 무효
                sup.append(z)
        if c["c"] < c["o"] and fvg_up and max(x["c"] for x in nx) > c["h"] + k * atr:
            z = dict(lo=c["l"], hi=c["o"], ts=c["ts"], i=i)
            if not any(x["c"] < z["lo"] for x in d[i + 1:]):
                dem.append(z)
    return sup, dem

def note(bull, price, c4h):
    sup, dem = zones(c4h)
    if bull:
        inside = [z for z in dem if z["lo"] * 0.998 <= price <= z["hi"] * 1.002]
        if inside:
            z = inside[-1]
            return "강한 자리 확인 (4시간 수요 %.4f~%.4f)" % (z["lo"], z["hi"])
        below = sorted([z for z in dem if z["hi"] < price and z["hi"] > price * 0.98], key=lambda z: -z["hi"])
        if below:
            z = below[0]
            return "⚠ 함정 주의 — 진짜 롱 자리 %.4f~%.4f (4시간)" % (z["lo"], z["hi"])
    else:
        inside = [z for z in sup if z["lo"] * 0.998 <= price <= z["hi"] * 1.002]
        if inside:
            z = inside[-1]
            return "강한 자리 확인 (4시간 공급 %.4f~%.4f)" % (z["lo"], z["hi"])
        above = sorted([z for z in sup if z["lo"] > price and z["lo"] < price * 1.02], key=lambda z: z["lo"])
        if above:
            z = above[0]
            return "⚠ 함정 주의 — 진짜 숏 자리 %.4f~%.4f (4시간)" % (z["lo"], z["hi"])
    return ""
