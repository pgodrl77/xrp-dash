# -*- coding: utf-8 -*-
"""2026-12-20 하선: 선박 PC dash.py(localhost:8765) 대신 GitHub Actions 에서 5분마다 같은 계산을 돌려 정적 파일로 냄.
data/d_<봉>.json = 예전 /data?tf=<봉> 응답 그대로, data/hl.json = 예전 /hl. hist_1H.json 은 OKX 최근 1시간봉으로 이어 붙임.
공개 저장소라 config.json 의 알림 주소·잔고·거래 기록, mypos.json(내 포지션)은 넣지 않음."""
import json, os, sys, time, urllib.request
BASE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "..", "site"))
sys.path.insert(0, BASE); os.chdir(BASE)
os.makedirs(os.path.join(OUT, "data"), exist_ok=True)
H1 = 3600000
log = []

def get(u):
    err = None
    for i in range(3):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "xrp-dash"}), timeout=20))
        except Exception as e:
            err = e; time.sleep(2)
    raise err

try:
    P = os.path.join(BASE, "hist_1H.json")
    d = {int(x["ts"]): x for x in json.load(open(P, encoding="utf-8-sig"))}
    r = get("https://www.okx.com/api/v5/market/candles?instId=XRP-USDT-SWAP&bar=1H&limit=300")["data"]
    first = min(int(x[0]) for x in r); last = max(d); n = 0
    while first - last > H1 and n < 40:
        h = get("https://www.okx.com/api/v5/market/history-candles?instId=XRP-USDT-SWAP&bar=1H&after=%d&limit=100" % first)["data"]; n += 1
        if not h: break
        for x in h: d[int(x[0])] = dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]))
        first = min(int(x[0]) for x in h)
    for x in r:
        if x[8] == "1": d[int(x[0])] = dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]))
    D = [d[k] for k in sorted(d)][-9000:]
    json.dump(D, open(P, "w", encoding="utf-8"), separators=(",", ":"))
    log.append("hist %d ~ %s" % (len(D), time.strftime("%m-%d %H:%M", time.gmtime(D[-1]["ts"] / 1000))))
except Exception as e:
    log.append("hist 실패 %s" % e)

import dash
for tf in ("1H", "15m", "4H", "5m", "1D", "1W", "1M"):
    try:
        try: dash._prefetch(tf)
        except Exception: pass
        o = dash.data(tf); o["age"] = 0; o["built"] = int(time.time())
        json.dump(o, open(os.path.join(OUT, "data", "d_%s.json" % tf), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"), default=str)
        pe = (o.get("plan") or {})
        log.append("%s ok %s" % (tf, " ".join("%s=%s" % (k, pe.get(k)) for k in ("eng_err", "pos_err") if pe.get(k))))
    except Exception:
        import traceback; log.append("%s 실패 %s" % (tf, traceback.format_exc()[-500:]))

try:
    import hl_whale
    class _Stop(Exception): pass
    def _s(*a): raise _Stop()
    hl_whale.time.sleep = _s
    hl_whale._c["ft"] = 0
    try: hl_whale._loop()
    except _Stop: pass
    hl_whale._started = True
    json.dump(hl_whale.get(), open(os.path.join(OUT, "data", "hl.json"), "w", encoding="utf-8"), ensure_ascii=False, default=str)
    log.append("hl ok")
except Exception as e:
    log.append("hl 실패 %s" % e)
json.dump(dict(t=int(time.time()), log=log), open(os.path.join(OUT, "data", "build.json"), "w", encoding="utf-8"), ensure_ascii=False)
print("\n".join(log))
