# 2026-11-23 사용자 "1시간마다 백테스트해서 재진입가/손절가/익절가 제공하도록 설정"
# 1시간봉 2020~현재로 추세 재진입(숏·롱) 진입/손절/익절 비율을 다시 골라 reentry_params.json 에 저장 → plan15.py 가 읽어 화면에 씀.
# 규칙: 체결 전 취소 = 저점(숏)/고점(롱) 깨짐 또는 72시간 (bt_reentry_hold.py 에서 가장 좋았던 방식). 수수료 0.1%.
# 고르는 법: 6년 전체·최근 1년·최근 3년·그 전 3년 모두 기대값 > 0(2026-11-29 뒤의 둘 추가), 체결 6년 30회·1년 10회 이상 중 1년 기대값(R/신호) 최고.
#           매시간 숫자가 출렁이지 않게, 기존 값이 여전히 조건을 만족하고 새 1위보다 기대값이 20% 이상 뒤지지 않으면 유지.
import json, os, sys, time, urllib.request
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")
T0 = time.time()
H1 = json.load(open("hist_1H.json"))
last = H1[-1]["ts"]; add = []; after = None
for _ in range(30):
    url = "https://www.okx.com/api/v5/market/history-candles?instId=XRP-USDT-SWAP&bar=1H&limit=100" + ("&after=%d" % after if after else "")
    try:
        d = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "x"}), timeout=25).read())["data"]
    except Exception as e:
        print("fetch err", e); break
    if not d:
        break
    for x in d:
        if int(x[0]) > last and x[8] == "1":
            add.append(dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4])))
    after = int(d[-1][0])
    if after <= last:
        break
if add:
    seen = set(b["ts"] for b in H1)
    H1 += sorted([b for b in add if b["ts"] not in seen], key=lambda k: k["ts"])
    json.dump(H1, open("hist_1H.json.tmp", "w")); os.replace("hist_1H.json.tmp", "hist_1H.json")
B = H1
C = [b["c"] for b in B]
def ema(a, n):
    k = 2 / (n + 1); o = [a[0]]
    for x in a[1:]:
        o.append(o[-1] + k * (x - o[-1]))
    return o
E20, E50, E200 = ema(C, 20), ema(C, 50), ema(C, 200)
DN = [E20[i] < E50[i] and C[i] < E200[i] for i in range(len(B))]
# 2026-11-29 사용자 "규칙 최적화 되도록 업데이트": 250일(1시간봉 6000개) 최저가를 찍은 뒤 SKIP 일 안의 숏 재진입은 쉼.
#   2020~2023 으로 고른 값(14·30·45·60일 중 45일), 2024~2026 에서도 45일이 가장 좋았고 빠지는 체결은 해마다 손실.
SKIP = 45
from collections import deque
LA = [0.0] * len(B); _dq = deque()
for _k in range(len(B)):
    while _dq and B[_dq[-1]]["l"] >= B[_k]["l"]: _dq.pop()
    _dq.append(_k)
    while _dq[0] < _k - 6000: _dq.popleft()
    LA[_k] = (_k - _dq[0]) / 24
UP = [E20[i] > E50[i] and C[i] > E200[i] for i in range(len(B))]

def events(side):
    ev = []; used = set()
    for t in range(250, len(B) - 1):
        if side < 0:
            if not DN[t] or LA[t] < SKIP: continue
            i = min(range(t - 47, t), key=lambda j: B[j]["l"]); L = B[i]["l"]
            if i in used or B[t]["l"] < L or C[t] < L * 1.01: continue
            H = max(B[j]["h"] for j in range(i - 48, i + 1))
        else:
            if not UP[t]: continue
            i = max(range(t - 47, t), key=lambda j: B[j]["h"]); H = B[i]["h"]
            if i in used or B[t]["h"] > H or C[t] > H * 0.99: continue
            L = min(B[j]["l"] for j in range(i - 48, i + 1))
        if (H - L) / L < 0.04: continue
        used.add(i); ev.append((t, L, H))
    return ev

FEE = 0.001
def run(side, ev, f, b, tpr):
    n = fill = win = 0; R = 0.0
    for t, L, H in ev:
        rng = H - L
        if side < 0: en = L + f * rng; sl = H * (1 + b); r = sl - en; tp = en - tpr * r
        else: en = H - f * rng; sl = L * (1 - b); r = en - sl; tp = en + tpr * r
        if r <= 0: continue
        n += 1; ft = None; k = t + 1
        while k < len(B) and k <= t + 72:
            if (B[k]["l"] < L) if side < 0 else (B[k]["h"] > H): break
            if (B[k]["h"] >= en) if side < 0 else (B[k]["l"] <= en): ft = k; break
            k += 1
        if ft is None: continue
        fill += 1; res = None
        for k in range(ft, min(len(B), ft + 168)):
            hi, lo = B[k]["h"], B[k]["l"]
            if (hi >= sl) if side < 0 else (lo <= sl): res = -1.0; break
            if k > ft and ((lo <= tp) if side < 0 else (hi >= tp)): res = tpr; break
        if res is None:
            k = min(len(B) - 1, ft + 167); res = ((en - B[k]["c"]) if side < 0 else (B[k]["c"] - en)) / r
        res -= FEE * en / r
        R += res; win += res > 0
    return dict(n=n, fill=fill, win=win, R=round(R, 2))

try:
    prev = json.load(open("reentry_params.json", encoding="utf-8"))
except Exception:
    prev = {}
cut = B[-1]["ts"] - 365 * 86400000
out = dict(ts=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), last_bar=time.strftime("%Y-%m-%d %H:%M", time.gmtime(B[-1]["ts"] / 1000)))
for side, key in ((-1, "short"), (1, "long")):
    ev = events(side); ev1 = [e for e in ev if B[e[0]]["ts"] >= cut]
    # 2026-11-29 "규칙 최적화": 최근 1년에만 맞춘 조합(예: 0.5·1% — 1년 +51R 이지만 2020~23 -45R)을 고르지 않게, 최근 3년과 그 전 모두 이익이어야 함
    cut3 = B[-1]["ts"] - 3 * 365 * 86400000
    evO = [e for e in ev if B[e[0]]["ts"] < cut3]; evN = [e for e in ev if B[e[0]]["ts"] >= cut3]
    res = []
    for f in (0.5, 0.618, 0.705, 0.786):
        for b in (0.01, 0.02, 0.03):
            for tpr in (1.5, 2.0, 3.0):
                a = run(side, ev, f, b, tpr); y = run(side, ev1, f, b, tpr)
                ok = a["n"] and y["n"] and a["R"] > 0 and y["R"] > 0 and a["fill"] >= 30 and y["fill"] >= 10
                ok = ok and run(side, evO, f, b, tpr)["R"] > 0 and run(side, evN, f, b, tpr)["R"] > 0
                res.append(dict(f=f, b=b, tp=tpr, all=a, y1=y, ok=bool(ok), ey=(y["R"] / y["n"]) if y["n"] else -9))
    good = sorted([r for r in res if r["ok"]], key=lambda r: -r["ey"])
    pick = good[0] if good else None
    pp = prev.get(key) or {}
    if pick and pp.get("enabled"):
        same = [r for r in good if (r["f"], r["b"], r["tp"]) == (pp.get("f"), pp.get("b"), pp.get("tp"))]
        if same and same[0]["ey"] >= pick["ey"] * 0.8:
            pick = same[0]
    if pick:
        a, y = pick["all"], pick["y1"]
        out[key] = dict(enabled=True, f=pick["f"], b=pick["b"], tp=pick["tp"],
                        fill_all=round(a["fill"] / a["n"] * 100), win_all=round(a["win"] / a["fill"] * 100), R_all=a["R"],
                        fill_1y=round(y["fill"] / y["n"] * 100), win_1y=round(y["win"] / y["fill"] * 100), R_1y=y["R"],
                        exp_1y=round(pick["ey"], 3), n_1y=y["n"])
    else:
        best = max(res, key=lambda r: r["ey"])
        out[key] = dict(enabled=False, why="6년·1년 모두 이익인 조합 없음 (1년 최고 %.3fR/신호)" % best["ey"])
    print(key, out[key])
# 2026-11-29 "규칙 최적화": 손절가 S(=숏 재진입 손절) 쪽 두 숏의 확률도 매시간 다시 셈 (숏 재진입 비율은 위에서 고른 것).
#   급반등 숏: 저점 뒤 12봉 안 체결이면 원래 진입 대신 S 에서 숏, 손절 S*1.04, 익절 절반 1.5R(S*0.94)·절반 3R(S*0.88). 저점 뒤 SKIP 일 안은 쉼.
#   손절가 숏: S 에 닿은 뒤 168시간 안, S*0.88 로 떨어지기 전에 S*1.04 에 닿으면 숏, 손절 +6%, 익절 절반 1.5R(-9%)·절반 3R(-18%). 저점 뒤 일수와 무관.
#   고른 법: 2020~2023 기대값 1위(급반등: 손절 3~8% × 익절 4종, 손절가 숏: 자리 S*1.03~1.06 × 손절 4~8% × 익절 5종 중 자리 S*1.04 고정),
#   2024~2026 확인 — 급반등 숏 23건 승률 43% -0.01R, 손절가 숏 47건 승률 70% +0.47R.
def _side_trades(ev_all, cut_ts):
    P = out.get("short") or {}
    f = P.get("f", 0.705); bb = P.get("b", 0.02)
    def sim(en, sl, tps, k0):
        r = sl - en; fee = FEE * en / r; acc = []
        for tp in tps:
            res = None
            for k in range(k0, min(len(B), k0 + 168)):
                if B[k]["h"] >= sl: res = -1.0; break
                if k > k0 and B[k]["l"] <= tp: res = (en - tp) / r; break
            if res is None: k = min(len(B) - 1, k0 + 167); res = (en - B[k]["c"]) / r
            acc.append(res - fee)
        return sum(acc) / len(acc)
    fa = {}; ss = {}; nS = 0; nS4 = 0
    for t, L, H in ev_all:
        i = min(range(t - 47, t), key=lambda j: B[j]["l"])
        en = L + f * (H - L); S = H * (1 + bb); ft = None
        for k in range(t + 1, min(len(B), t + 73)):
            if B[k]["l"] < L: break
            if B[k]["h"] >= en: ft = k; break
        if ft is None: continue
        fast = ft - i <= 12; k1 = None
        if fast:
            k1 = next((k for k in range(ft, min(len(B), ft + 72)) if B[k]["h"] >= S), None)
            if k1 is not None and LA[t] >= SKIP: fa[(k1, round(S, 8))] = sim(S, S * 1.04, [S * 0.94, S * 0.88], k1)
        else:
            tp0 = en - 3 * (S - en)
            for k in range(ft, min(len(B), ft + 168)):
                if B[k]["h"] >= S: k1 = k; break
                if k > ft and B[k]["l"] <= tp0: break
        if k1 is None: continue
        for k in range(k1, min(len(B), k1 + 168)):
            if B[k]["h"] >= S * 1.04:
                e = S * 1.04; ss[(k, round(S, 8))] = sim(e, e * 1.06, [e * 0.91, e * 0.82], k); break
            if k > k1 and B[k]["l"] <= S * 0.88: break
    def pack(d):
        v = list(d.values()); y = [r for (k, _), r in d.items() if B[k]["ts"] >= cut_ts]
        return dict(n=len(v), win=round(100 * sum(x > 0 for x in v) / len(v)) if v else 0, R=round(sum(v) / len(v), 2) if v else 0,
                    n_1y=len(y), win_1y=round(100 * sum(x > 0 for x in y) / len(y)) if y else 0)
    return pack(fa), pack(ss)
try:
    _ev = []; _used = set()                     # 저점 뒤 일수와 상관없이 모든 숏 신호 (손절가 숏은 쉼 구간에도 냄)
    for t in range(250, len(B) - 1):
        if not DN[t]: continue
        i = min(range(t - 47, t), key=lambda j: B[j]["l"]); L = B[i]["l"]
        if i in _used or B[t]["l"] < L or C[t] < L * 1.01: continue
        H = max(B[j]["h"] for j in range(i - 48, i + 1))
        if (H - L) / L < 0.04: continue
        _used.add(i); _ev.append((t, L, H))
    out["fast_alt"], out["stop_short"] = _side_trades(_ev, cut)
    out["skip_days"] = SKIP
    P0 = out.get("short") or {}; _f = P0.get("f", 0.705); _b = P0.get("b", 0.02); _now = B[-1]["ts"]
    out["sigs"] = []                             # 최근 12일 숏 신호 — plan15.py 의 손절가 숏이 씀 (화면은 1시간봉 300개뿐이라 옛 신호를 못 찾음)
    for t, L, H in _ev:
        if B[t]["ts"] < _now - 12 * 86400000: continue
        i = min(range(t - 47, t), key=lambda j: B[j]["l"])
        out["sigs"].append(dict(t=B[t]["ts"], i=B[i]["ts"], L=L, H=H, en=round(L + _f * (H - L), 6), S=round(H * (1 + _b), 6)))
    _jl = len(B) - 1 - int(round(LA[-1] * 24))
    out["low_age"] = round(LA[-1], 1); out["low_ts"] = B[_jl]["ts"]; out["low_px"] = B[_jl]["l"]
    print("fast_alt", out["fast_alt"], "stop_short", out["stop_short"], "low_age", out["low_age"])
except Exception as e:
    print("side err", e)
out["sec"] = round(time.time() - T0, 1)
json.dump(out, open("reentry_params.json.tmp", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
os.replace("reentry_params.json.tmp", "reentry_params.json")
print("saved", out["sec"], "s")

# 2026-11-29 사용자 "차트 매 시간마다 바로 업데이트 되도록 설정": 전체 차트(/full)의 표·통계도 이어서 다시 만듦 (약 1~3초).
#   실패해도 위에서 저장한 백테스트 결과에는 영향이 없고, 전체 차트는 이전 화면이 그대로 남음.
try:
    import subprocess
    r = subprocess.run([sys.executable, "-X", "utf8", os.path.join("fullchart", "build.py")], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=200)
    print(((r.stdout or "").strip() or (r.stderr or "").strip())[-300:])
except Exception as e:
    print("fullchart err", e)
