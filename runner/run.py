# -*- coding: utf-8 -*-
"""XRP 대시보드 클라우드 실행기 (GitHub Actions, 15분마다).
선박 PC dash.py 대신: 1시간봉 자료(data/hist_1H.json)를 OKX 에서 이어 붙이고, 같은 엔진(engine.py · engine.json)으로
매매 계획 줄을 계산해 data/plan.json 에 씀. 화면(index.html)은 이 파일 + OKX 실시간 봉을 휴대폰 브라우저에서 직접 읽음."""
import json, os, sys, time, urllib.request
BASE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)
import engine, oneplan
H1 = 3600000
HIST = os.path.join(ROOT, "data", "hist_1H.json"); OUT = os.path.join(ROOT, "data", "plan.json")
UA = {"User-Agent": "Mozilla/5.0 xrp-dash"}

def get(url):
    last = None
    for _ in range(3):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20))
        except Exception as e:
            last = e; time.sleep(3)
    raise last

def okx(bar, limit=300):
    r = get("https://www.okx.com/api/v5/market/candles?instId=XRP-USDT-SWAP&bar=%s&limit=%d" % (bar, limit))
    if r.get("code") not in ("0", 0):
        raise RuntimeError("okx %s" % r.get("msg"))
    return [dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4]), done=x[8] == "1") for x in reversed(r["data"])]

def okx_hist(after, n=100):
    r = get("https://www.okx.com/api/v5/market/history-candles?instId=XRP-USDT-SWAP&bar=1H&after=%d&limit=%d" % (after, n))
    return [dict(ts=int(x[0]), o=float(x[1]), h=float(x[2]), l=float(x[3]), c=float(x[4])) for x in r.get("data", [])]

def main():
    out = dict(t=int(time.time() * 1000), src="okx")
    hist = json.load(open(HIST))
    d = {x["ts"]: x for x in hist}
    try:
        b = okx("1H", 300)
    except Exception as e:
        out.update(err="OKX 1시간봉 실패: %s" % str(e)[:150]); json.dump(out, open(OUT, "w"), ensure_ascii=False); return
    # 빈 구간 메우기(Actions 가 몇 시간 못 돌았을 때)
    first = min(x["ts"] for x in b); last = max(d)
    tries = 0
    while first - last > H1 and tries < 30:
        h = okx_hist(first); tries += 1
        if not h: break
        for x in h: d[x["ts"]] = x
        first = min(x["ts"] for x in h)
    for x in b:
        if x["done"]:
            d[x["ts"]] = dict(ts=x["ts"], o=x["o"], h=x["h"], l=x["l"], c=x["c"])
    D = [d[k] for k in sorted(d)][-8000:]
    json.dump(D, open(HIST, "w"), separators=(",", ":"))
    live = ([x for x in b if not x["done"]] or [None])[-1]
    price = live["c"] if live else D[-1]["c"]
    engine._bars = lambda X: (D, live)
    gaps = [i for i in range(len(D) - 3500, len(D)) if D[i]["ts"] - D[i - 1]["ts"] != H1]
    try:
        out["items"] = engine.items(None, price)
    except Exception as e:
        out["err"] = "엔진 오류: %s" % str(e)[:150]
    out.update(price=price, last_bar=D[-1]["ts"], bars=len(D), gaps=len(gaps))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print(json.dumps(out, ensure_ascii=False)[:600])

if __name__ == "__main__":
    main()
