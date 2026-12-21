import xrp_alert as x
p = float(x.get("https://www.okx.com/api/v5/market/ticker?instId=" + x.INST)["data"][0]["last"])
print("price", p)
for bar in ("1H", "15m", "4H"):
    d = [c for c in x.candles(bar) if c["done"]]
    cl = [c["c"] for c in d]
    n = 14
    g = l = 0.0
    for i in range(1, n + 1):
        ch = cl[i] - cl[i - 1]; g += max(ch, 0); l += max(-ch, 0)
    g /= n; l /= n
    for i in range(n + 1, len(cl)):
        ch = cl[i] - cl[i - 1]
        g = (g * 13 + max(ch, 0)) / 14; l = (l * 13 + max(-ch, 0)) / 14
    rsi = 100 - 100 / (1 + g / l) if l else 100
    out = []
    for R in (70, 80, 85):
        rs = R / (100 - R)
        dlt = rs * l * 13 - g * 13
        out.append("RSI%d=%.4f" % (R, cl[-1] + dlt))
    print(bar, "last close %.4f rsi %.1f" % (cl[-1], rsi), " ".join(out))
