import sys
# XRP-USDT-SWAP 알림 봇 (읽기 전용, 주문 없음) — 휴대폰 ntfy 푸시만
# 모든 알림에 추세(1시간 슈퍼트렌드) 기준 매매 계획(숏/롱 진입·익절·손절)을 붙임
import json, time, urllib.request, os, sys, traceback, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from split import split_plan
import liq
import smc
import rsi

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(BASE, "config.json")
STATE = os.path.join(BASE, "state.json")
LOG = os.path.join(BASE, "log.txt")
INST = "XRP-USDT-SWAP"

def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(datetime.datetime.now().strftime("%m-%d %H:%M:%S ") + msg + "\n")

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "xrp-alert"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())

def push(topic, title, body, prio="high", tags="chart_with_upwards_trend"):
    pr = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}.get(prio, 3)
    data = json.dumps({"topic": topic, "title": title, "message": body, "priority": pr,
                       "tags": [tags]}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request("https://ntfy.sh/", data=data, headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=20).read()
    log("PUSH " + title + " | " + body.replace("\n", " / "))

def tp2_(z1, z2, sl):
    """2026-10-24 백테스트 ops/exit_bt: 손절 고정 + 절반 1.5R / 절반 3R"""
    z = (z1 + z2) / 2; r = abs(sl - z); sg = -1 if sl > z else 1
    return (round(z + sg * 1.5 * r, 4), round(z + sg * 3 * r, 4))

def rt_zone(win, sh):
    """2026-10-23 사용자 "15분봉 꺾이고 되돌림 예상해서 진입": 꺾인 다리(최근 고점~저점)의 0.5~0.618 되돌림 가격"""
    hi = max(c["h"] for c in win); lo = min(c["l"] for c in win); rg = hi - lo
    if sh:
        return lo + 0.5 * rg, lo + 0.618 * rg
    return hi - 0.5 * rg, hi - 0.618 * rg

def sweep1h(cs, LOOK=16, TOL=0.002, GAP=12, PRIOR=48):
    """2026-10-23: 1시간봉 쌍봉/쌍바닥 청산 스윕 — 마지막 마감 봉이 확정 봉일 때만 반환 (백테스트 ops/sweep1h_bt 와 같은 판정)"""
    N = len(cs)
    if N < LOOK + PRIOR + 2:
        return None
    seg = range(N - LOOK, N); ic = N - 1
    for bull in (True, False):
        ext = (lambda c: c["l"]) if bull else (lambda c: c["h"])
        m = (min if bull else max)(ext(cs[i]) for i in seg)
        prior = [ext(cs[i]) for i in range(N - LOOK - PRIOR, N - LOOK)]
        if (bull and not m < min(prior)) or (not bull and not m > max(prior)):
            continue
        bots = [i for i in seg if (ext(cs[i]) <= m * (1 + TOL) if bull else ext(cs[i]) >= m * (1 - TOL))]
        if len(bots) < 2 or bots[-1] - bots[0] > GAP or ic <= bots[-1]:
            continue
        i1, i2 = bots[0], bots[-1]
        edge = max(cs[i]["h"] for i in bots) if bull else min(cs[i]["l"] for i in bots)
        cc = cs[ic]["c"]
        if not ((cc > edge) if bull else (cc < edge)):
            continue
        if any(((cs[j]["c"] > edge) if bull else (cs[j]["c"] < edge)) for j in range(i2 + 1, ic)):
            continue
        if any(((cs[j]["c"] < m) if bull else (cs[j]["c"] > m)) for j in range(i2 + 1, ic)):
            continue
        return dict(bull=bull, conf=cc, inv=m, ic=ic, key="%s_%d" % ("bull" if bull else "bear", cs[i1]["ts"]))
    return None

def entry_push(topic, title, body, level, prio="urgent", tags="dart", tol=0.008):
    """2026-10-20 사용자 "실수 알람 보내지 마": 진입 알림 최종 검증 — 실시간 가격이 기준 자리 근처가 아니면 보내지 않고 기록만"""
    try:
        live = float(get("https://www.okx.com/api/v5/market/ticker?instId=" + INST)["data"][0]["last"])
    except Exception as e:
        log("ENTRY BLOCK (가격 확인 실패) %s | %s" % (e, body.replace("\n", " / ")))
        return False
    if not level or abs(live / level - 1) > tol:
        log("ENTRY BLOCK live %.4f level %s | %s" % (live, level, body.replace("\n", " / ")))
        return False
    # 2026-10-21 사용자 "봇 설정이 잘못된 것 같아" + 원칙 "역추세는 안 하기로": 1H·4H 추세가 둘 다 반대면 진입 알림 금지
    try:
        i_s, i_l = body.find("숏"), body.find("롱")
        side = None
        if i_s >= 0 and (i_l < 0 or i_s < i_l): side = "short"
        elif i_l >= 0: side = "long"
        if side:
            d1 = supertrend([k for k in candles("1H") if k["done"]])[-1][0]
            d4 = supertrend([k for k in candles("4H") if k["done"]])[-1][0]
            want = -1 if side == "short" else 1
            if d1 == -want or d4 == -want:   # 2026-10-30 사용자 "우리는 숏 기다리고 있잖아": 4시간 추세 반대도 금지. 2026-10-22: 1시간 추세만 반대여도 진입 알림 금지 (10:30 UTC 역추세 롱 신호가 4H 상승만 보고 통과됨)
                log("ENTRY BLOCK 역추세 %s (1H %d 4H %d) | %s" % (side, d1, d4, body.replace("\n", " / ")))
                push(topic, "XRP 역추세 신호 — 진입 안 함",
                     "%s 신호가 나왔지만 %s 추세가 %s이라 진입하지 않습니다.\n현재 %.4f" % (
                         "숏" if side == "short" else "롱", "1시간" if d1 == -want else "4시간", "상승" if want == -1 else "하락", live), "low", "no_entry")
                return False
    except Exception as e:
        log("TREND FILTER ERR %s" % e)
    push(topic, title, body, prio, tags)
    return True

_CACHE = {}
_TTL = {"15m": 0, "1H": 300, "1Dutc": 3600}   # 위성 데이터 절약: 1시간봉 5분, 일봉 1시간마다만 새로 받음
def candles(bar, inst=INST):
    ck = bar if inst == INST else inst + bar
    t, data = _CACHE.get(ck, (0, None))
    if data is not None and time.time() - t < _TTL.get(bar, 0):
        return data
    d = get("https://www.okx.com/api/v5/market/candles?instId=%s&bar=%s&limit=150" % (inst, bar))["data"]
    d = list(reversed(d))
    data = [dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]), v=float(x[5]), done=x[8] == "1") for x in d]
    _CACHE[ck] = (time.time(), data)
    return data

def ema(vals, n):
    k = 2 / (n + 1); out = []; e = None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k); out.append(e)
    return out

def atr(cs, n=14):
    a = None
    for i, c in enumerate(cs):
        pc = cs[i - 1]["c"] if i else c["c"]
        t = max(c["h"] - c["l"], abs(c["h"] - pc), abs(c["l"] - pc))
        a = t if a is None else (a * (n - 1) + t) / n
    return a

def supertrend(cs, n=14, m=3.0):
    trs = []
    for i, c in enumerate(cs):
        pc = cs[i - 1]["c"] if i else c["c"]
        trs.append(max(c["h"] - c["l"], abs(c["h"] - pc), abs(c["l"] - pc)))
    at = []; a = None
    for t in trs:
        a = t if a is None else (a * (n - 1) + t) / n; at.append(a)
    up = dn = None; trend = 1; res = []
    for i, c in enumerate(cs):
        hl2 = (c["h"] + c["l"]) / 2
        bu, bd = hl2 - m * at[i], hl2 + m * at[i]
        if i:
            pc = cs[i - 1]["c"]
            up = max(bu, up) if pc > up else bu
            dn = min(bd, dn) if pc < dn else bd
            if trend == -1 and c["c"] > dn: trend = 1
            elif trend == 1 and c["c"] < up: trend = -1
        else:
            up, dn = bu, bd
        res.append((trend, up if trend == 1 else dn))
    return res

def analyze(price, c15, c1h, c1d):
    A = dict(price=price)
    for k, cs in (("15", c15), ("1h", c1h), ("1d", c1d)):
        cl = [c["c"] for c in cs]
        A["st" + k] = supertrend([c for c in cs if c["done"]])[-1]   # 2026-10-18: 추세는 마감된 봉 기준만 (진행 중 봉으로 깜빡이지 않게)
        A["e20_" + k] = ema(cl, 20)[-1]
        A["e50_" + k] = ema(cl, 50)[-1]
    A["atr1h"] = atr(c1h)
    last48 = c15[-48:]
    A["lo12"] = min(c["l"] for c in last48)
    A["hi12"] = max(c["h"] for c in last48)
    A["lo6"] = min(c["l"] for c in c15[-24:]); A["hi6"] = max(c["h"] for c in c15[-24:])   # 최근 6시간 꼬리 끝
    sw = c1h[-48:]
    # 가장 최근에 끝난 스윙 구간: (최고점→그 뒤 최저점) 과 (최저점→그 뒤 최고점) 중 끝이 더 늦은 쪽
    hi_i = max(range(len(sw)), key=lambda i: sw[i]["h"]); lo_i = min(range(len(sw)), key=lambda i: sw[i]["l"])
    d_end = min(range(hi_i, len(sw)), key=lambda i: sw[i]["l"])
    u_end = max(range(lo_i, len(sw)), key=lambda i: sw[i]["h"])
    down = d_end >= u_end
    if down: hi, lo = sw[hi_i]["h"], sw[d_end]["l"]
    else: lo, hi = sw[lo_i]["l"], sw[u_end]["h"]
    rng = hi - lo
    if down:
        ret = {r: lo + r * rng for r in (0.236, 0.382, 0.5, 0.618, 0.786)}
        ext = {1.272: hi - 1.272 * rng, 1.618: hi - 1.618 * rng}
    else:
        ret = {r: hi - r * rng for r in (0.236, 0.382, 0.5, 0.618, 0.786)}
        ext = {1.272: lo + 1.272 * rng, 1.618: lo + 1.618 * rng}
    A["fib"] = dict(hi=hi, lo=lo, down=down, ret=ret, ext=ext)
    A["atr15"] = atr(c15)
    s15 = c15[-48:]
    hi_j = max(range(len(s15)), key=lambda i: s15[i]["h"]); lo_j = min(range(len(s15)), key=lambda i: s15[i]["l"])
    d15 = min(range(hi_j, len(s15)), key=lambda i: s15[i]["l"]); u15 = max(range(lo_j, len(s15)), key=lambda i: s15[i]["h"])
    dn15 = d15 >= u15
    if dn15: h15, l15 = s15[hi_j]["h"], s15[d15]["l"]
    else: l15, h15 = s15[lo_j]["l"], s15[u15]["h"]
    r15 = h15 - l15
    ret15 = {r: (l15 + r * r15) if dn15 else (h15 - r * r15) for r in (0.382, 0.5, 0.618)}
    A["fib15"] = dict(hi=h15, lo=l15, down=dn15, ret=ret15)
    # 15분 슈퍼트렌드 반대색 구간(하락추세면 초록, 상승추세면 빨강)의 마지막 고점/저점 = 세력이 한 번 막아 낸 자리
    st15s = supertrend(c15)
    want = 1 if A["st1h"][0] == -1 else -1
    i = len(c15) - 1
    while i >= 0 and st15s[i][0] != want: i -= 1
    j = i
    while j >= 0 and st15s[j][0] == want: j -= 1
    if i >= 0:
        # 그 구간 안의 "마지막" 꼭지(앞뒤 2봉보다 높은 고점 / 낮은 저점) — 구간 최고점이 아니라 마지막으로 막힌 자리
        # 2026-10-18 최소 크기 조건: 바로 앞 저점(고점)에서 15분 ATR 1배 이상 움직여 만든 꼭지만 인정 (작은 출렁임 무시)
        a15m = A["atr15"]
        pivs = []
        for k in range(i, j, -1):
            w = c15[max(0, k - 2):k + 3]
            pre = c15[max(j + 1, k - 12):k + 1]          # 꼭지 직전 최대 12봉(3시간)
            if want == 1 and c15[k]["h"] >= max(c["h"] for c in w) \
                    and c15[k]["h"] - min(c["l"] for c in pre) >= a15m: pivs.append(c15[k]["h"])
            if want == -1 and c15[k]["l"] <= min(c["l"] for c in w) \
                    and max(c["h"] for c in pre) - c15[k]["l"] >= a15m: pivs.append(c15[k]["l"])
            if len(pivs) >= 2: break
        piv = pivs[0] if pivs else None
        A["piv15_2"] = pivs[1] if len(pivs) > 1 else None     # 마지막 꼭지 바로 앞 꼭지(두 번째 고점/저점)
        if piv is None:
            seg = c15[j + 1:i + 1]
            piv = max(c["h"] for c in seg) if want == 1 else min(c["l"] for c in seg)
        A["last_ext15"] = piv
        kk = next((k for k in range(i, j, -1) if (c15[k]["h"] if want == 1 else c15[k]["l"]) == piv), i)
        after = c15[kk:]
        A["leg15_end"] = min(c["l"] for c in after) if want == 1 else max(c["h"] for c in after)
    h = c1h[-72:]   # 최근 3일 1시간봉 스윙 저점·고점 (역추세 진입용 주요 지지·저항)
    A["sw_lo"] = sorted(set(round(h[i]["l"], 4) for i in range(2, len(h) - 2) if h[i]["l"] <= min(x["l"] for x in h[i-2:i+3])))
    A["sw_hi"] = sorted(set(round(h[i]["h"], 4) for i in range(2, len(h) - 2) if h[i]["h"] >= max(x["h"] for x in h[i-2:i+3])))
    return A

def plan(A):
    p = A["price"]; at = A["atr1h"]
    t15, l15 = A["st15"]; t1h, l1h = A["st1h"]; t1d, l1d = A["st1d"]
    lv = [(A["e50_15"], "15분 EMA50"), (A["e20_1h"], "1시간 EMA20"), (A["e50_1h"], "1시간 EMA50"),
          (l15, "15분 슈퍼트렌드"), (l1h, "1시간 슈퍼트렌드")]
    F = A["fib"]
    lv += [(v, "피보 %.3f" % r) for r, v in F["ret"].items() if r >= 0.382]
    if t1h == -1:  # 하락 추세 → 숏
        above = sorted([x for x in lv if x[0] > p * 1.002])
        entry, en = above[0] if above else (p, "현재가")
        nxt = [x for x in above if x[0] > entry * 1.004]
        sl = (nxt[0][0] if nxt else entry + at) + 0.5 * at
        sl = max(sl, entry * 1.008)
        tp1 = A["lo12"] if A["lo12"] < p * 0.996 else p - at
        cands = [x for x in (F["lo"] * 1.0007, F["ext"][1.272]) if x < tp1 * 0.997]
        tp2 = max(cands) if cands else tp1 - at
        rr = (entry - tp1) / (sl - entry)
        head = "📉 하락 추세(1시간) → 숏 계획"
        note = "※ 15분은 반등 중 — 진입가까지 올라올 때 기다리기" if t15 == 1 else ""
        d = "short"
    else:  # 상승 추세 → 롱
        below = sorted([x for x in lv if x[0] < p * 0.998], reverse=True)
        entry, en = below[0] if below else (p, "현재가")
        nxt = [x for x in below if x[0] < entry * 0.996]
        sl = (nxt[0][0] if nxt else entry - at) - 0.5 * at
        sl = min(sl, entry * 0.992)
        tp1 = A["hi12"] if A["hi12"] > p * 1.004 else p + at
        cands = [x for x in (F["hi"] * 0.9993, F["ext"][1.272]) if x > tp1 * 1.003]
        tp2 = min(cands) if cands else tp1 + at
        rr = (tp1 - entry) / (entry - sl)
        head = "📈 상승 추세(1시간) → 롱 계획"
        note = "※ 15분은 조정 중 — 진입가까지 내려올 때 기다리기" if t15 == -1 else ""
        d = "long"
    ar_e = "↑" if d == "short" else "↓"; ar_t = "↓" if d == "short" else "↑"
    txt = "%s\n진입      %.4f %s  %s\n손절      %.4f %s\n1차 익절  %.4f %s\n2차 익절  %.4f %s\n손익비    %.1f : 1" % (
        head, entry, ar_e, en, sl, ar_e, tp1, ar_t, tp2, ar_t, rr)
    txt += "\n피보(%s %.4f→%.4f): 0.382 %.4f · 0.5 %.4f · 0.618 %.4f · 1.272 %.4f" % (
        "하락" if F["down"] else "상승", F["hi"] if F["down"] else F["lo"], F["lo"] if F["down"] else F["hi"],
        F["ret"][0.382], F["ret"][0.5], F["ret"][0.618], F["ext"][1.272])
    if note: txt += "\n" + note
    if rr < 1.5: txt += "\n⚠ 손익비 낮음 — 관망 권장"
    return dict(dir=d, entry=entry, sl=sl, tp1=tp1, tp2=tp2, rr=rr, text=txt)

def ind(A):
    f = lambda t: "초록" if t == 1 else "빨강"
    return "슈퍼트렌드\n15분  %s %.4f\n1시간 %s %.4f\n일봉  %s %.4f" % (
        f(A["st15"][0]), A["st15"][1], f(A["st1h"][0]), A["st1h"][1], f(A["st1d"][0]), A["st1d"][1])

def score_sweep(bu, usd, px, h1, h4, d1):
    """2026-10-19: 청산 스윕 신호 점수 (10점 만점) — 추세보다 RSI 과매도(숏은 과매수)에 무게. 봇 알림과 차트가 같이 씀
    7점 이상 90%, 5~6점 60%, 3~4점 30%, 2점 이하 진입 안 함 (한 번에 진입)"""
    import rsi as _r
    d = 1 if bu else -1
    t4, t1_, td = supertrend(h4)[-1][0], supertrend(h1)[-1][0], supertrend(d1)[-1][0]
    r1 = _r.rsi([c["c"] for c in h1])[-1]
    r4 = _r.rsi([c["c"] for c in h4])[-1]
    e4 = ema([c["c"] for c in h4], 50)[-1]
    items = [
        (t4 == d, 1, "4시간 %s" % ("상승" if t4 == 1 else "하락")),
        (t1_ == d, 1, "1시간 %s" % ("상승" if t1_ == 1 else "하락")),
        (td == d, 1, "일봉 %s" % ("상승" if td == 1 else "하락")),
        ((r1 <= 35) if bu else (r1 >= 65), 2, "1시간 RSI %.0f" % r1),
        ((r1 <= 25) if bu else (r1 >= 75), 1, "1시간 RSI 극단"),
        ((r4 <= 40) if bu else (r4 >= 60), 2, "4시간 RSI %.0f" % r4),
        ((px > e4) if bu else (px < e4), 1, "4시간 EMA50 %.4f %s" % (e4, "위" if px > e4 else "아래")),
        (usd >= 1e6, 1, "물량 %.1f백만" % (usd / 1e6)),
    ]
    sc = sum(pt for ok, pt, _ in items if ok)
    return sc, " ".join(("✓" if ok else "✗") + t for ok, _, t in items)

def size_of(sc):
    return 90 if sc >= 7 else 60 if sc >= 5 else 30 if sc >= 3 else 0

KRTZ = -4   # 2026-10-20: 알림 시각은 선장님 폰 시간(UTC-4)

def kronos_text(KJ, price, hold_dir=None):
    """2026-10-20: Kronos 예측 짧게 — 예측 / 범위 / 대응(보유·정리·관망)"""
    chg = (KJ["p50"] / price - 1) * 100
    sure = KJ["frac"] >= 0.75 and KJ.get("regime") == "TRENDING"
    if hold_dir in ("long", "short"):
        bad = (chg <= -0.3) if hold_dir == "long" else (chg >= 0.3)
        act = "정리" if (bad and sure) else "보유"
        if act == "정리":
            try:   # 2026-10-20: Kronos 단독으로는 정리하지 않음 — 1시간 추세가 아직 보유 방향이면 보유 + 정리선
                st1 = supertrend([c for c in candles("1H") if c["done"]])[-1]
                if st1[0] == (1 if hold_dir == "long" else -1):
                    act = "보유 · 하락 주의 (1시간 %.4f %s 마감 시 정리)" % (st1[1], "아래" if hold_dir == "long" else "위") if hold_dir == "long" else \
                          "보유 · 상승 주의 (1시간 %.4f 위 마감 시 정리)" % st1[1]
            except Exception:
                pass
    else:
        act = "관망"
    # 2026-10-20: 방향%는 예측 만든 때 가격 기준, 가운데 값 %는 지금 가격 기준이라 헷갈림 → 기준 가격·시각을 같이 표시
    return "예측 %s %d%% (%s · %.4f 기준)\n가운데 %.4f\n범위 %.4f ~ %.4f\n대응 %s" % (
        "하락" if KJ["dir"] == "DOWN" else "상승", round(100 * KJ["frac"]), time.strftime("%H:%M", time.gmtime(KJ["made"] + 3600 * float(KRTZ))),
        KJ.get("last", price), KJ["p50"], KJ["p10"], KJ["p90"], act)

KRONOS_ON = False   # 2026-10-20 사용자: "크로노스 빼, 돌리지 마. 너무 헷갈려" — 모든 Kronos 알림·정리 판단 중지
def kronos_remote(state):
    if not KRONOS_ON:
        return None
    """2026-10-19: GitHub 저장소 ops/kronos/latest.json (10분 캐시)
    2026-10-20: 선박 PC 로컬 예측(kronos_latest.json, 30분마다)이 1시간 안이면 그걸 우선 사용"""
    try:
        lp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kronos_latest.json")
        lk = json.load(open(lp, encoding="utf-8"))
        if time.time() - lk.get("made", 0) < 3600:
            state["kr"] = lk
            return lk
    except Exception:
        pass
    if time.time() - state.get("kr_t", 0) < 600 and (state.get("kr") or {}).get("src") != "ship-pc":
        return state.get("kr")
    import re as _re, base64 as _b
    cfgp = os.path.join(os.path.expanduser("~"), "Documents", "pgodrl77", ".git", "config")
    tok = _re.search(r"https://(?:[^:@/]+:)?([^@/]+)@github\.com", open(cfgp, encoding="utf-8").read()).group(1)
    req = urllib.request.Request("https://api.github.com/repos/pgodrl77/pgodrl77/contents/ops/kronos/latest.json",
                                 headers={"Authorization": "token " + tok, "User-Agent": "xrp-alert", "Accept": "application/vnd.github.raw"})
    kj = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
    state["kr"], state["kr_t"] = kj, time.time()
    return kj

def limit_plan(price, c1h, t1, t1line, t4):
    """2026-11-05 사용자 "네가 보내는 것처럼 봇도 진입가를 줘야지": 1시간·4시간 추세가 같을 때만 3분할 지정가 계획(숫자 포함).
    롱: 1차 최근 12봉 저점 바로 위, 2차 최근 24봉 저점 아래(꼬리), 3차 1시간 추세선 바로 위, 손절 4시간 EMA50 아래, 익절 평균가 기준 1.5R·3R. 숏은 반대.
    (스윕 신호처럼 7년 검증된 것은 아님 — 알림에 '지정가 계획'으로 표시)"""
    if t1 is None or t4 is None or t1 != t4:
        return None
    d = [k for k in c1h if k["done"]]
    if len(d) < 30:
        return None
    lg = t1 == 1
    try:
        c4 = [k["c"] for k in candles("4H") if k["done"]]
        e50 = ema(c4, 50)[-1]
    except Exception:
        e50 = None
    # 2026-11-05: 지지(저항)가 이미 깨졌으면 계획을 내리며 따라가지 않음(떨어지는 칼 매수 방지) → 관망
    if lg and price < min(k["l"] for k in d[-12:]): return None
    if not lg and price > max(k["h"] for k in d[-12:]): return None
    if lg:
        e1 = min(min(k["l"] for k in d[-12:]) * 1.0003, price * 0.998)
        e2 = min(min(k["l"] for k in d[-18:]) * 0.9993, e1 * 0.997)
        if e2 < e1 * 0.99: e2 = e1 * 0.996   # 2026-11-05: 2차가 1% 넘게 멀면(돌파 전 바닥까지 잡힘) 1차 바로 아래로
        e3 = t1line * 1.0005
        if e3 >= e2 * 0.998: e3 = e2 * 0.996
        sl = min(e3 * 0.992, e50 * 0.998) if e50 else e3 * 0.992
    else:
        e1 = max(max(k["h"] for k in d[-12:]) * 0.9997, price * 1.002)
        e2 = max(max(k["h"] for k in d[-18:]) * 1.0007, e1 * 1.003)
        if e2 > e1 * 1.01: e2 = e1 * 1.004
        e3 = t1line * 0.9995
        if e3 <= e2 * 1.002: e3 = e2 * 1.004
        sl = max(e3 * 1.008, e50 * 1.002) if e50 else e3 * 1.008
    avg = (e1 + e2 + e3) / 3; r = abs(avg - sl)
    tp1 = avg + 1.5 * r if lg else avg - 1.5 * r
    tp2 = avg + 3 * r if lg else avg - 3 * r
    nm = "롱" if lg else "숏"
    txt = ("%s %s 지정가 계획 (1시간·4시간 추세 같은 방향)\n1차 30%%: %.4f\n2차 30%%: %.4f\n3차 30%%: %.4f\n예비 10%%\n손절 %.4f (고정)\n"
           "익절 절반 %.4f / 절반 %.4f (평균 %.4f 기준)\n취소: 1시간봉 %.4f %s 마감\n20배 이하 (검증 신호 아님 — 1시간 스윕 알림이 오면 그쪽 우선)") % (
        "📈" if lg else "📉", nm, e1, e2, e3, sl, tp1, tp2, avg, t1line, "아래" if lg else "위")
    return dict(dir="long" if lg else "short", e=[e1, e2, e3], sl=sl, tp=[tp1, tp2], text=txt)

def run_once(cfg, state):
    topic = cfg["topic"]
    now = time.time()
    price = float(get("https://www.okx.com/api/v5/market/ticker?instId=" + INST)["data"][0]["last"])
    c15, c1h, c1d = candles("15m"), candles("1H"), candles("1Dutc")
    A = analyze(price, c15, c1h, c1d)
    P = plan(A)
    S = split_plan(A, cfg)
    # 2026-10-25 사용자: 알림의 계획 본문은 진입·익절 숫자 없이 추세 정보(관망 / 방향 + 1시간·4시간 추세)만
    try:
        t4p = supertrend([k for k in candles("4H") if k["done"]])[-1][0]
    except Exception as e:
        t4p = None; log("PLAN 4H ERR %s" % e)
    pdir = S["entries"][0][2] if S["entries"] else "wait"
    ud = lambda d: "상승" if d == 1 else "하락" if d == -1 else "?"
    LP = None
    try:
        LP = limit_plan(price, c1h, A["st1h"][0], A["st1h"][1], t4p)
    except Exception as e:
        log("LPLAN ERR %s" % e)
    pdir = LP["dir"] if LP else "wait"
    TT = (LP["text"] if LP else "⏸ 관망 — 1시간·4시간 추세가 다름") + "\n1시간 추세 %s · 4시간 추세 %s" % (ud(A["st1h"][0]), ud(t4p))
    line = "━━━━━━━━━━━━━━"
    lv_txt = "\n".join("%.4f %s  %s" % (l["price"], "↑" if l["dir"] == "up" else "↓", l["note"]) for l in cfg.get("levels", []))
    cur_sig = [round(ep, 4) for _, ep, _ in S["entries"]]
    # 2026-10-18: 보유 중(config hold)이고 첫 익절 전이면 새 진입 계획 대신 보유 안내만 표시, 첫 익절 뒤엔 계획을 재진입용으로 표시
    hold0 = cfg.get("hold") or {}
    tp0 = (hold0.get("tps") or [{}])[0].get("price")
    holding = bool(hold0) and tp0 is not None and not state.get("hold_tp_%s" % tp0)
    # 2026-10-19: 청산 물량 추정 지도 (liq.py) — 모든 알림 끝에 붙임
    try:
        LQ, lq_up, lq_dn, lq_lg, lq_sh = liq.text(price)
    except Exception as e:
        LQ, lq_up, lq_dn, lq_lg, lq_sh = "", [], [], 0, 0
        log("LIQ ERR %s" % e)
    # 2026-10-19: RSI(14) 한 줄 — 15분·1시간 (70 위 과열, 30 아래 과매도, 50 기준 매수/매도 우세)
    try:
        # 2026-10-19 수정: 구간 이름 + 방향(최근 3봉 대비 ↑↓) — "매수 우세인데 가격이 내려가는" 혼동 방지
        def _rl(rs):
            v, d = rs[-1], rs[-1] - rs[-4]
            z = "과열" if v >= 70 else "과매도" if v <= 30 else "50 위" if v >= 50 else "50 아래"
            a = "↑ 오르는 중" if d > 1 else "↓ 꺾이는 중" if d < -1 else "→ 횡보"
            return "%.0f %s %s" % (v, z, a)
        RS = "RSI 15분 %s · 1시간 %s" % (_rl(rsi.rsi([c["c"] for c in c15])), _rl(rsi.rsi([c["c"] for c in c1h])))
        DV = {}
        TR1H = "up" if supertrend([c for c in c1h if c["done"]])[-1][0] == 1 else "down"
        for nm, cs_ in (("15분", c15), ("1시간", c1h)):
            d_ = rsi.divergence(cs_, trend=TR1H)
            if d_:
                DV[nm] = d_
                if not d_["broken"]:
                    RS += "\n%s %s 다이버전스 (무효: %.4f %s 마감)" % (nm, "상승" if d_["kind"] == "bull" else "하락",
                                                                d_["inv"], "아래" if d_["kind"] == "bull" else "위")
                    if d_.get("weak"):
                        RS += " ⚠약함(1시간 추세 역행)"
    except Exception as e:
        RS = ""; DV = {}; log("RSI ERR %s" % e)
    def send(title, body, prio="high", tags="bell"):
        if holding:
            msg = "현재가 %.4f\n\n보유 중 (%s 진입 %.4f) — 새 진입 없음\n%.4f 익절 체결 후 재진입 계획을 보내 드립니다" % (price, "숏" if hold0.get("dir") == "short" else "롱", hold0.get("entry", 0), tp0)
        elif cfg.get("reentry"):   # 2026-10-20: 사용자가 건 재진입 주문이 있으면 그 숫자만 표시 (봇 분할 계획과 섞이지 않게)
            R_ = cfg["reentry"]
            msg = "현재가 %.4f\n\n재진입 대기 (%s)\n진입 %s\n손절 %.4f\n익절 %.4f" % (
                price, "롱" if R_.get("dir", "long") == "long" else "숏",
                ("지정가 %.4f" % R_["order"]) if R_.get("order") else ("%.4f~%.4f" % (R_["lo"], R_["hi"])), R_["sl"], R_["tp"])
        elif hold0 and S["entries"]:
            msg = "현재가 %.4f\n\n재진입 방향 참고\n%s" % (price, TT)
        else:
            msg = "현재가 %.4f\n\n%s" % (price, TT)
        if LQ:
            msg += "\n\n" + LQ
        if RS:
            msg += "\n\n" + RS
        try:  # 2026-10-19 Kronos (참고용, 신호 조건엔 미반영) — GitHub Actions 결과를 읽음
            KJ = kronos_remote(state)
            if KJ and time.time() - KJ["made"] < 5 * 3600:
                msg += "\n\n" + kronos_text(KJ, price, (cfg.get("hold") or {}).get("dir"))
        except Exception:
            pass
        push(topic, body, msg, prio, tags)
        state["plan_sig"] = cur_sig; state["plan_t"] = now

    # 0m) 2026-10-20 사용자 "다시 꺾임 확인 후 진입": 계획 진입가(고점/저점 근처)에 닿은 뒤
    #     15분봉이 다시 반대로 꺾여 마감하면(숏: 음봉 + 직전 봉 저점 아래 마감) "지금 진입" 알림. 손절·익절은 계획 그대로
    #     2026-10-25 사용자: 계획 기반 "지금 진입" 알림 끔 (백테스트 계획 진입 + 4H 필터 1.5R/3R -26.5R, 전량 3R +2.8R)
    try:
        if False and not holding and not cfg.get("reentry") and S.get("entries") and S.get("sl"):
            sh_ = S["entries"][0][2] == "short"
            lv0 = (min if sh_ else max)(e for _, e, _ in S["entries"])                        # 가장 가까운 진입가
            d15 = [c for c in c15 if c["done"]]
            last_, prv_ = d15[-1], d15[-2]
            win = d15[-5:]
            touched = any((c["h"] >= lv0) if sh_ else (c["l"] <= lv0) for c in (prv_, last_)) and abs(price / lv0 - 1) < 0.006
            turned = (last_["c"] < last_["o"] and last_["c"] < prv_["l"]) if sh_ else (last_["c"] > last_["o"] and last_["c"] > prv_["h"])
            room = (last_["c"] > S["tp1"] * 1.002 and last_["c"] < S["sl"]) if sh_ else (last_["c"] < S["tp1"] * 0.998 and last_["c"] > S["sl"])
            rk_ = "rechk_%s" % last_["ts"]
            if touched and turned and room and not state.get(rk_) and now - state.get("rechk_last", 0) > 3600:
                state[rk_] = now; state["rechk_last"] = now
                ext_ = max(c["h"] for c in win) if sh_ else min(c["l"] for c in win)
                z1, z2 = rt_zone(win, sh_)
                m_ = "%s %s 진입 — %s %.4f 근처에서 15분봉 꺾임 확인 (마감 %.4f)\n진입: 되돌림 예상 %.4f~%.4f (지정가)\n손절 %.4f\n익절 %.4f / %.4f\n되돌림 없이 바로 %s 놓친 것으로 봄 — 추격 금지" % (
                    "🔴" if sh_ else "🟢", "숏" if sh_ else "롱", "고점" if sh_ else "저점", ext_, last_["c"], z1, z2, S["sl"], S["tp1"], S["tp2"], "빠지면" if sh_ else "오르면")
                try:
                    import ob as _ob
                    on_ = _ob.note(not sh_, price, candles("4H"))
                    if on_:
                        m_ += "\n" + on_
                except Exception:
                    pass
                entry_push(topic, "XRP 진입", m_, lv0)
    except Exception as e:
        log("RECHK ERR %s" % e)
    # 0n) 2026-10-20 사용자 "정리했어. 재진입 알려줘": config reentry 구간 감시
    try:
        RE = cfg.get("reentry")
        # 2026-10-20: 거래소에 지정가(order)를 걸어 두었으면 가격이 닿는 순간 체결로 보고 보유로 자동 전환
        if RE and RE.get("order") and (not cfg.get("hold") or RE.get("add")):
            lg0 = RE.get("dir", "long") == "long"
            seen = [c for c in c15 if c["ts"] >= RE.get("set_ms", 0)]
            hit0 = any((c["l"] <= RE["order"]) if lg0 else (c["h"] >= RE["order"]) for c in seen) or \
                   ((price <= RE["order"]) if lg0 else (price >= RE["order"]))
            if hit0:
                cf = json.load(open(CFG, encoding="utf-8"))
                h0 = cf.get("hold") or {}
                sz_new = RE.get("size_usdt", 0)
                if h0.get("entry") and h0.get("size_usdt") and sz_new:   # 남은 몫과 합쳐진 평균 진입가
                    q0, q1 = h0["size_usdt"] / h0["entry"], sz_new / RE["order"]
                    ent_ = (h0["size_usdt"] + sz_new) / (q0 + q1)
                else:
                    ent_ = RE["order"]
                cf["hold"] = {"dir": RE.get("dir", "long"), "entry": round(ent_, 4),
                              "tps": RE.get("tps") or [{"price": RE["tp"], "note": "익절 (거래소 지정가)"}], "trail": [],
                              "sl": RE["sl"], "size_usdt": round((h0.get("size_usdt", 0) if h0.get("entry") else 0) + sz_new, 2)}
                cf.pop("reentry", None)
                json.dump(cf, open(CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                tl_ = RE.get("tps") or [{"price": RE["tp"]}]
                push(topic, "XRP 체결", "✅ %s 지정가 %.4f 체결 (추정) — 보유로 전환\n손절 %.4f (고정)\n익절 %s%s\n매도: 1시간봉 추세 반대 마감 때 🚨 알림" % (
                    "롱" if lg0 else "숏", RE["order"], RE["sl"], " / ".join("%.4f" % t["price"] for t in tl_),
                    " (절반씩, 1차 뒤 재진입 안 함)" if len(tl_) > 1 else ""), "urgent", "white_check_mark")
                RE = None
        if RE and (not cfg.get("hold") or RE.get("add")):
            lg = RE.get("dir", "long") == "long"
            d15 = [c for c in c15 if c["done"]]
            last_, prv_ = d15[-1], d15[-2]
            inzone = (price <= RE["hi"] * 1.001) if lg else (price >= RE["lo"] * 0.999)
            if inzone and not state.get("re_arrive"):
                state["re_arrive"] = now
                push(topic, "XRP 재진입 구간", "재진입 구간 도착 %.4f (%.4f~%.4f)\n아직 진입 말고 15분봉이 다시 %s 꺾여 마감할 때 진입 — 그때 알림" % (
                    price, RE["lo"], RE["hi"], "위로" if lg else "아래로"), "high", "eyes")
            # 2026-10-20 버그 수정: 재진입을 건 뒤의 봉만 봄 (급등 전 봉이 구간 아래였던 걸 "도착"으로 착각했음)
            aft = [c for c in d15[-5:] if c["ts"] >= RE.get("set_ms", 0)]
            touched = any((c["l"] <= RE["hi"]) if lg else (c["h"] >= RE["lo"]) for c in aft) and \
                      ((last_["l"] <= RE["hi"] * 1.003) if lg else (last_["h"] >= RE["lo"] * 0.997)) and \
                      ((price <= RE["hi"] * 1.006) if lg else (price >= RE["lo"] * 0.994))
            turned = (last_["c"] > last_["o"] and last_["c"] > prv_["h"]) if lg else (last_["c"] < last_["o"] and last_["c"] < prv_["l"])
            alive = (last_["c"] > RE["sl"]) if lg else (last_["c"] < RE["sl"])
            if touched and turned and alive and state.get("re_done") != last_["ts"] and not state.get("re_sent"):
                state["re_done"] = last_["ts"]; state["re_sent"] = now
                z1, z2 = rt_zone(d15[-5:], not lg)
                entry_push(topic, "XRP 진입", "%s %s 재진입 — 15분봉 꺾임 확인 (마감 %.4f)\n진입: 되돌림 예상 %.4f~%.4f (지정가)\n손절 %.4f\n익절: 절반 %.4f (1.5R) / 절반 %.4f (3R)\n되돌림 없이 바로 %s 놓친 것으로 봄 — 추격 금지" % (
                    "🟢" if lg else "🔴", "롱" if lg else "숏", last_["c"], z1, z2, RE["sl"], *tp2_(z1, z2, RE["sl"]), "오르면" if lg else "빠지면"), RE["hi"] if lg else RE["lo"])
            if not alive and not state.get("re_dead"):
                state["re_dead"] = now
                push(topic, "XRP 재진입 취소", "15분봉 %.4f 마감 — 손절선(%.4f) 넘어감, 재진입 취소" % (last_["c"], RE["sl"]), "high", "x")
    except Exception as e:
        log("REENTRY ERR %s" % e)
    # 0n2) 2026-10-23 사용자 "2번도 추가": 15분봉이 기준선 아래(숏)/위(롱)로 마감하면 진입 알림 (1회)
    try:
        BD = cfg.get("breakdown")
        if BD and not cfg.get("hold"):
            sh_b = BD.get("dir", "short") == "short"
            d15b = [c for c in c15 if c["done"] and c["ts"] >= BD.get("set_ms", 0)]
            if d15b:
                lb_ = d15b[-1]
                if ((lb_["c"] >= BD["sl"]) if sh_b else (lb_["c"] <= BD["sl"])) and not state.get("bd_dead_%s" % BD["set_ms"]):
                    state["bd_dead_%s" % BD["set_ms"]] = now
                    push(topic, "XRP 계획 취소", "15분봉 %.4f 마감 — 손절선 %.4f 넘어감, 이탈 %s 계획 취소" % (lb_["c"], BD["sl"], "숏" if sh_b else "롱"), "default", "x")
                brk = (lb_["c"] < BD["level"]) if sh_b else (lb_["c"] > BD["level"])
                alive_b = not state.get("bd_dead_%s" % BD["set_ms"])
                if brk and alive_b and not state.get("bd_sent_%s" % BD["set_ms"]):
                    state["bd_sent_%s" % BD["set_ms"]] = now
                    entry_push(topic, "XRP 진입", "%s %s 진입 — 15분봉 %.4f %s 마감 (%.4f)\n진입 지금(%.4f 부근)\n손절 %.4f\n익절 %.4f" % (
                        "🔴" if sh_b else "🟢", "숏" if sh_b else "롱", BD["level"], "아래" if sh_b else "위", lb_["c"], price, BD["sl"], BD["tp"]), BD["level"])
    except Exception as e:
        log("BREAKDOWN ERR %s" % e)
    # 0o) 2026-10-20 사용자 "숏 자리도 추천대로 알림 줘": 4시간 강한 공급 자리 도착 → 15분봉 다시 아래로 꺾여 마감하면 숏 알림
    try:
        SW = cfg.get("short_watch")
        # 2026-10-20 사용자 "롱 정리 후 숏 감시": 보유 중이면 숏 감시는 쉼.
        # 거래소 익절·손절 주문가에 닿으면 정리된 것으로 보고 보유를 지운 뒤 숏 감시 시작
        HD = cfg.get("hold")
        # 2026-10-20: 분할 익절 — 1차 익절가 도달 시 남은 물량 손절을 본전으로 올리고 1차를 목록에서 뺌 (알림: 거래소 손절도 바꾸라고)
        if HD and HD.get("entry") and len(HD.get("tps", [])) > 1:
            lg1 = HD.get("dir", "long") == "long"
            t1_ = sorted(HD["tps"], key=lambda t: t["price"], reverse=not lg1)[0]
            if (price >= t1_["price"]) if lg1 else (price <= t1_["price"]):
                cf = json.load(open(CFG, encoding="utf-8"))
                h_ = cf["hold"]
                h_["tps"] = [t for t in h_["tps"] if t["price"] != t1_["price"]]
                if h_.get("be_after_tp1"):
                    h_["sl"] = h_["be_after_tp1"]
                if h_.get("readd"):   # 2026-10-20 사용자 "1차 익절 후 재진입": 눌림 재진입 감시 시작
                    cf["reentry"] = dict(h_.pop("readd"), set_ms=int(now * 1000))
                    for k_ in ("re_arrive", "re_sent", "re_done", "re_dead"):
                        state.pop(k_, None)
                json.dump(cf, open(CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                R2 = cf.get("reentry") or {}
                state["hold_tp_%s" % t1_["price"]] = now      # 예전 "목표가 도달" 알림 중복 방지
                cfg.clear(); cfg.update(cf)                    # 같은 회차의 다른 알림도 새 설정(재진입 계획)으로
                push(topic, "XRP 1차 익절", "✅ 1차 익절 %.4f 도달 (절반)\n남은 절반: 손절 %.4f 그대로 (본전으로 옮기지 않음) · 반등해도 재진입 안 함\n남은 절반 익절 %s%s" % (
                    t1_["price"], h_.get("sl", 0), " / ".join("%.4f" % t["price"] for t in h_["tps"]),
                    ("\n\n재진입 (판 절반 다시): %.4f~%.4f 눌림에서 15분봉 다시 위로 꺾일 때 — 그때 알림\n손절 %.4f · 익절 %.4f" % (
                        R2["lo"], R2["hi"], R2["sl"], R2["tp"])) if R2.get("add") else ""), "urgent", "tada")
                HD = h_
        if HD and HD.get("entry"):
            lgh = HD.get("dir", "long") == "long"
            tp_ = max([t["price"] for t in HD.get("tps", [])] or [0]) if lgh else min([t["price"] for t in HD.get("tps", [])] or [0])
            hi15, lo15 = max(price, c15[-1]["h"]), min(price, c15[-1]["l"])   # 2026-10-21: 1분 간격 사이에 찍고 내려온 것도 잡음
            hit_tp = tp_ and ((hi15 >= tp_) if lgh else (lo15 <= tp_))
            hit_sl = HD.get("sl") and ((price <= HD["sl"]) if lgh else (price >= HD["sl"]))
            # 2026-10-21: 거래소 손절가를 바꿨는데 봇 설정이 옛 값이면 봇이 포지션을 혼자 '청산됨'으로 지워 버렸음 →
            #   손절은 자동으로 지우지 않고 '거래소 체결 확인' 알림만 한 번 보냄 (설정 갱신은 Claude 가 함)
            if hit_sl and not hit_tp:
                k_sl = "slhit_%s_%s" % (HD.get("entry"), HD.get("sl"))
                if not state.get(k_sl):
                    state[k_sl] = now
                    push(topic, "XRP 손절가 도달 — 확인", "봇 손절가 %.4f 도달 (현재 %.4f)\n거래소에서 손절이 체결됐는지 확인하세요\n아직 보유 중이면 지금 손절가를 알려주시면 봇도 맞춥니다" % (
                        HD["sl"], price), "urgent", "warning")
                hit_sl = False
            if hit_tp or hit_sl:
                cf = json.load(open(CFG, encoding="utf-8"))
                cf.setdefault("closed", []).append(dict(cf.pop("hold", {}), exit=price, why="tp" if hit_tp else "sl", t=time.strftime("%Y-%m-%d %H:%M")))
                if cf.get("short_watch"):
                    cf["short_watch"]["set_ms"] = int(now * 1000)
                # 2026-10-20: 전량 익절로 끝났고 재진입 계획(readd)이 있으면 눌림 재진입 감시 시작
                if hit_tp and HD.get("readd"):
                    cf["reentry"] = dict(HD["readd"], add=False, set_ms=int(now * 1000))
                    for k_ in ("re_arrive", "re_sent", "re_done", "re_dead"):
                        state.pop(k_, None)
                json.dump(cf, open(CFG, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                R3 = cf.get("reentry") or {}
                push(topic, "XRP 정리", "%s %s %.4f 도달 — 정리된 것으로 보고 보유 해제\n%s%s" % (
                    "롱" if lgh else "숏", "익절" if hit_tp else "손절", tp_ if hit_tp else HD["sl"],
                    ("재진입 %s: %.4f~%.4f %s에서 15분봉 다시 %s 꺾일 때 — 그때 알림\n손절 %.4f · 익절 %.4f\n" % ("롱" if R3.get("dir", "long") == "long" else "숏", R3["lo"], R3["hi"], "눌림" if R3.get("dir", "long") == "long" else "반등", "위로" if R3.get("dir", "long") == "long" else "아래로", R3["sl"], R3["tp"])) if (hit_tp and R3) else "",
                    "숏 감시 시작 (%.4f~%.4f)" % (SW["lo"], SW["hi"]) if SW else ""), "urgent", "white_check_mark")
                for k_ in ("sw_arrive", "sw_sent", "sw_dead"):
                    state.pop(k_, None)
            SW = None
        if SW:
            d15 = [c for c in c15 if c["done"]]
            last_, prv_ = d15[-1], d15[-2]
            if price >= SW["lo"] * 0.999 and not state.get("sw_arrive"):
                state["sw_arrive"] = now
                push(topic, "XRP 숏 자리", "숏 자리 도착 %.4f (%.4f~%.4f)\n아직 진입 말고 15분봉이 다시 아래로 꺾여 마감할 때 — 그때 알림" % (
                    price, SW["lo"], SW["hi"]), "high", "eyes")
            aft = [c for c in d15[-5:] if c["ts"] >= SW.get("set_ms", 0)]
            touched = any(c["h"] >= SW["lo"] for c in aft) and last_["h"] >= SW["lo"] * 0.997 and price >= SW["lo"] * 0.994
            # 2026-10-21 사용자 "숏 감시가 늦다": 직전 봉 저점 이탈까지 기다리지 않고,
            #   공급 구간에 들어갔다가 15분봉이 음봉으로 구간 아래(lo)로 다시 마감하면(돌파 실패) 바로 신호
            turned = last_["c"] < last_["o"] and (last_["c"] < prv_["l"] or last_["c"] < SW["lo"])
            alive = last_["c"] < SW["sl"]
            if touched and turned and alive and not state.get("sw_sent"):
                state["sw_sent"] = now
                entry_push(topic, "XRP 진입", "🔴 숏 진입 — 공급 자리에서 다시 꺾임 확인 (15분 마감 %.4f)\n진입 지금(%.4f 부근)\n손절 %.4f\n익절 %.4f / %.4f" % (
                    last_["c"], price, SW["sl"], SW["tp1"], SW["tp2"]), SW["lo"])
            if not alive and not state.get("sw_dead"):
                state["sw_dead"] = now
                push(topic, "XRP 숏 취소", "15분봉 %.4f 마감 — 숏 손절선(%.4f) 위, 숏 자리 무효" % (last_["c"], SW["sl"]), "high", "x")
    except Exception as e:
        log("SHORTWATCH ERR %s" % e)
    # 0p) 2026-10-20 사용자 "손절가 가까이 오면 알람": 손절가 0.3% 안으로 오면 소리·진동 (다시 0.8% 멀어지면 재무장)
    try:
        HN = cfg.get("hold") or {}
        if HN.get("entry") and HN.get("sl"):
            lgn = HN.get("dir", "long") == "long"
            gap = ((price / HN["sl"] - 1) if lgn else (1 - price / HN["sl"])) * 100
            if 0 < gap <= 0.3 and not state.get("sl_near"):
                state["sl_near"] = now
                push(topic, "XRP 손절 접근", "⚠ 손절가 %.4f 까지 %.2f%% 남음 (지금 %.4f)\n손절 주문은 거래소에 걸려 있음 — 그대로 둘지 확인" % (
                    HN["sl"], gap, price), "urgent", "rotating_light")
            elif gap > 0.8 and state.get("sl_near"):
                state.pop("sl_near", None)
    except Exception as e:
        log("SLNEAR ERR %s" % e)
    # 0q) 2026-10-21 사용자 "중간중간 상황 보고 전략 업데이트": 보유 중이면 1시간봉 마감마다 익절·손절 재점검
    #     바꿀 게 생기면 바로(소리), 4시간봉 마감 때는 바꿀 게 없어도 짧은 점검 보고
    try:
        HS = cfg.get("hold") or {}
        d1h = [c for c in c1h if c["done"]]
        if HS.get("entry") and HS.get("dir") != "short" and d1h and state.get("strat_ts") != d1h[-1]["ts"]:   # 2026-10-24: 숏은 끔
            state["strat_ts"] = d1h[-1]["ts"]
            import strat
            R_ = strat.check(sys.modules[__name__], HS, price)
            key_ = "|".join(R_["msgs"])
            is4h = time.gmtime(d1h[-1]["ts"] / 1000 + 3600).tm_hour % 4 == 0
            wl = " / ".join("%.4f %s" % (w[0], w[1]) for w in R_["walls"][:3])
            body = "현재 %.4f · 진입 %.4f\n익절 %.4f · 손절 %.4f\n위쪽 벽: %s" % (
                price, HS["entry"], R_["tp_now"], R_["sl_now"] or 0, wl or "-")
            if R_["msgs"] and key_ != state.get("strat_key"):
                state["strat_key"] = key_
                push(topic, "XRP 전략 점검 — 조정 권장", "\n".join("• " + m for m in R_["msgs"]) + "\n\n" + body, "high", "memo")
            elif is4h:
                push(topic, "XRP 전략 점검 (UTC %02d:00)" % time.gmtime(d1h[-1]["ts"] / 1000 + 3600).tm_hour,
                     ("유지 — 익절·손절 그대로\n" if not R_["msgs"] else "\n".join("• " + m for m in R_["msgs"]) + "\n") + body, "default", "memo")
    except Exception as e:
        log("STRAT ERR %s" % e)
    # 0r) 2026-10-21 사용자 "1차 익절가 조절해야 할 시기 오면 알람": 익절 가는 길의 지지(저항)에서
    #     15분봉이 반대로 튀어 마감하면 → 그 자리 바로 앞으로 익절을 당기라고 알림 (자리마다 한 번)
    try:
        HA = cfg.get("hold") or {}
        if HA.get("entry") and HA.get("tps") and HA.get("dir") != "short":   # 2026-10-24: 숏은 끔 (손절 고정 + 1.5R/3R)
            sh = HA.get("dir") == "short"
            tpa = (max if sh else min)(t["price"] for t in HA["tps"])
            d1 = [k for k in c1h if k["done"]]; d15_ = [k for k in c15 if k["done"]]
            cl1 = [k["c"] for k in c1h]; cl4 = [k["c"] for k in candles("4H")]
            lo_w = min(k["l"] for k in d1[-120:]); hi_w = max(k["h"] for k in d1[-120:])
            rng = hi_w - lo_w
            lv = [(ema(cl1, 20)[-1], "1시간 EMA20"), (ema(cl1, 50)[-1], "1시간 EMA50"), (ema(cl4, 50)[-1], "4시간 EMA50")]
            lv += [((hi_w - f * rng) if sh else (lo_w + f * rng), "되돌림 %.3f" % f) for f in (0.236, 0.382, 0.5, 0.618)]
            # 지금 가격과 익절 사이에 있는 자리만
            lv = [(v, n) for v, n in lv if ((tpa < v < price * 1.002) if sh else (price * 0.998 < v < tpa))]
            # 2026-10-22 사용자 "가격이 하락하는데 왜 계속 손절하라고 알람이 와?": 이익 구간(진입가보다 유리한 쪽)의 자리만.
            #   손실 중에 '익절 당기기·본전 손절'을 권하던 오류 + 값이 매분 바뀌는 EMA 를 키로 써서 같은 알림이 반복되던 오류 수정
            ent_ = float(HA["entry"])
            lv = [(v, n) for v, n in lv if ((v < ent_ * 0.998) if sh else (v > ent_ * 1.002))]
            l_, p_ = d15_[-1], d15_[-2]
            for v, n in lv:
                near = (l_["l"] <= v * 1.002) if sh else (l_["h"] >= v * 0.998)
                bounce = (l_["c"] > l_["o"] and l_["c"] > p_["h"]) if sh else (l_["c"] < l_["o"] and l_["c"] < p_["l"])
                kk = "tpadj_%s_%s" % (HA["entry"], n)                    # 자리 이름별 한 번 (값이 움직여도 반복 안 함)
                if near and bounce and not state.get(kk):
                    state[kk] = now
                    new_tp = v * (1.001 if sh else 0.999)
                    push(topic, "XRP 익절 조절 시기", "📝 %s %.4f 에서 15분봉이 반대로 튀어 마감 (%.4f)\n지금 익절 %.4f 까지 가기 어려울 수 있음\n→ 절반 익절을 %.4f 로 당기고 남은 절반 손절은 본전 %.4f" % (
                        n, v, l_["c"], tpa, new_tp, HA["entry"]), "urgent", "memo")
                    break
    except Exception as e:
        log("TPADJ ERR %s" % e)
    # 0s) 2026-10-21 사용자 "1.3613 마감시 알람": config close_alerts — 지정 봉이 그 가격 위(아래)에서 마감하면 한 번 알림
    try:
        for ca_ in cfg.get("bar_close_alerts", []):
            tf_a = ca_.get("tf", "1H")   # 2026-10-22: 4시간·일봉·주봉 마감도 지원 (주봉 목선 1.246 기준)
            cs_ = c1h if tf_a == "1H" else (candles(tf_a) if tf_a in ("4H", "1Dutc", "1Wutc") else c15)
            dd_ = [k for k in cs_ if k["done"]]
            k_ = dd_[-1]
            hit_ = (k_["c"] > ca_["price"]) if ca_["dir"] == "up" else (k_["c"] < ca_["price"])
            ck_ = "ca_%s_%s_%s" % (ca_["tf"], ca_["dir"], ca_["price"])
            if hit_ and state.get(ck_) != k_["ts"] and not state.get(ck_ + "_done"):
                state[ck_] = k_["ts"]; state[ck_ + "_done"] = now
                push(topic, "XRP 마감 알림", "🚨 %s봉 %.4f %s 마감 (%.4f)\n%s" % (
                    {"1H": "1시간", "4H": "4시간", "1Dutc": "일", "1Wutc": "주"}.get(ca_["tf"], "15분"), ca_["price"], "위" if ca_["dir"] == "up" else "아래", k_["c"], ca_.get("msg", "")),
                    "urgent", "rotating_light")
    except Exception as e:
        log("CLOSEALERT ERR %s" % e)
    # 0w) 2026-10-23 사용자 "1시간봉 스윕은 추격 진입도 (1차 즉시 + 2차 0.382)": 1시간 쌍봉/쌍바닥 스윕 확정 + 4시간 추세 같은 방향일 때만
    #     손절 = 꼭지 0.3% 바깥, 익절 = 3R (백테스트 2020~: 4시간 같은 방향 125번, 반반 진입 +36.4R / 역추세 포함 시 손실)
    try:
        h1w = [k for k in candles("1H") if k["done"]]
        sw1 = sweep1h(h1w)
        if sw1 and state.get("sw1h_last") != sw1["key"]:
            state["sw1h_last"] = sw1["key"]
            bl = sw1["bull"]; e_ = sw1["conf"]; inv_ = sw1["inv"]
            sl_ = inv_ * (0.997 if bl else 1.003); rk_ = abs(sl_ - e_)
            tp_ = e_ + 3 * rk_ if bl else e_ - 3 * rk_
            b2_ = e_ - 0.382 * (e_ - inv_) if bl else e_ + 0.382 * (inv_ - e_)
            d4w = supertrend([k for k in candles("4H") if k["done"]])[-1][0]
            hd_ = cfg.get("hold") or {}
            nm = "롱" if bl else "숏"
            if hd_.get("entry"):
                if (hd_.get("dir", "long") == "long") != bl:
                    push(topic, "XRP 1시간 스윕", "⚠ 보유 %s에 불리한 1시간 청산 스윕 %s (꼭지 %.4f, 마감 %.4f)\n손절가만 확인하세요" % (
                        "롱" if hd_.get("dir", "long") == "long" else "숏", "쌍바닥" if bl else "쌍봉", inv_, e_), "high", "warning")
                else:
                    log("SW1H same-dir while holding %s conf %.4f inv %.4f" % (nm, e_, inv_))
            elif d4w != (1 if bl else -1):
                log("SW1H counter-4H skip %s conf %.4f inv %.4f" % (nm, e_, inv_))
            elif rk_ / e_ > 0.08:
                log("SW1H risk too wide %s conf %.4f inv %.4f" % (nm, e_, inv_))
            else:
                push(topic, "XRP 진입 (1시간 스윕)", "%s %s 진입 — 1시간 청산 스윕 %s 확정 (꼭지 %.4f, 마감 %.4f), 4시간 추세 같은 방향\n1차: 지금 (%.4f 부근)\n2차: %.4f 되돌림 지정가 (24시간 안에 안 오면 취소)\n손절 %.4f\n익절: 전량 %.4f (3R)%s" % (   # 2026-10-25 사용자: 전량 3R (exit_bt 6부 +33.4R)
                    "🟢" if bl else "🔴", nm, "쌍바닥" if bl else "쌍봉", inv_, e_, price, b2_, sl_, tp_,
                    "\n⚠️BTC와 같은 방향 — 한쪽만 진입" if (state.get("sw1h_btc") or {}).get("bull") == bl and now - (state.get("sw1h_btc") or {}).get("t", 0) < 86400 else ""), "urgent", "dart")
                state["sw1h_xrp"] = dict(bull=bl, t=now)   # BTC 스윕 알림의 "같은 방향" 표시용
    except Exception as e:
        log("SW1H ERR %s" % e)
    # 0w2) 2026-10-25 사용자: BTC-USDT-SWAP 도 0w 와 같은 규칙 (보유 확인 없음 — config hold 는 XRP 것)
    try:
        BI = "BTC-USDT-SWAP"
        h1b = candles("1H", BI)
        swb = sweep1h([k for k in h1b if k["done"]])
        if swb and state.get("sw1h_btc_last") != swb["key"]:
            state["sw1h_btc_last"] = swb["key"]
            bl = swb["bull"]; e_ = swb["conf"]; inv_ = swb["inv"]
            sl_ = inv_ * (0.997 if bl else 1.003); rk_ = abs(sl_ - e_)
            tp_ = e_ + 3 * rk_ if bl else e_ - 3 * rk_
            b2_ = e_ - 0.382 * (e_ - inv_) if bl else e_ + 0.382 * (inv_ - e_)
            d4b = supertrend([k for k in candles("4H", BI) if k["done"]])[-1][0]
            nm = "롱" if bl else "숏"
            if d4b != (1 if bl else -1):
                log("SW1H BTC counter-4H skip %s conf %.1f inv %.1f" % (nm, e_, inv_))
            elif rk_ / e_ > 0.08:
                log("SW1H BTC risk too wide %s conf %.1f inv %.1f" % (nm, e_, inv_))
            else:
                xs = state.get("sw1h_xrp") or {}
                same = xs.get("bull") == bl and now - xs.get("t", 0) < 86400
                push(topic, "[BTC] 진입 (1시간 스윕)", "%s %s 진입 — BTC 1시간 청산 스윕 %s 확정 (꼭지 %.1f, 마감 %.1f), 4시간 추세 같은 방향\n1차: 지금 (%.1f 부근)\n2차: %.1f 되돌림 지정가 (24시간 안에 안 오면 취소)\n손절 %.1f\n익절: 전량 %.1f (3R)%s" % (
                    "🟢" if bl else "🔴", nm, "쌍바닥" if bl else "쌍봉", inv_, e_, h1b[-1]["c"], b2_, sl_, tp_,
                    "\n⚠ XRP와 같은 방향 — 한쪽만 진입" if same else ""), "urgent", "dart")
                state["sw1h_btc"] = dict(bull=bl, t=now)   # XRP 스윕 알림의 "같은 방향" 표시용
    except Exception as e:
        log("SW1H BTC ERR %s" % e)
    # 0w3) 2026-10-28 사용자 "1시간봉 청산 스윕 발생하면 이런 방향이 되게": 증거금 3분할 순환 계획 (10/28 쌍봉 사례 기준)
    #      쌍봉: ① 숏(확정 뒤 0.618 되돌림) → ② 롱(① 익절 자리) → ③ 숏(꼭지 바로 아래) → ③ 익절 뒤 ④ 롱 따로 알림. 쌍바닥은 거울
    #      익절은 전량. 처음엔 ①②③만, ④는 ③ 익절 뒤 ("먼저 3개 제공후 익절후 나머지 제공")
    #      ③ 익절: 4시간 추세가 ③과 반대면 짧게(꼭지~② 진입 사이 0.5), 같으면 ① 익절까지
    #      v2 사용자 "15분봉도 확인하고, 일봉 청산 스윕도 감안": ① 손절은 15분 고점(저점) 바깥, ④ 진입·손절은 15분 꼬리 기준,
    #      일봉 스윕 방향을 거스르는 ①은 일봉 파동 0.382 되돌림보다 깊게 잡지 않고, 일봉 방향과 같은 ④는 일봉 파동 1.272 확장까지
    try:
        def _f(v): return "%.4f" % v
        def _daily():
            try:
                dd = get("http://127.0.0.1:8765/data?tf=1D"); dsw = dd.get("sweep")
                if dsw and not dsw.get("broken") and now - dsw["ts"] / 1000 < 10 * 86400:
                    dsg = 1 if dsw["kind"] == "bull" else -1
                    dh = [k for k in candles("1Dutc") if k["ts"] >= dsw["ts"]] or [k for k in candles("1Dutc")][-1:]   # 확정 봉부터의 파동
                    ext_ = max(k["h"] for k in dh) if dsg == 1 else min(k["l"] for k in dh)
                    L_ = dsw["inv"]; W_ = ext_ - L_
                    return dsg, dict(f382=ext_ - 0.382 * W_, x1272=ext_ + 0.272 * W_, txt="일봉 청산 스윕 %s (%s) 유지" % ("쌍바닥" if dsg == 1 else "쌍봉", _f(L_)))
            except Exception as e_:
                log("CYC1H daily ERR %s" % e_)
            dsg = supertrend([k for k in candles("1Dutc") if k["done"]])[-1][0]
            return dsg, dict(txt="일봉 추세 %s" % ("상승" if dsg == 1 else "하락"))
        def _liqcap(e_, t_, d_):
            # 2026-10-28 사용자 "다음부터 가격 설정시 여기도 익절 자리": 가는 길에 큰 청산 물량(100만$↑)이 있으면 그 바로 앞에서 익절
            try:
                dd_ = get("http://127.0.0.1:8765/data?tf=1H")
                lv_ = [p for p, u_ in (dd_.get("liq_up") or []) + (dd_.get("liq_dn") or []) if u_ >= 1e6]
                if d_ == 1:
                    c_ = [p for p in lv_ if e_ * 1.003 < p < t_]
                    return min(c_) * 0.9993 if c_ else t_
                c_ = [p for p in lv_ if t_ < p < e_ * 0.997]
                return max(c_) * 1.0007 if c_ else t_
            except Exception as e2_:
                log("CYC1H liqcap ERR %s" % e2_); return t_
        h1c = [k for k in candles("1H") if k["done"]]
        k15 = [k for k in candles("15m")]
        swc = sweep1h(h1c)
        cy = state.get("cyc1h")
        if swc and (not cy or cy.get("key") != swc["key"]):
            bl = swc["bull"]; T = swc["inv"]; C = swc["conf"]; sg = 1 if bl else -1   # sg: ①의 방향 (쌍봉=숏 → -1)
            d4c = supertrend([k for k in candles("4H") if k["done"]])[-1][0]
            dsg, dinf = _daily()
            # v3 2026-10-28 백테스트(ops/cycle_bt, 2020~ 스윕 418번) 최적값으로 교체:
            #   ① 되돌림 0.382 · 손절 꼭지 1.5% 바깥 · 익절 3R — 4시간 추세가 ①과 같을 때만 (+0.34R, 반대면 평균 손실 → 건너뜀)
            #   ② ① 익절 자리에서 반대로 · 손절 0.4% · 익절 꼭지까지 거리의 50% (+0.84R, 4시간이 ②와 같은 방향이면 +0.99R)
            #   ③ ② 익절 자리에서 ①과 같은 방향 · 손절 0.4% · 익절 ② 진입가까지 (+1.06R, 28번)
            e1 = C - sg * 0.382 * abs(T - C)
            s1 = T * (1 - sg * 0.015)
            t1 = e1 + sg * 3 * abs(e1 - s1)
            skip1 = (d4c != sg)
            e2 = t1
            s2 = t1 * (1 + sg * 0.004)
            t2 = e2 - sg * 0.5 * abs(T - e2)
            e3 = t2
            s3 = e3 * (1 - sg * 0.004)
            t3 = e2
            cy = dict(key=swc["key"], bull=bl, T=T, sg=sg, e1=e1, s1=s1, t1=t1, e2=e2, s2=s2, t2=t2, e3=e3, s3=s3, t3=t3,
                      stage=0, t=now, d4=d4c, dsg=dsg, x1272=dinf.get("x1272"))
            state["cyc1h"] = cy
            n1, n2 = ("롱", "숏") if bl else ("숏", "롱")
            try:   # 2026-10-28 사용자 "가격 지정할때 백테스트도": 각 자리를 과거 1시간 스윕 사례에 대입
                import bt_live as _B
                _H, _ev = _B.events(sweep1h, candles)
                bts = [_B.line(_B.check(_H, _ev, bl, T, e_, s_, t_, sd_, wait=w_)) for e_, s_, t_, sd_, w_ in
                       ((e1, s1, t1, sg, 72), (e2, s2, t2, -sg, 120), (e3, s3, t3, sg, 168))]
            except Exception as e3_:
                log("CYC1H bt ERR %s" % e3_); bts = ["백테스트 실패"] * 3
            # ②③은 앞 자리 익절이 난 경우만 세야 맞음 → bt_live(무조건 대입) 대신 GitHub 조건부 백테스트 값 표시
            bts[1] = ("과거 51회(① 익절 뒤·4시간 같은 방향) · 익절 31% · 평균 +0.99R" if d4c == -sg
                      else "과거 85회(① 익절 뒤) · 익절 33% · 평균 +0.84R")
            bts[2] = "과거 28회(② 익절 뒤) · 익절 39% · 평균 +1.06R (사례 적음)"
            log("CYC1H bt %s" % " | ".join(bts))   # 2026-10-28 사용자 "알림은 간단히": 백테스트 줄은 로그에만
            push(topic, "XRP 1시간 스윕 순환",
                 "%s 1시간 %s %s · 4시간 %s\n%s\n② %s %s / 손절 %s / 익절 %s\n③ %s %s / 손절 %s / 익절 %s\n취소: 1시간 %s %s 마감" % (
                     "🔴" if not bl else "🟢", "쌍봉" if not bl else "쌍바닥", _f(T), "상승" if d4c == 1 else "하락",
                     "① 건너뜀" if skip1 else "① %s %s / 손절 %s / 익절 %s" % (n1, _f(e1), _f(s1), _f(t1)),
                     n2, _f(e2), _f(s2), _f(t2), n1, _f(e3), _f(s3), _f(t3),
                     _f(s1), "위" if not bl else "아래"), "urgent", "dart")
        elif cy and cy.get("stage", 0) < 9:
            k2 = k15[-2:]
            hi = max([k["h"] for k in k2] + [price]); lo = min([k["l"] for k in k2] + [price])
            sg = cy["sg"]
            hit = lambda v, up: (hi >= v) if up else (lo <= v)
            last1 = h1c[-1]["c"]
            if (sg == -1 and last1 > cy["s1"]) or (sg == 1 and last1 < cy["s1"]) or now - cy["t"] > 5 * 86400:
                cy["stage"] = 9
                push(topic, "XRP 스윕 순환 종료", "순환 끝 (꼭지 %s) — 남은 대기 주문 취소" % _f(cy["T"]), "high", "warning")
            elif cy["stage"] < 3 and cy.get("f3") and hit(cy["t3"], sg == 1):
                cy["stage"] = 3
                bl = cy["bull"]; s4g = -sg   # ④ 방향 = ②와 같음
                tail = (max(k["h"] for k in k15[-4:]) if s4g == -1 else min(k["l"] for k in k15[-4:]))
                e4 = tail * (0.9995 if s4g == -1 else 1.0005)
                sw12 = (max(k["h"] for k in k15[-12:]) if s4g == -1 else min(k["l"] for k in k15[-12:]))
                s4 = max(sw12 * 1.002, e4 * 1.005) if s4g == -1 else min(sw12 * 0.998, e4 * 0.995)
                t4 = cy["T"] * (0.9925 if s4g == -1 else 1.0075)
                if cy.get("dsg") == s4g and cy.get("x1272"):
                    t4 = min(t4, cy["x1272"]) if s4g == -1 else max(t4, cy["x1272"])
                t4 = _liqcap(e4, t4, s4g)
                try:
                    import bt_live as _B
                    _H, _ev = _B.events(sweep1h, candles)
                    bt4 = _B.line(_B.check(_H, _ev, bl, cy["T"], e4, s4, t4, s4g, wait=168))
                except Exception as e4_:
                    bt4 = "백테스트 실패"; log("CYC1H bt4 ERR %s" % e4_)
                log("CYC1H bt4 %s" % bt4)
                push(topic, "XRP 스윕 순환 ④", "③ 익절 → ④ %s %s / 손절 %s / 익절 %s" % (
                    "롱" if s4g == 1 else "숏", _f(e4), _f(s4), _f(t4)), "urgent", "dart")
            # 체결 추적: ② 진입가(= ① 익절 자리)에 닿으면 f2, 그 뒤 ③ 진입가(꼭지 근처)에 닿으면 f3
            if cy.get("f2") and not cy.get("f3") and hit(cy["e3"], sg == -1):
                cy["f3"] = 1
            if not cy.get("f2") and hit(cy["e2"], sg == 1):
                cy["f2"] = 1
            state["cyc1h"] = cy
    except Exception as e:
        log("CYC1H ERR %s" % e)
    # 0x) 2026-10-23 사용자 "가격 변화에 따른 손절가 설정도 매 시간별로": 보유 중 1시간봉 마감마다 손절 추천가 계산
    #     숏 = max(1시간 슈퍼트렌드 선(하락일 때), 최근 6개 1시간봉 고점) + 0.2% / 롱은 반대. 손절은 줄이는 쪽으로만,
    #     지금 손절보다 0.0015 이상 좁혀질 때만 알림 (안 바뀌면 알림 없음). 거래소 손절을 바꾸면 화면을 보내 주면 봇에 반영
    try:
        hdx = cfg.get("hold") or {}
        if hdx.get("entry") and hdx.get("sl") and hdx.get("dir", "long") == "long":   # 2026-10-24: 숏은 손절 고정 (exit_bt)
            h1x = [k for k in candles("1H") if k["done"]]
            lastx = h1x[-1]["ts"]
            if state.get("trail1h_ts") != lastx:
                state["trail1h_ts"] = lastx
                shx = hdx.get("dir", "long") == "short"
                stx = supertrend([k for k in candles("15m") if k["done"]])[-1]   # 2026-10-24: 1시간 선은 너무 느려 15분 선 기준으로
                rec6 = h1x[-6:]
                if shx:
                    base = max([k["h"] for k in rec6] + ([stx[1]] if stx[0] == -1 else []))
                    new_sl = round(base * 1.002, 4)
                    new_sl = max(new_sl, round(price * 1.004, 4))
                    better = new_sl <= hdx["sl"] - 0.0015
                else:
                    base = min([k["l"] for k in rec6] + ([stx[1]] if stx[0] == 1 else []))
                    new_sl = round(base * 0.998, 4)
                    new_sl = min(new_sl, round(price * 0.996, 4))
                    better = new_sl >= hdx["sl"] + 0.0015
                # 2026-10-24 사용자: 깊은 하락 익절가(EMA20 − ATR×3)를 미리 걸 수 있게 매시간 같이 계산
                e20x = ema([k["c"] for k in h1x], 20)[-1]; a1x = atr(h1x[-30:], 14)
                dtp = round(e20x - 3 * a1x, 4) if shx else round(e20x + 3 * a1x, 4)
                dtp_ok = shx and dtp < price   # 2026-10-24: 롱은 미리 거는 급등 익절가 안 씀 (백테스트)
                tp_moved = dtp_ok and abs(dtp - (state.get("trail1h_dtp") or 0)) >= 0.002
                log("TRAIL1H %s cur %.4f rec %.4f st %s deepTP %.4f" % ("short" if shx else "long", hdx["sl"], new_sl, stx, dtp))
                send_sl = better and state.get("trail1h_sent") != new_sl
                if send_sl or tp_moved:
                    if send_sl:
                        state["trail1h_sent"] = new_sl
                    if dtp_ok:
                        state["trail1h_dtp"] = dtp
                    ent = hdx["entry"]; sz = hdx.get("size_usdt") or 0
                    pl = lambda px: (sz * ((ent - px) if shx else (px - ent)) / ent - sz * 0.00072) if sz else None
                    fm = lambda v: ("%s%s달러" % ("+" if v >= 0 else "−", format(abs(round(v)), ","))) if v is not None else ""
                    lines = ["보유 %s 진입 %.4f · 현재 %.4f" % ("숏" if shx else "롱", ent, price)]
                    if send_sl:
                        lines.append("손절 %.4f → %.4f 로 %s (이 가격 손절 시 %s)" % (hdx["sl"], new_sl, "내리기" if shx else "올리기", fm(pl(new_sl))))
                    else:
                        lines.append("손절 %.4f 그대로" % hdx["sl"])
                    if dtp_ok:
                        lines.append("깊은 %s 익절가 %.4f — 지정가로 미리 걸어 두기 (체결 시 %s)" % ("하락" if shx else "급등", dtp, fm(pl(dtp))))
                    lines.append("(15분 슈퍼트렌드 %.4f · 최근 6시간 %s %.4f · 1시간 EMA20 %.4f · ATR %.4f)" % (
                        stx[1], "고점" if shx else "저점", (max if shx else min)(k["h" if shx else "l"] for k in rec6), e20x, a1x))
                    push(topic, "XRP 손절·익절 조정 (1시간)", "\n".join(lines), "default", "lock")
    except Exception as e:
        log("TRAIL1H ERR %s" % e)
    # 0y) 2026-10-24 사용자 "1시간봉에서 깊이 하락했을 때 계산해서 그때 익절": 보유 중 가격이 1시간 EMA20 에서
    #     1시간 ATR 의 3배 이상 벌어지면(숏은 아래, 롱은 위) '깊은 하락/급등 — 지금 익절' 알림 (1시간봉마다 1번)
    try:
        hdy = cfg.get("hold") or {}
        if False and hdy.get("entry") and hdy.get("dir") == "short":   # 2026-10-24: 끔 — 3R 고정 익절이 더 나음 (exit_bt)   # 2026-10-24 백테스트: 롱은 급등에서 익절하면 손해 → 숏만
            h1y = [k for k in candles("1H") if k["done"]]
            e20 = ema([k["c"] for k in h1y], 20)[-1]
            a1 = atr(h1y[-30:], 14)
            shy = hdy.get("dir", "long") == "short"
            ext = ((e20 - price) if shy else (price - e20)) / a1 if a1 else 0
            inprof = (price < hdy["entry"]) if shy else (price > hdy["entry"])
            ky = "deep_%d" % (h1y[-1]["ts"] // 3600000)
            h1all = candles("1H")
            vavg = sum(k["v"] for k in h1y[-20:]) / 20 if len(h1y) >= 20 else 0
            vr = (h1all[-1]["v"] / vavg) if (vavg and not h1all[-1]["done"]) else 0
            if ext >= 3.0 and inprof and not state.get(ky):
                state[ky] = now
                sz = hdy.get("size_usdt") or 0
                pv = sz * ((hdy["entry"] - price) if shy else (price - hdy["entry"])) / hdy["entry"] - sz * 0.00072 if sz else None
                push(topic, "XRP 깊은 %s — 익절 자리%s" % ("하락" if shy else "급등", " (거래량 %.1f배 — 강함)" % vr if vr >= 3 else (" (거래량 %.1f배)" % vr if vr else "")),
                     "현재가 %.4f — 1시간 EMA20 %.4f 보다 ATR %.1f배 %s (과하게 벌어짐, 되돌림 잦은 자리)\n지금 시장가 익절 검토%s\n남겨 둘 거면 손절을 %.4f 로 바짝" % (
                         price, e20, ext, "아래" if shy else "위",
                         (" — 지금 정리하면 약 %s%s달러" % ("+" if pv >= 0 else "−", format(abs(round(pv)), ","))) if pv is not None else "",
                         price + a1 if shy else price - a1), "urgent", "moneybag")
            log("DEEP ext %.2f e20 %.4f atr %.4f" % (ext, e20, a1)) if ext >= 2.0 else None
    except Exception as e:
        log("DEEP ERR %s" % e)
    # (0u CRT 알림 — 2026-10-22 사용자 요청으로 삭제)
    # 0v) 2026-10-22 사용자 "중간에 반등하는 구간은 모르지, 너가 알려줘야지": config bounce_zones —
    #     하락 중 반등이 나올 수 있는 구간 ① 도착 알림 ② 그 구간을 찍은 뒤 15분봉이 위로 꺾여 마감하면 '반등 시작' 알림 (구간마다 한 번씩)
    try:
        hdz = cfg.get("hold") or {}
        d15z = [k for k in c15 if k["done"]]
        lz, pz = d15z[-1], d15z[-2]
        for z in cfg.get("bounce_zones", []):
            kz = "bz_%s_%s" % (z["lo"], z["hi"])
            if not state.get(kz + "_a") and z["lo"] * 0.999 <= price <= z["hi"] * 1.001:
                state[kz + "_a"] = now
                msg = "📍 반등 가능 구간 도착 %.4f — %s (%.4f~%.4f)\n아직 꺾이지 않음, 15분봉이 위로 꺾여 마감하면 다시 알림" % (price, z["name"], z["lo"], z["hi"])
                push(topic, "XRP 반등 구간", msg, "high", "round_pushpin")
            touched_z = state.get(kz + "_a") and min(k["l"] for k in d15z[-4:]) <= z["hi"]
            turned_z = lz["c"] > lz["o"] and lz["c"] > pz["h"]
            if touched_z and turned_z and not state.get(kz + "_b") and lz["c"] >= z["lo"]:
                state[kz + "_b"] = now
                hi4 = max(k["h"] for k in d15z[-8:])
                msg = "🔄 반등 시작 — %s (%.4f~%.4f)에서 15분봉 위로 꺾여 마감 %.4f" % (z["name"], z["lo"], z["hi"], lz["c"])
                if hdz.get("dir") == "short":
                    ent_z = float(hdz["entry"])
                    msg += "\n숏 보유 중 — 이익 일부 챙기거나 손절을 최근 고점 위 %.4f 로 내리기 검토 (그 자리 기준 이익 %+.1f%%)" % (
                        hi4 * 1.001, (1 - hi4 * 1.001 / ent_z) * 100)
                msg += "\n반등이 %.4f 위로 마감하면 반등이 커지는 신호" % hi4
                push(topic, "XRP 반등 시작", msg, "urgent", "arrows_counterclockwise")
    except Exception as e:
        log("BOUNCE ERR %s" % e)
    # 0t) 2026-10-21 사용자 확인("너의 판단은?" → 넣기로): 5분봉 청산 스윕 쌍봉(쌍바닥) 뒤
    #     첫 하락(상승)이 나오고, 첫 되돌림 고점(저점)이 스윕 고점을 못 넘고 다시 꺾여 마감하면 진입 알림
    try:
        import smc as _smc
        mem_ = state.get("liq_mem", {})
        dn5 = [(float(k), v[0]) for k, v in mem_.get("dn", {}).items()]
        up5 = [(float(k), v[0]) for k, v in mem_.get("up", {}).items()]
        try:
            u_, d_ = liq.clusters(price); up5 += list(u_); dn5 += list(d_)
        except Exception:
            pass
        c5 = candles("5m"); d5 = [k for k in c5 if k["done"]]
        sw5 = _smc.sweep_double(d5, dn5, up5)
        if sw5 and not sw5["broken"] and (state.get("rt_pend") or {}).get("ts") != sw5["ts"] and sw5["ic"] >= len(d5) - 3:
            state["rt_pend"] = dict(kind=sw5["kind"], inv=sw5["inv"], conf=sw5["conf"], ts=sw5["ts"], cts=d5[sw5["ic"]]["ts"], t=now, sent=False)
        RP = state.get("rt_pend")
        if RP and not RP.get("sent") and now - RP["t"] < 3 * 3600:
            bear = RP["kind"] == "bear"
            aft = [k for k in d5 if k["ts"] > RP["cts"]]
            if len(aft) >= 3:
                if bear:
                    ext_i = min(range(len(aft)), key=lambda i: aft[i]["l"]); ext = aft[ext_i]["l"]
                    drop = RP["inv"] - ext
                else:
                    ext_i = max(range(len(aft)), key=lambda i: aft[i]["h"]); ext = aft[ext_i]["h"]
                    drop = ext - RP["inv"]
                post = aft[ext_i + 1:]
                if drop >= RP["inv"] * 0.004 and len(post) >= 2:
                    pk = max(k["h"] for k in post) if bear else min(k["l"] for k in post)
                    rr = ((pk - ext) / drop) if bear else ((ext - pk) / drop)
                    L5, P5 = post[-1], post[-2]
                    turned5 = (L5["c"] < L5["o"] and L5["c"] < P5["l"]) if bear else (L5["c"] > L5["o"] and L5["c"] > P5["h"])
                    ok_hi = (pk < RP["inv"]) if bear else (pk > RP["inv"])
                    sl5 = RP["inv"] * (1.0015 if bear else 0.9985)
                    tp1 = ext * (1.0008 if bear else 0.9992)
                    tp2 = ext - 0.618 * drop if bear else ext + 0.618 * drop
                    # 2026-10-21 fix: skip late entries with bad reward/risk (12:25 alert: tp1 only 0.0006 below entry)
                    risk5 = abs(sl5 - price)
                    rw1 = (price - tp1) if bear else (tp1 - price)
                    rw2 = (price - tp2) if bear else (tp2 - price)
                    rr_ok = risk5 > 0 and rw1 >= 0.4 * risk5 and rw2 >= 1.2 * risk5
                    if 0.2 <= rr <= 0.70 and turned5 and ok_hi and not rr_ok:
                        RP["sent"] = True
                        log("RETEST SKIP rr=%.2f risk=%.4f rw1=%.4f rw2=%.4f" % (rr, risk5, rw1, rw2))
                    if 0.2 <= rr <= 0.70 and turned5 and ok_hi and rr_ok:
                        RP["sent"] = True
                        m5 = "%s %s 진입 — 5분 청산 스윕 뒤 첫 되돌림 %s %.4f 에서 다시 꺾임 (되돌림 %.0f%%)\n진입 지금(%.4f 부근)\n손절 %.4f (스윕 %s 위)\n익절 %.4f / %.4f" % (
                            "🔴" if bear else "🟢", "숏" if bear else "롱", "고점" if bear else "저점", pk, rr * 100, price, sl5,
                            "고점" if bear else "저점", tp1, tp2)
                        if (cfg.get("hold") or {}).get("entry"):
                            m5 += "\n(지금 보유 중 — 참고)"
                        entry_push(topic, "XRP 진입", m5, pk)
    except Exception as e:
        log("RETEST ERR %s" % e)
    # 0j) 2026-10-20 사용자 요청: Kronos 새 예측이 나올 때마다(30분) 짧은 알림
    try:
        KJ0 = kronos_remote(state)
        if KJ0 and time.time() - KJ0["made"] < 3600 and state.get("kr_sent") != KJ0["made"]:
            state["kr_sent"] = KJ0["made"]
            hd0 = cfg.get("hold") or {}
            head = "XRP %.4f" % price
            if hd0.get("entry"):
                e0 = float(hd0["entry"]); lg0 = hd0.get("dir", "long") == "long"
                head += " · 진입 %.4f (%+.1f%%)" % (e0, ((price / e0 - 1) if lg0 else (1 - price / e0)) * 100)
            # 2026-10-20 사용자("크로노스 제대로 알림"): 조용한 알림(low) → 소리 나는 기본 알림. 방향이나 대응이 바뀌면 소리·진동(high) + 제목에 표시
            kt0 = kronos_text(KJ0, price, hd0.get("dir"))
            act0 = kt0.split("대응 ")[-1].split(" ")[0]
            key0 = "%s|%s" % (KJ0["dir"], act0)
            chg0 = state.get("kr_key") not in (None, key0)
            state["kr_key"] = key0
            push(topic, "Kronos — 변화" if chg0 else "Kronos", head + "\n" + kt0, "high" if chg0 else "default", "crystal_ball")
    except Exception as e:
        log("KR30 ERR %s" % e)
    # 0l) 2026-10-20 사용자: 다음 예측 전에 가격이 예측 범위 끝에 먼저 닿으면 어떻게 할지 알림 (예측 한 번마다 1회)
    try:
        KH = kronos_remote(state)
        if KH and time.time() - KH["made"] < 5 * 3600:
            hdh = cfg.get("hold") or {}; lgh = hdh.get("dir", "long") == "long"
            dn_ = KH["dir"] == "DOWN"
            hit_ = (price <= KH["p10"]) if dn_ else (price >= KH["p90"])        # 예측한 방향 끝 도달
            # 2026-10-20 사용자("한 틱 넘었다고 빗나감"): 반대 끝을 스친 꼬리는 무시.
            #   빗나감 = 가격이 반대 끝을 0.3% 넘게 뚫음 OR 예측 뒤 마감된 15분봉 종가가 반대 끝을 0.1% 넘게 벗어남
            # 2026-10-20: p10~p90 는 "24시간 뒤 끝값" 범위라 그 사이 가격이 위아래로 넘나드는 건 정상.
            #   무효선은 경로 극값(hi: 경로 최고가 90분위 / lo: 경로 최저가 10분위)으로 판정
            edge_ = KH.get("hi", KH["p90"]) if dn_ else KH.get("lo", KH["p10"])
            sg_ = 1 if dn_ else -1                                             # 반대 끝 바깥 방향
            deep_ = sg_ * (price / edge_ - 1) >= 0.003
            cl_ = [c for c in c15 if c["done"] and c["ts"] / 1000 >= KH["made"]]
            close_ = bool(cl_) and sg_ * (cl_[-1]["c"] / edge_ - 1) >= 0.001
            miss_ = deep_ or close_                                            # 반대 끝 확실히 이탈 → 예측 빗나감
            kh = "kr_hit_%s" % KH["made"]
            if (hit_ or miss_) and not state.get(kh):
                state[kh] = now
                if hit_:
                    m_ = "예측 범위 끝 도달 (%.4f) — 24시간 예상 %s을 이미 다 함\n추가 %s 추격 금지" % (
                        KH["p10"] if dn_ else KH["p90"], "하락" if dn_ else "상승", "숏" if dn_ else "롱")
                    if hdh.get("entry"):
                        same = (lgh and not dn_) or (not lgh and dn_)
                        m_ += ("\n보유 %s — 절반 익절 고려, 나머지 손절 본전" if same else "\n보유 %s — 여기서 정리하지 말 것, 손절 %.4f 유지 (반등 자리)") % (
                            ("롱" if lgh else "숏",) if same else ("롱" if lgh else "숏", float(hdh.get("sl", 0) or 0)))
                    else:
                        m_ += "\n%s 진입 대기 — 15분 신호 나올 때" % ("롱" if dn_ else "숏")
                else:
                    m_ = "예측 빗나감 — 가격 %.4f가 예측 무효선(%.4f)을 확실히 넘음\n다음 예측까지 Kronos 무시, 15분 신호·추세 알림만 따를 것" % (
                        price, edge_)
                push(topic, "XRP Kronos", m_, "high", "dart")
    except Exception as e:
        log("KR HIT ERR %s" % e)
    # 0k) 2026-10-20: 보유 중인데 Kronos 24시간 예측이 반대 방향(경로 75% 이상, 추세, 중앙값이 지금보다 0.3% 넘게 불리)이면
    #     하락(상승) 전에 미리 정리 + 재진입가 알림. 예측 한 번(made)마다 1회
    try:
        hd_ = cfg.get("hold") or {}
        KJ = kronos_remote(state) if hd_ else None
        if hd_ and KJ and time.time() - KJ["made"] < 5 * 3600 and KJ.get("regime") == "TRENDING" and KJ["frac"] >= 0.75:
            lg_ = (hd_.get("dir", "long") == "long")
            against = (KJ["dir"] == "DOWN" and lg_) or (KJ["dir"] == "UP" and not lg_)
            worse = (KJ["p50"] < price * 0.997) if lg_ else (KJ["p50"] > price * 1.003)
            # 2026-10-20: 예측 뒤 가격이 이미 반대로(롱이면 위로) 움직여 기준가보다 0.1% 넘게 좋아졌거나 예측 범위 끝을 넘으면 예측이 낡은 것 → 정리 알림 안 보냄
            base_ = KJ.get("last", price)
            fresh = (price <= base_ * 1.001 and price < KJ["p90"]) if lg_ else (price >= base_ * 0.999 and price > KJ["p10"])
            worse = worse and fresh
            try:
                st1_ = supertrend([c for c in c1h if c["done"]])[-1][0]
                worse = worse and st1_ != (1 if lg_ else -1)
            except Exception:
                pass
            kk = "kr_exit_%s" % KJ["made"]
            if against and worse and not state.get(kk) and now - state.get("kr_exit_last", 0) > 7200:   # 30분마다 예측이 나와도 2시간에 한 번만
                state[kk] = now; state["kr_exit_last"] = now
                ent_ = float(hd_.get("entry", 0) or 0)
                pnl_ = ((price / ent_ - 1) if lg_ else (1 - price / ent_)) * 100 if ent_ else 0
                re_ = KJ["p10"] * 0.997 if lg_ else KJ["p90"] * 1.003          # 예측 범위 끝보다 더 깊게(꼬리)
                sl0 = float(hd_.get("sl", 0) or 0)
                re_sl = sl0 if sl0 and ((sl0 < re_ * 0.99) if lg_ else (sl0 > re_ * 1.01)) else (re_ * 0.985 if lg_ else re_ * 1.015)
                tps_ = [t["price"] for t in (hd_.get("tps") or [])]
                send("", "⚠ %s 전에 정리\n\n%s\n\n정리 지금(%.4f 부근, 진입 대비 %+.1f%%)\n재진입 %.4f\n손절 %.4f\n익절 %s" % (
                    "하락" if lg_ else "상승", kronos_text(KJ, price, hd_.get("dir")), price, pnl_, re_, re_sl, " / ".join("%.4f" % t for t in tps_) or "-"),
                    "urgent", "warning")
    except Exception as e:
        log("KR EXIT ERR %s" % e)
    # 0) 2026-10-18: 계획(진입가)이 바뀌면 바로 알림 — 직전에 보낸 계획과 진입가가 0.2% 넘게 달라지거나 관망↔진입이 바뀔 때 (15분에 한 번까지). 보유 중(첫 익절 전)에는 보내지 않음
    # 2026-10-25 사용자: 진입·익절 숫자 빼고 추세 정보(관망 / 4시간 방향)만 → 진입가가 아니라 관망↔방향·4시간 방향이 바뀔 때 알림
    psig = [pdir, t4p, round(LP["e"][0], 4) if LP else None]
    old = state.get("plan_sig2")
    moved = bool(old and len(old) > 2 and old[0] == pdir and old[2] and psig[2] and abs(psig[2] / old[2] - 1) > 0.003)   # 2026-11-05: 1차 진입가 0.3% 넘게 바뀌면 다시 알림(1시간에 한 번)
    if holding or old is None:
        state["plan_sig2"] = psig
    elif ((psig[:2] != old[:2] and now - state.get("plan_t", 0) > 900) or (moved and now - state.get("plan_t", 0) > 3600)) and t4p is not None and not cfg.get("reentry") and not cfg.get("hold"):   # 2026-10-24
        title = "계획 갱신 — 관망, 미체결 주문 취소" if pdir == "wait" else "계획 갱신 — %s 지정가" % ("숏" if pdir == "short" else "롱")
        push(topic, title, "현재가 %.4f\n\n%s" % (price, TT), "high", "arrows_counterclockwise")
        state["plan_sig2"] = psig; state["plan_t"] = now

    # 0f) 2026-11-05 사용자 "너처럼 미리 차트 확인해서 알림 보내도록": 1시간 추세가 막 바뀌었고(마감 확정) 일봉 추세와 같은 방향인데
    #     4시간은 아직 반대일 때 — Claude 가 손으로 주던 '되돌림 지정가 계획'(직전 3봉 고점→저점 다리의 0.5·0.618·0.786, 손절 다리 끝 위)을 숫자로 보냄. 검증 신호 아님
    try:
        h1d_ = [k for k in c1h if k["done"]]
        s1_ = supertrend(h1d_)
        d1_ = A["st1d"][0]
        if len(s1_) > 3 and s1_[-1][0] != s1_[-2][0] and s1_[-1][0] == d1_ and t4p is not None and t4p != d1_ and not cfg.get("hold"):
            fk_ = "flip1h_%d" % h1d_[-1]["ts"]
            if not state.get(fk_):
                state[fk_] = now
                sh_ = s1_[-1][0] == -1
                seg_ = h1d_[-3:]
                if sh_:
                    H_ = max(k["h"] for k in seg_); L_ = min(min(k["l"] for k in seg_), price); rg_ = H_ - L_
                    es_ = [max(L_ + f * rg_, price * 1.002) for f in (0.5, 0.618, 0.786)]
                    sl_ = H_ * 1.0025
                else:
                    L_ = min(k["l"] for k in seg_); H_ = max(max(k["h"] for k in seg_), price); rg_ = H_ - L_
                    es_ = [min(H_ - f * rg_, price * 0.998) for f in (0.5, 0.618, 0.786)]
                    sl_ = L_ * 0.9975
                av_ = sum(es_) / 3; r_ = abs(sl_ - av_)
                t1_ = av_ - 1.5 * r_ if sh_ else av_ + 1.5 * r_
                t2_ = av_ - 3 * r_ if sh_ else av_ + 3 * r_
                nm_ = "숏" if sh_ else "롱"
                push(topic, "XRP 1시간 추세 전환 — %s 되돌림 계획" % nm_,
                     ("%s 1시간 추세 %s 전환 (마감 %.4f) · 일봉 같은 방향 · 4시간은 아직 반대\n"
                      "되돌림 지정가 (지금 쫓아가지 말 것)\n1차 30%%: %.4f\n2차 30%%: %.4f\n3차 30%%: %.4f\n예비 10%%\n"
                      "손절 %.4f (고정)\n익절 절반 %.4f / 절반 %.4f (평균 %.4f 기준)\n취소: 1시간봉 %.4f %s 마감\n"
                      "20배 이하 · 검증 신호 아님 (4시간봉이 %.4f %s 마감하면 추세 모두 일치)") % (
                         "📉" if sh_ else "📈", "하락" if sh_ else "상승", h1d_[-1]["c"], es_[0], es_[1], es_[2], sl_, t1_, t2_, av_,
                         H_ if sh_ else L_, "위" if sh_ else "아래", supertrend([k for k in candles("4H") if k["done"]])[-1][1], "아래" if sh_ else "위"),
                     "high", "chart_with_downwards_trend" if sh_ else "chart_with_upwards_trend")
    except Exception as e:
        log("FLIP PLAN ERR %s" % e)
    # 1) 사용자가 정한 고정 가격 (한 번 울리면 0.3% 반대로 벗어나야 다시 울림)
    for lv in cfg.get("levels", []):
        p, side, note = lv["price"], lv["dir"], lv["note"]
        key = "lv_%s_%s" % (p, side)
        hit = (side == "up" and price >= p) or (side == "down" and price <= p)
        if hit and state.get(key, True):
            send("", "%.4f %s  %s" % (p, "↑" if side == "up" else "↓", note), "urgent", "rotating_light")
            state[key] = False
        elif not hit and ((side == "up" and price < p * 0.997) or (side == "down" and price > p * 1.003)):
            state[key] = True

    # 2) 자동 계획의 진입 구간 도달 (같은 진입가는 2시간에 한 번)
    near = (P["dir"] == "short" and price >= P["entry"] * 0.9985) or (P["dir"] == "long" and price <= P["entry"] * 1.0015)
    ek = "entry_%s_%.3f" % (P["dir"], P["entry"])
    # 2026-10-20 사용자 "진입은 15분, 매도는 1시간으로 진행" (rule=15in_1hout): 자동 계획 진입·분할 진입 알림 끔, 진입은 15분 신호로만
    R15 = cfg.get("rule") == "15in_1hout"
    if near and not holding and not R15 and now - state.get(ek, 0) > 7200 and P["rr"] >= 1.5:
        state[ek] = now
        state["trade"] = dict(dir=P["dir"], entry=P["entry"], sl=P["sl"], tp1=P["tp1"], tp2=P["tp2"], t=now, hit=[])
        send("XRP %s entry zone" % P["dir"].upper(), "%s 진입 구간 도달" % ("숏" if P["dir"] == "short" else "롱"), "urgent", "dart")

    for nm, ep, dr in S["entries"]:
        hit = (dr == "short" and price >= ep * 0.9985) or (dr == "long" and price <= ep * 1.0015)
        sk = "split_%s_%.3f" % (nm, ep)
        if hit and not holding and not R15 and now - state.get(sk, 0) > 7200:
            state[sk] = now
            send("", "%s 진입가 %.4f 도달 (분할 계획)" % (nm, ep), "urgent", "dart")

    # 2b) 진입 구간 알림 뒤 그 계획의 익절·손절 도달 (24시간 동안, 각각 한 번)
    tr = state.get("trade")
    if tr and now - tr["t"] < 86400:
        sh = tr["dir"] == "short"
        kor = "숏" if sh else "롱"
        checks = [("tp1", tr["tp1"], price <= tr["tp1"] if sh else price >= tr["tp1"], "%s 1차 익절가 %.4f 도달 — 절반 익절, 손절을 진입가 %.4f로" % (kor, tr["tp1"], tr["entry"]), "tada"),
                  ("tp2", tr["tp2"], price <= tr["tp2"] if sh else price >= tr["tp2"], "%s 2차 익절가 %.4f 도달 — 나머지 익절" % (kor, tr["tp2"]), "tada"),
                  ("sl", tr["sl"], price >= tr["sl"] if sh else price <= tr["sl"], "%s 손절가 %.4f 도달 — 손절 체결 확인" % (kor, tr["sl"]), "x")]
        for k, lvl, hit, msg, tg in checks:
            if hit and k not in tr["hit"]:
                tr["hit"].append(k)
                send("", msg, "urgent", tg)
        if "sl" in tr["hit"] or "tp2" in tr["hit"]:
            state["trade"] = None

    # 2d) 2026-10-18: 보유 포지션 관리 (config hold) — 익절가 도달(재진입 계획 동봉), 봉 마감 조건 충족 시 손절 올리기 알림
    hold = cfg.get("hold")
    if hold:
        lg = hold.get("dir", "long") == "long"
        for t in hold.get("tps", []):
            hk = "hold_tp_%s" % t["price"]
            if ((price >= t["price"]) if lg else (price <= t["price"])) and not state.get(hk):
                state[hk] = now
                if t["price"] == tp0: holding = False   # 첫 익절 도달 → 이 알림부터 재진입 계획 표시
                if R15:   # 일부 익절·본전 손절 안 함 — 참고만
                    send("", "목표가 %.4f 도달 (참고) — 매도는 1시간 추세 반대 전환 마감 때" % t["price"], "high", "tada")
                else:
                    send("", "익절가 %.4f 도달 — %s" % (t["price"], t.get("note", "체결 확인, 아래 계획으로 재진입 준비")), "urgent", "tada")
        bars = {"4H": None, "1D": c1d}
        for r in hold.get("trail", []):
            rk = "hold_trail_%s_%s" % (r["tf"], r["price"])
            if state.get(rk) or R15: continue
            cs = bars.get(r["tf"])
            if cs is None:
                cs = candles("4H"); bars["4H"] = cs
            dn = [c for c in cs if c["done"]]
            if dn and ((dn[-1]["c"] > r["price"]) if lg else (dn[-1]["c"] < r["price"])):
                state[rk] = now
                send("", "%s봉 %.4f %s 마감 — 손절을 %.4f로 올리세요" % ("4시간" if r["tf"] == "4H" else "일", dn[-1]["c"], "위" if lg else "아래", r["sl"]), "urgent", "shield")

    # 2e) 2026-10-19: 청산 물량대 접근 (가장 큰 위·아래 물량대에 0.3% 안으로 들어오면, 같은 물량대는 6시간에 한 번)
    for side, lst in (("위", lq_up), ("아래", lq_dn)):
        if not lst: continue
        k, v = max(lst, key=lambda kv: kv[1])
        qk = "liqz_%s" % k
        if abs(price - k) / k < 0.003 and now - state.get(qk, 0) > 21600:
            state[qk] = now
            send("", "청산 물량대 %.4f 접근 (%s %.1f백만 달러) — %s" % (k, side, v / 1e6,
                 "숏 청산이 터지면 급등 후 꼬리 주의, 익절 기회" if side == "위" else "롱 청산 사냥 꼬리 주의, 손절 위치 확인"), "high", "magnet")
    # 2f) 실제 청산 폭발 — 최근 15분 한쪽 청산 100만 달러 이상 (30분에 한 번)
    try:
        l15, s15 = liq.recent_liq(15)
        big = max(l15, s15)
        if big >= cfg.get("liq_burst_usd", 1000000) and now - state.get("liq_burst", 0) > 1800:
            state["liq_burst"] = now
            send("", "실제 청산 폭발 — 15분간 %s 청산 %.1f백만 달러 (%s)" % ("롱" if l15 > s15 else "숏", big / 1e6,
                 "투매 끝 반등 가능성" if l15 > s15 else "숏 스퀴즈, 과열 주의"), "urgent", "boom")
    except Exception as e:
        log("LIQ15 ERR %s" % e)
    # 2026-10-19: 스윕 신호 점수 (최대 8) — 4시간 추세 2점, 1시간·일봉 추세 각 1점, 1시간 RSI 과매도/과매수 1점,
    #   4시간 RSI 여유 1점, 4시간 EMA50 같은 쪽 1점, 쓸린 물량 100만 달러 이상 1점 → 6점 이상 90%, 4~5점 60%, 2~3점 30%, 그 아래 진입 안 함
    def sweep_score(bu, usd, px, h1=None, h4=None, d1=None):
        d = 1 if bu else -1
        _TTL["4H"] = 300
        h1 = h1 or [c for c in c1h if c["done"]]
        h4 = h4 or [c for c in candles("4H") if c["done"]]
        d1 = d1 or [c for c in c1d if c["done"]]
        t4, t1_, td = supertrend(h4)[-1][0], supertrend(h1)[-1][0], supertrend(d1)[-1][0]
        r1 = rsi.rsi([c["c"] for c in h1])[-1]
        r4 = rsi.rsi([c["c"] for c in h4])[-1]
        e4 = ema([c["c"] for c in h4], 50)[-1]
        return score_sweep(bu, usd, px, h1, h4, d1)
    # 2j) 2026-10-19: 청산 물량 자리 스윕 → 쌍바닥(쌍봉) → 되돌림 확정 알림. 쓸린 물량은 지도에서 사라지므로 72시간 기억해 둠
    try:
        mem = state.setdefault("liq_mem", {"dn": {}, "up": {}})
        for side, arr in (("dn", lq_dn), ("up", lq_up)):
            for p_, v_ in arr:
                k_ = "%.4f" % p_
                mem[side][k_] = [max(v_, mem[side].get(k_, [0])[0]), now]
            for k_ in [k for k, v in mem[side].items() if now - v[1] > 72 * 3600]:
                mem[side].pop(k_)
        dn_all = [(float(k), v[0]) for k, v in mem["dn"].items()]
        up_all = [(float(k), v[0]) for k, v in mem["up"].items()]
        for nm, cs_ in (("15분", c15), ("1시간", c1h)):
            sw = smc.sweep_double(cs_, dn_all, up_all)
            if not sw or sw["broken"] or sw["ic"] < len([c for c in cs_ if c["done"]]) - 2:
                continue
            sk = "swp_%s_%s" % (nm, sw["ts"])
            if state.get(sk):
                continue
            state[sk] = now
            bu = sw["kind"] == "bull"
            txt = "%s %s — 청산 물량 %.4f(%.1f백만) %s 뒤 %s %.4f · %.4f, %.4f 마감으로 되돌림 확정 → %s 신호 (무효: %.4f %s 마감)" % (
                nm, "청산 스윕 쌍바닥" if bu else "청산 스윕 쌍봉", sw["level"], sw["usd"] / 1e6, "아래로 찌른" if bu else "위로 찌른",
                "저점" if bu else "고점", sw["p1"], sw["p2"], sw["conf"], "반등" if bu else "하락", sw["inv"], "아래" if bu else "위")
            # 2026-10-19 v5: 스윕 신호는 1차에 한 번에 진입(V자라 2·3차가 안 채워짐). 진입 비중은 1시간·4시간·일봉 점수로 결정
            sc, why = sweep_score(bu, sw["usd"], price)
            size = size_of(sc)   # 10점 만점
            rg = abs(sw["conf"] - sw["inv"]); sg = -1 if bu else 1
            sl = sw["inv"] * (0.99 if bu else 1.01)   # 다듬기: 바닥 -1% (검증상 -0.3%는 꼬리에 털림)
            risk = abs(sw["conf"] - sl)
            far_pct = ((sw["conf"] / sw["inv"] - 1) if bu else (1 - sw["conf"] / sw["inv"])) * 100
            # 2026-10-19 v2 익절: 직전 1시간 스윙 고점(숏은 저점) 저항 바로 앞 — 10/18 사례에서 바닥 높이 방식은 너무 가깝고(30분 만에 도달)
            #   청산 물량 방식은 너무 멀었음(1.3273 미도달, 최고 1.3212). 1차 = 진입가 +1.5% 넘는 첫 스윙 고점 -0.15%, 2차 = 그 다음 스윙 고점 -0.15%
            #   (위 청산 물량이 더 가까우면 그 앞 0.2%로 당김). 스윙이 없으면 예전 방식
            hh = [c for c in c1h if c["done"]][-72:]
            if bu:
                pk = sorted({round(hh[i]["h"], 4) for i in range(2, len(hh) - 2) if hh[i]["h"] == max(x["h"] for x in hh[i - 2:i + 3]) and hh[i]["h"] > sw["conf"] * 1.015})
            else:
                pk = sorted({round(hh[i]["l"], 4) for i in range(2, len(hh) - 2) if hh[i]["l"] == min(x["l"] for x in hh[i - 2:i + 3]) and hh[i]["l"] < sw["conf"] * 0.985}, reverse=True)
            lv_ = [p_ for p_, v_ in (up_all if bu else dn_all) if v_ >= 5e5 and ((p_ > sw["conf"] * 1.01) if bu else (p_ < sw["conf"] * 0.99))]
            cap = ((min(lv_) * 0.998) if bu else (max(lv_) * 1.002)) if lv_ else None
            pk = [p_ for p_ in pk if ((p_ * 0.9985 >= sw["conf"] + risk) if bu else (p_ * 1.0015 <= sw["conf"] - risk))]   # 다듬기: 1차는 손절폭 1배 이상
            if pk:
                t1 = pk[0] * (0.9985 if bu else 1.0015)
                nx = [p_ for p_ in pk[1:] if ((p_ > pk[0] * 1.004 and p_ * 0.9985 >= sw["conf"] + 2 * risk) if bu else (p_ < pk[0] * 0.996 and p_ * 1.0015 <= sw["conf"] - 2 * risk))]   # 다듬기: 2차는 2배 이상
                t2 = nx[0] * (0.9985 if bu else 1.0015) if nx else (cap or sw["conf"] - sg * risk * 3.0)
                if cap and ((t2 > cap) if bu else (t2 < cap)):
                    t2 = cap
                if (t1 > t2) if bu else (t1 < t2):
                    t1, t2 = t2, t1
            else:
                t1 = sw["conf"] - sg * risk * 2.0
                t2 = cap if cap and ((cap > t1) if bu else (cap < t1)) else sw["conf"] - sg * risk * 4.0
            # 2026-10-19 재진입가: 2차 익절 뒤 되돌림 — 첫 저항(뚫으면 지지)보다 0.5% 더 깊게, 저항이 없으면 바닥~2차 익절 0.382 되돌림
            re_ = (pk[0] * (0.995 if bu else 1.005)) if pk else (t2 + sg * abs(t2 - sw["inv"]) * 0.382)
            # 재진입 손절: 바닥~2차 익절 구간 절반보다 0.3% 더 아래(숏은 위) — 넓게
            mid_ = (sw["inv"] + t2) / 2
            re_sl = mid_ * (0.997 if bu else 1.003)
            if (re_sl >= re_) if bu else (re_sl <= re_):
                re_sl = re_ * (0.985 if bu else 1.015)
            # 재진입 익절: 2차 익절 위의 다음 저항 -0.15%, 그다음 저항(청산 물량이 더 가까우면 그 앞 0.2%)
            nx2 = [p_ for p_ in pk if ((p_ > t2 * 1.002) if bu else (p_ < t2 * 0.998))]
            rt1 = nx2[0] * (0.9985 if bu else 1.0015) if nx2 else t2 - sg * abs(t2 - re_)
            nx3 = [p_ for p_ in nx2[1:] if ((p_ > nx2[0] * 1.004) if bu else (p_ < nx2[0] * 0.996))] if nx2 else []
            rt2 = nx3[0] * (0.9985 if bu else 1.0015) if nx3 else rt1 - sg * abs(rt1 - re_)
            if cap and ((rt1 > cap) if bu else (rt1 < cap)):
                rt1 = cap
            if cap and ((rt2 > cap) if bu else (rt2 < cap)):
                rt2 = cap
            if abs(rt2 - rt1) < 1e-4:
                rt2 = None
            chase = (price - sw["conf"]) * -sg > rg * 0.5 or abs(price / sw["conf"] - 1) > 0.004
            late = far_pct > 1.5   # 다듬기: 확정가가 바닥에서 1.5% 넘게 위면 늦음 (검증: 1.5% 안 +0.36R, 밖 0R)
            tr1h = supertrend([c for c in c1h if c["done"]])[-1][0]
            re_ok = (tr1h == 1) if bu else (tr1h == -1)   # 다듬기: 재진입은 1시간 추세가 같은 방향일 때만 (검증상 역추세 재진입 손해)
            if late:
                size = 0
            ct_ = not ((tr1h == 1) if bu else (tr1h == -1))   # 2026-10-24: 1시간 추세 반대면 진입 알림 금지
            ok_ = size >= 60 and not ct_
            hd = ("🟢 매수 신호 — " if bu else "🔴 매도(숏) 신호 — ") if ok_ else ("🟡 약한 매수 — " if bu else "🟡 약한 매도 — ") if size else "⚪ 참고만 — "
            txt = hd + txt
            try:   # 2026-10-20 오더블록 함정 필터
                import ob as _ob
                _TTL["4H"] = 300
                on_ = _ob.note(bu, price, candles("4H"))
                if on_:
                    txt += "\n" + on_
            except Exception as e:
                log("OB ERR %s" % e)
            if late:
                txt += "\n진입 안 함 — 바닥보다 %.1f%% 위라 늦음" % far_pct
            elif size == 0 or ct_:
                txt += "\n진입 안 함" + (" — 1시간 추세 반대 (역추세 매매 안 함)" if ct_ else "")
            elif chase:
                txt += "\n이미 %.4f까지 감 — 추격 금지" % price
            else:
                txt += "\n진입 지금(%.4f 부근)\n손절 %.4f\n익절 %.4f / %.4f (절반씩, 손절 고정)" % (sw["conf"], sl, t1, t2)
                # 2026-10-19: 새 진입 기준 청산가(격리 20배, 유지증거금 0.5%) — 손절이 청산가보다 먼저 오는지 확인
                lev = float(cfg.get("leverage", 20) or 20)
                liq_ = sw["conf"] * (1 - 1 / lev + 0.005) if bu else sw["conf"] * (1 + 1 / lev - 0.005)
                txt += "\n청산가 약 %.4f (%d배, 새 진입 기준)" % (liq_, lev)
                if (sl <= liq_ * 1.003) if bu else (sl >= liq_ * 0.997):
                    txt += " ⚠ 손절이 청산가와 겹침 — 배율을 낮출 것"
                if re_ok:
                    txt += "\n\n재진입 %.4f\n손절 %.4f\n익절 %s" % (re_, re_sl, ("%.4f / %.4f" % (rt1, rt2)) if rt2 else "%.4f" % rt1)
            # 2026-10-22 사용자 "계속 이런 알람이 오지": 보유 중엔 진입 계획(진입%·손절·익절·재진입) 알림을 보내지 않음.
            #   같은 방향 신호 = 기록만, 반대 방향 신호 = 짧은 경고 한 줄
            if holding:
                same_ = (hold0.get("dir") == "short") == (not bu)
                if same_:
                    log("SWEEP SIG skip (보유와 같은 방향) | " + txt.replace("\n", " / ")[:200])
                else:
                    send("", "⚠ 보유 %s에 불리한 신호 — 15분 청산 스윕 %s (무효: %.4f %s 마감)\n손절가만 확인하세요" % (
                        "숏" if hold0.get("dir") == "short" else "롱", "쌍바닥" if bu else "쌍봉", sw["inv"], "아래" if bu else "위"), "high", "warning")
            elif ok_:   # 2026-10-22: 약한 신호(🟡, 비중 60% 미만)·참고 신호는 알림 안 보냄
                send("", txt, "urgent", "dart")
            else:
                # 2026-10-22 사용자 "15분봉도 제공해줘 내가 판단할께": 포지션 없을 때 약한·역추세 15분 스윕도 '참고' 알림(보통 우선순위)
                tr_txt = "1시간 추세와 같은 방향" if ((tr1h == 1) if bu else (tr1h == -1)) else "⚠ 1시간 추세 반대"
                send("", "📊 참고 — 15분 청산 스윕 (판단은 직접, %s)\n" % tr_txt + txt, "default", "mag")
    except Exception as e:
        log("SWP ERR %s" % e)
    # 2i) 2026-10-19: 주봉 RSI × 노란선(RSI 14 평균) 크로스 — Steph 영상 신호. 아래로 마감하면 큰 조정 신호, 위로 마감하면 반등 신호
    try:
        _TTL["1Wutc"] = 1800
        cw = candles("1Wutc")
        clw = [k["c"] for k in cw]
        def _wk(cl):
            r = rsi.rsi(cl)
            m = [None if i < 13 or None in r[i - 13:i + 1] else sum(r[i - 13:i + 1]) / 14 for i in range(len(r))]
            return r, m
        rw, mw = _wk(clw)
        wts = cw[-1]["ts"]
        # (1) 직전 주봉이 막 마감하며 크로스 확정
        if cw[-2]["done"] and None not in (mw[-2], mw[-3]):
            dn = rw[-2] < mw[-2] and rw[-3] >= mw[-3]
            up = rw[-2] > mw[-2] and rw[-3] <= mw[-3]
            if (dn or up) and not state.get("wk_x_%s" % cw[-2]["ts"]):
                state["wk_x_%s" % cw[-2]["ts"]] = now
                send("", "주봉 RSI %s 확정 — RSI %.1f / 노란선 %.1f, 주봉 종가 %.4f\n%s" % (
                    "노란선 아래로 마감(하락 신호)" if dn else "노란선 위로 마감(반등 신호)", rw[-2], mw[-2], clw[-2],
                    "과거엔 이후 몇 주간 -12%~-40% 조정이 많았음 — 재진입은 서두르지 말 것" if dn else "약세 신호 해제 — 1.50 위 주봉 마감이면 추세 전환 확인"),
                    "urgent" if dn else "high", "rotating_light" if dn else "chart_with_upwards_trend")
        # (2) 이번 주(미마감): 크로스가 나는 가격 계산
        lo_, hi_ = clw[-1] * 0.5, clw[-1] * 2.0
        side = lambda p: (lambda r, m: r[-1] - m[-1])(*_wk(clw[:-1] + [p]))
        for _ in range(40):
            md = (lo_ + hi_) / 2
            if side(md) > 0: hi_ = md
            else: lo_ = md
        thr = (lo_ + hi_) / 2
        above = rw[-1] >= mw[-1] if mw[-1] is not None else True
        state["wk_thr"] = round(thr, 4)
        # 이번 주 장중에 노란선 아래로 내려가면 1회 경고
        if mw[-1] is not None and not above and not state.get("wk_warn_%s" % wts):
            state["wk_warn_%s" % wts] = now
            send("", "주봉 RSI가 노란선 아래로 내려감(아직 미확정) — RSI %.1f / 노란선 %.1f\n이번 주 종가가 %.4f 아래면 하락 신호 확정 (마감: 월 00:00 UTC = 월 09:00 KST)" % (rw[-1], mw[-1], thr), "high", "warning")
        # 일요일 12:00 UTC 이후, 마감 12시간 전 1회 안내
        tm = time.gmtime(now)
        if tm.tm_wday == 6 and tm.tm_hour >= 12 and not state.get("wk_eve_%s" % wts):
            state["wk_eve_%s" % wts] = now
            send("", "주봉 마감 12시간 전 — 지금 %.4f, 기준선 %.4f\n%s" % (price, thr,
                 ("기준선 위 마감이면 하락 신호 피함" if price >= thr else "이대로 마감하면 주봉 RSI 하락 신호 확정") + " (RSI %.1f / 노란선 %.1f)" % (rw[-1], mw[-1] or 0)),
                 "high" if price < thr * 1.02 else "default", "hourglass")
    except Exception as e:
        log("WK ERR %s" % e)
    # 2h) 2026-10-19: RSI 다이버전스 새로 생기면 알림 (같은 꼭지는 한 번만)
    # 2026-10-19 v2: 알렸던 다이버전스가 깨지지 않고 기한(12봉) 지나 사라지면 소멸 알림 1회
    for nm in ("15분", "1시간"):
        ak = "div_active_" + nm
        act = state.get(ak)
        cur = DV.get(nm)
        if act and (not cur or "div_%s_%s" % (nm, cur["ts"]) != act["k"]):
            if not state.get(act["k"] + "_x"):
                state[act["k"] + "_x"] = now
                send("", "%s %s 다이버전스 소멸 — 무효선 %.4f 안 깨졌지만 12봉 안에 %s 이어지지 않아 신호 끝" % (nm, "상승" if act["kind"] == "bull" else "하락", act["inv"], "반등" if act["kind"] == "bull" else "하락"), "default", "hourglass")
            state.pop(ak, None)
        if cur and not cur["broken"]:
            state[ak] = dict(k="div_%s_%s" % (nm, cur["ts"]), kind=cur["kind"], inv=cur["inv"])
        elif cur and cur["broken"]:
            state.pop(ak, None)
    for nm, d_ in DV.items():
        dk = "div_%s_%s" % (nm, d_["ts"])
        if d_["broken"]:
            # 무효 알림 (같은 다이버전스는 한 번만, 생겼다는 알림을 보낸 것만)
            if state.get(dk) and not state.get(dk + "_x"):
                state[dk + "_x"] = now
                send("", "%s %s 다이버전스 무효 — %s봉이 %.4f %s에서 마감, 신호 깨짐" % (nm, "상승" if d_["kind"] == "bull" else "하락", nm,
                     d_["inv"], "아래" if d_["kind"] == "bull" else "위"), "high", "x")
            continue
        if not state.get(dk):
            state[dk] = now
            if d_["kind"] == "bull":
                txt = "%s RSI 상승 다이버전스 — 가격 저점 %.4f→%.4f 낮아졌는데 RSI %.0f→%.0f 높아짐: 하락 힘이 빠지는 반등 신호 (무효: %s봉 %.4f 아래 마감)" % (nm, d_["p1"], d_["p2"], d_["r1"], d_["r2"], nm, d_["inv"])
            else:
                txt = "%s RSI 하락 다이버전스 — 가격 고점 %.4f→%.4f 높아졌는데 RSI %.0f→%.0f 낮아짐: 상승 힘이 빠지는 하락 신호 (무효: %s봉 %.4f 위 마감)" % (nm, d_["p1"], d_["p2"], d_["r1"], d_["r2"], nm, d_["inv"])
            if d_.get("weak"):
                txt += "\n⚠ 약한 신호: 1시간 추세(%s)를 거스름 — 깨질 확률 높음, 이것만으로 진입하지 말 것" % ("하락" if d_["kind"] == "bull" else "상승")
            send("", txt, "high", "chart_with_downwards_trend" if d_["kind"] == "bear" else "chart_with_upwards_trend")

    # 2g) 2026-10-19: 전일 고점·저점 스윕 후 되돌림 (15분 마감 기준, 하루 한 번씩)
    try:
        pdh, pdl = smc.pdhl(c1d)
        lcs = [c for c in c15 if c["done"]][-1]
        day = datetime.datetime.utcnow().date().isoformat()
        # 2026-10-22 사용자 "왜 이런 가짜 알람이 계속 오지": 1.3308 을 0.0005 찌르고 0.0002 위 마감 → 알림 순간 현재가 1.3303(이미 아래)
        #   → 최소 0.15% 찌르고 0.05% 이상 되찾아 마감 + 보내는 순간 현재가도 기준 위(아래)일 때만. 1시간 추세 반대면 낮은 우선순위로 표시
        st1_ = supertrend([k for k in c1h if k["done"]])[-1][0]
        if pdl and lcs["l"] < pdl * 0.9985 and lcs["c"] > pdl * 1.0005 and price > pdl and state.get("sw_pdl") != day:
            state["sw_pdl"] = day
            ag_ = st1_ == -1
            send("", "전일 저점 %.4f 아래(%.4f)를 쓸고 위에서 마감 — 롱 손절 털기 후 반등 신호%s" % (
                pdl, lcs["l"], "\n⚠ 1시간 추세는 하락 — 이것만으로 진입 금지" if ag_ else ""), "low" if ag_ else "high", "broom")
        if pdh and lcs["h"] > pdh * 1.0015 and lcs["c"] < pdh * 0.9995 and price < pdh and state.get("sw_pdh") != day:
            state["sw_pdh"] = day
            ag_ = st1_ == 1
            send("", "전일 고점 %.4f 위(%.4f)를 쓸고 아래에서 마감 — 숏 손절 털기 후 하락 신호%s" % (
                pdh, lcs["h"], "\n⚠ 1시간 추세는 상승 — 이것만으로 진입 금지" if ag_ else ""), "low" if ag_ else "high", "broom")
    except Exception as e:
        log("SMC ERR %s" % e)

    # 2c) 15분봉 마감 기준 가격 알림 (config close_alerts)
    d15c = [c for c in c15 if c["done"]]
    lc15 = d15c[-1]
    for ca in cfg.get("close_alerts", []):
        ck2 = "close_%s_%s" % (ca["price"], ca["dir"])
        hit = (ca["dir"] == "down" and lc15["c"] < ca["price"]) or (ca["dir"] == "up" and lc15["c"] > ca["price"])
        if hit and state.get(ck2) != lc15["ts"]:
            state[ck2] = lc15["ts"]
            send("", "15분 마감 %.4f — %s" % (lc15["c"], ca["note"]), "urgent", "rotating_light")

    # 3) 슈퍼트렌드 전환 (마감 봉 기준) — 15분·1시간·일봉
    for name, cs, ck in (("15분", c15, "st_15m"), ("1시간", c1h, "st_1h"), ("일봉", c1d, "st_1d")):
        done = [c for c in cs if c["done"]]
        st = supertrend(done)
        cur, prev = st[-1][0], st[-2][0]
        stamp = done[-1]["ts"]
        if cur != prev and state.get(ck) != stamp:
            state[ck] = stamp
            hdx0 = cfg.get("hold") or {}
            if cfg.get(ck, True) or (ck != "st_15m" and hdx0.get("entry")):   # 보유 중 정리 알림은 설정과 관계없이 항상
                big = ck != "st_15m"; exit_al = False
                # 2026-10-22 사용자 "왜 잘못된 알람이 오지": 숏 보유 중 하락 전환인데 '계획 방향이 바뀝니다'로 나가 혼동 → 보유 방향 기준으로 문구
                hdw = cfg.get("hold") or {}
                if ck == "st_1h" and hdw.get("entry"):
                    good_ = (hdw.get("dir") == "short" and cur == -1) or (hdw.get("dir", "long") == "long" and cur == 1)
                    tail_ = " — 보유 %s에 유리, 그대로 유지" % ("숏" if hdw.get("dir") == "short" else "롱") if good_ else ""
                else:
                    tail_ = " — 추세 전환, 계획 방향이 바뀝니다" if ck == "st_1h" else ""
                msg = "%s 슈퍼트렌드 %s 전환 (기준선 %.4f)%s" % (name, "초록(상승)" if cur == 1 else "빨강(하락)", st[-1][1], tail_)
                # 2026-10-20: 보유 포지션과 반대로 1시간 추세가 바뀌면 손절까지 기다리지 말고 정리 (손실 줄이기 기준)
                hdx = cfg.get("hold") or {}
                if ck in ("st_1h", "st_1d") and hdx.get("entry") and ((hdx.get("dir", "long") == "long" and cur == -1) or (hdx.get("dir") == "short" and cur == 1)):
                    ex_ = float(hdx["entry"]); lgx = hdx.get("dir", "long") == "long"
                    msg = "⚠ %s 정리 — %s 추세 %s 전환, 손절(%.4f)까지 기다리지 말 것\n정리 지금(%.4f 부근, 진입 대비 %+.1f%%)\n\n" % (
                        "롱" if lgx else "숏", name, "하락" if cur == -1 else "상승", float(hdx.get("sl", 0) or 0), price,
                        ((price / ex_ - 1) if lgx else (1 - price / ex_)) * 100) + msg
                    big = True; exit_al = True   # 2026-10-20 사용자: 정리 알림은 소리·진동 — 최고 우선순위(urgent)
                # 2026-10-19: 15분 전환이 1시간 추세와 같은 방향이면 매수/매도 신호로 (차트 ▲▼ 표시와 같은 규칙)
                # 2026-10-19 v4: 역추세 스윕 1차 뒤 1시간 추세가 같은 방향으로 바뀌면 2차(시장가)·3차(전환 봉 0.236 되돌림) 알림
                if ck == "st_1h":
                    sa = state.get("swp_act")
                    if sa and now - sa["t"] < 12 * 3600 and ((sa["kind"] == "bull" and cur == 1) or (sa["kind"] == "bear" and cur == -1)):
                        state.pop("swp_act", None)
                        k_ = done[-1]; rk = k_["h"] - k_["l"]; bu_ = cur == 1
                        e3_ = k_["h"] - 0.236 * rk if bu_ else k_["l"] + 0.236 * rk
                        if (k_["c"] <= sa["conf"] * 1.03) if bu_ else (k_["c"] >= sa["conf"] * 0.97):
                            send("", "%s 2차 진입 — 1시간 추세 %s 전환 확인 (%s 청산 스윕 %s 이어짐)\n2차 30%% 지금(%.4f 부근)\n3차 30%% %.4f 지정가 (안 오면 생략, 예비로)\n손절 %.4f\n익절 %s" % (
                                 "🟢" if bu_ else "🔴", "상승" if bu_ else "하락", sa["nm"], "쌍바닥" if bu_ else "쌍봉", k_["c"], e3_, sa["sl"],
                                 ("%.4f / %.4f" % (sa["t1"], sa["t2"])) if (k_["c"] < sa["t1"]) == bu_ else "%.4f (1차 익절가는 이미 지남)" % sa["t2"]), "urgent", "dart")
                        else:
                            send("", "1시간 추세 %s 전환 — 1차(%.4f)에서 3%% 넘게 이미 감, 2·3차 추격 금지 · 1차만 유지" % ("상승" if bu_ else "하락", sa["conf"]), "high", "dart")
                if ck == "st_15m":
                    try:
                        _TTL["4H"] = 300
                        t1_ = supertrend([c for c in c1h if c["done"]])[-1][0]
                        t4_ = supertrend([c for c in candles("4H") if c["done"]])[-1][0]
                        ok_, why_ = smc.trend_sig_ok(done, len(done) - 1, cur, t1_, t4_)
                    except Exception as e:
                        ok_, why_ = False, "확인 실패"; log("SIG ERR %s" % e)
                    if ok_:
                        msg = ("🟢 15분 매수 신호 (1시간·4시간 상승 추세 방향) — " if cur == 1 else "🔴 15분 매도 신호 (1시간·4시간 하락 추세 방향) — ") + msg
                        try:   # 2026-10-20 오더블록 함정 필터
                            import ob as _ob
                            on_ = _ob.note(cur == 1, price, candles("4H"))
                            if on_:
                                msg += "\n" + on_
                        except Exception as e:
                            log("OB ERR %s" % e)
                        if cfg.get("rule") == "15in_1hout":   # 2026-10-20: 진입 15분 / 매도 1시간 / 최종 손절 1.5%
                            ec_ = done[-1]["c"]
                            msg += "\n\n%s 진입 %.4f\n최종 손절 %.4f\n매도: 1시간봉이 추세 반대로 바뀌어 마감할 때 (일부 익절·본전 손절 없음)" % (
                                "롱" if cur == 1 else "숏", ec_, ec_ * (0.985 if cur == 1 else 1.015))
                        big = True
                    else:
                        msg += " — 매매 신호 아님 (%s)" % why_
                send("XRP EXIT" if exit_al else "XRP %s trend %s" % (ck[3:], "UP" if cur == 1 else "DOWN"), msg, "urgent" if big else "low", "rotating_light" if exit_al else "warning")

    # 4) 1시간 EMA20/EMA50 교차 (마감 봉 기준)
    done = [c for c in c1h if c["done"]]
    cl = [c["c"] for c in done]
    e20, e50 = ema(cl, 20), ema(cl, 50)
    cross = (e20[-2] - e50[-2]) * (e20[-1] - e50[-1]) < 0
    if cross and state.get("ema_x") != done[-1]["ts"]:
        state["ema_x"] = done[-1]["ts"]
        send("XRP 1h EMA cross", "1시간 EMA20이 EMA50을 %s" % ("위로 돌파(골든크로스)" if e20[-1] > e50[-1] else "아래로 이탈(데드크로스)"), "high", "warning")

    # 5) 급변동·거래량 급증 (마감된 15분 봉)
    d15 = [c for c in c15 if c["done"]]
    lc = d15[-1]
    chg = (lc["c"] - lc["o"]) / lc["o"] * 100
    avgv = sum(c["v"] for c in d15[-21:-1]) / 20
    if state.get("spike") != lc["ts"]:
        msgs = []
        if abs(chg) >= cfg.get("move_pct", 1.2): msgs.append("15분 봉 %+.2f%% 급%s" % (chg, "등" if chg > 0 else "락"))
        if avgv and lc["v"] >= avgv * cfg.get("vol_mult", 3): msgs.append("거래량 평소의 %.1f배" % (lc["v"] / avgv))
        if msgs:
            state["spike"] = lc["ts"]
            send("XRP volatility", " · ".join(msgs) + " — 손절·익절 주문 확인", "urgent", "zap")

    # 6) 하루 한 번 생존 알림 + 오늘의 계획
    today = datetime.date.today().isoformat()
    if state.get("hb") != today and datetime.datetime.now().hour >= cfg.get("heartbeat_hour", 9):
        state["hb"] = today
        send("XRP bot OK", "알림 봇 정상 작동 중", "low", "white_check_mark")

def main():
    once = "--once" in sys.argv
    errs = 0
    while True:
        try:
            cfg = json.load(open(CFG, encoding="utf-8"))
            state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
            if cfg.get("enabled", True):
                run_once(cfg, state)
            json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)
            errs = 0
        except Exception:
            errs += 1
            log("ERR " + traceback.format_exc().splitlines()[-1])
        if once: break
        time.sleep(min(60 * (1 + errs), 600))

if __name__ == "__main__":
    main()
