import xrp_alert as x, rsi, liq, json
p = float(x.get("https://www.okx.com/api/v5/market/ticker?instId=" + x.INST)["data"][0]["last"])
print("price", p)
for b in ("15m", "1H", "4H", "1Dutc"):
    cs = x.candles(b); d = [c for c in cs if c["done"]]
    st = x.supertrend(d)[-1]
    r = rsi.rsi([c["c"] for c in cs])[-1]
    cl = [c["c"] for c in cs]
    e20, e50 = x.ema(cl, 20)[-1], x.ema(cl, 50)[-1]
    print(b, "trend", st[0], "line %.4f" % st[1], "rsi(live) %.1f" % r, "ema20 %.4f ema50 %.4f" % (e20, e50),
          "cur o%.4f h%.4f l%.4f" % (cs[-1]["o"], cs[-1]["h"], cs[-1]["l"]))
d1 = [c for c in x.candles("1H") if c["done"]][-24:]
print("24h hi %.4f lo %.4f" % (max(c["h"] for c in d1), min(c["l"] for c in d1)))
up, dn = liq.clusters(p)
print("liq up", up[:4]); print("liq dn", dn[:4])
print("recent liq", liq.recent_liq(60))
print(json.load(open("config.json", encoding="utf-8")).get("hold"))
