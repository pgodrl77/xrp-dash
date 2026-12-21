# -*- coding: utf-8 -*-
# 2026-12-07 사용자 "가독성 있게, 한곳으로 몰아서 다시 만들어줘"
#   매매 계획 칸 = 표 한 장: 자리 | 진입 | 손절 | 익절 | 승률 (보유 / 롱 / 숏) + BTC 하락 시 XRP.
#   숫자가 있는 줄은 바로 아래에 상태 한 줄(주문 가능 / 조건 전 / 진행 중 + 시한), 숫자가 없는 줄은 가운데에 조건 한 줄.
#   근거·백테스트 설명은 줄에 마우스를 올리면(title) 나온다 — 화면에는 숫자만.
#   값은 각 모듈이 item() 으로 넘긴다: bounce15.parts(반등 롱·보유·BTC) · trendsig.item(15분·1시간 숏) · htflong.items(4시간 롱·숏).
#   plan15 의 숏 재진입·손절가 숏·급반등 숏, dash.py 의 1시간 스윕 예고처럼 html 로만 나오는 칸은 from_html() 로 읽어 같은 표에 넣는다.
#   글자 모양(CSS)도 여기에만 있다 — dash.html 은 고치지 않는다(오른쪽 칸 너비 260→300px 도 여기 CSS 로).
import re
from html import escape
from html.parser import HTMLParser

MARK = "<!--PT:%s-->"

CSS = ("<style>"
       ".pt{width:100%;border-collapse:collapse;table-layout:fixed;font-variant-numeric:tabular-nums;font-size:12.5px;line-height:1.3}"
       ".pt th{font-weight:500;color:var(--mut);font-size:11px;text-align:right;padding:0 0 3px}"
       ".pt th:first-child{text-align:left}"
       ".pt th.c{width:52px}.pt th.w{width:34px}"
       ".pt td{padding:3px 0;text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;vertical-align:top}"
       ".pt td.nm{text-align:left}"
       ".pt tr.sec td{text-align:left;font-weight:700;font-size:11.5px;padding:7px 0 2px;border-top:1px solid var(--line)}"
       ".pt tr.sec.L td{color:var(--up)}.pt tr.sec.S td{color:var(--dn)}.pt tr.sec.H td{color:#d29922}.pt tr.sec.B td{color:var(--fg)}"
       ".pt tr.hd2 th{padding:0 0 2px}"
       ".pt td.en{font-weight:700}"
       ".pt tr.L td.en{color:var(--up)}.pt tr.S td.en{color:var(--dn)}"
       ".pt td.sl{color:var(--sl)}.pt td.tp{color:var(--tp)}"
       ".pt td.w{color:var(--mut);font-size:11px}"
       ".pt td.cd{text-align:center;color:#c9d1d9;white-space:normal}"
       ".pt tr.off td.nm,.pt tr.off td.cd{color:var(--mut)}"
       ".pt tr.hot td.cd{color:#d29922;font-weight:700}"
       ".pt tr.dim td.en,.pt tr.dim td.sl,.pt tr.dim td.tp{opacity:.55}"
       ".pt tr.on td.nm{font-weight:700}"
       ".pt i.dot{display:inline-block;width:6px;height:6px;border-radius:50%;margin-left:4px;vertical-align:1px}"
       ".pt tr.L i.dot{background:var(--up)}.pt tr.S i.dot{background:var(--dn)}.pt tr.H i.dot{background:#d29922}"
       ".pt tr.sub td{padding:0 0 4px 8px;color:var(--mut);font-size:11px;white-space:normal;text-align:left}"
       ".pt tr.sub.warn td{color:#d29922}"
       ".pt tr.sub b.o{color:var(--fg)}"
       ".pt tr.L.sub b.p{color:var(--up)}.pt tr.S.sub b.p{color:var(--dn)}.pt tr.H.sub b.p{color:#d29922}"
       ".pt .m{color:var(--mut);font-weight:400;font-size:11px}"
       ".pf{color:var(--mut);font-size:10.5px;margin-top:6px;text-align:right}"
       "@media(min-width:761px) and (min-height:601px){.main{grid-template-columns:minmax(0,1fr) 300px}}"
       "@media(orientation:landscape) and (max-height:600px){.pt{font-size:10.5px}.pt th.c{width:38px}.pt th.w{width:0}"   # 승률 칸은 폭 0(숨기면 빈 칸이 자리 칸 폭을 나눠 가짐)
       ".pt th.w,.pt td.w{font-size:0;padding:0;overflow:hidden}.pt th,.pt tr.sub td,.pt .m,.pt td.cd{font-size:10px}.pt .pc,.pf{display:none}}"
       "</style>")

_TAG = {"order": "주문 가능", "cond": "조건 전", "open": "진행 중"}     # 숫자가 있는 줄 아래에 붙는 상태 말(tag 를 따로 주면 그 말)
_TC = {"order": "o", "open": "p", "cond": "c"}


def item(side, name, st="none", en=None, sl=None, tp=None, tp2=None, cond="", win=None, sub="", tip="", hot=False, warn=False, tag=None):
    """표 한 줄. side: long/short/hold.
    st: order(지금 걸 수 있음) · open(진입됨) · cond(숫자는 있으나 조건 전) · wait(신호 대기) · none(자리 없음) · rest(쉼) · done(끝남)
    en/sl/tp 는 숫자(없으면 None), tp2 는 둘째 익절. cond 는 숫자가 없을 때 가운데 적는 짧은 말, sub 는 줄 아래 작은 글씨,
    tag 는 sub 앞에 굵게 붙는 상태 말(None 이면 st 에 따라, "" 이면 없음), tip 은 마우스를 올리면 나오는 근거, hot 은 '지금 마감하면 신호'"""
    return dict(side=side, name=name, st=st, en=en, sl=sl, tp=tp, tp2=tp2, cond=cond, win=win, sub=sub, tip=tip, hot=hot, warn=warn, tag=tag)


def _num(x):
    if x is None or x == "":
        return "—"
    if isinstance(x, (int, float)):
        return "%.4f" % x
    return escape(str(x))


def _row(it):
    cls = {"long": "L", "short": "S", "hold": "H"}.get(it.get("side"), "S")
    st = it.get("st") or "none"
    win = it.get("win")
    w = ("%d%%" % round(win)) if isinstance(win, (int, float)) else ""
    tip = (' title="%s"' % escape(str(it["tip"]), quote=True)) if it.get("tip") else ""
    nm = escape(str(it.get("name") or ""))
    sub = escape(str(it.get("sub") or ""))
    if it.get("en") is not None:
        extra = {"cond": " dim", "open": " on"}.get(st, "")
        if st == "open":
            nm += '<i class="dot"></i>'
        tp = _num(it.get("tp"))
        if it.get("tp2") is not None:
            tp += "<br>" + _num(it["tp2"])
        h = ('<tr class="%s%s"%s><td class="nm">%s</td><td class="en">%s</td><td class="sl">%s</td><td class="tp">%s</td><td class="w">%s</td></tr>'
             % (cls, extra, tip, nm, _num(it["en"]), _num(it.get("sl")), tp, w))
        tag = it.get("tag") if it.get("tag") is not None else _TAG.get(st, "")
        if tag:
            sub = '<b class="%s">%s</b>%s' % (_TC.get(st, "c"), escape(str(tag)), (" · " + sub) if sub else "")
    else:
        extra = " hot" if it.get("hot") else (" off" if st in ("none", "rest", "done") else "")
        h = ('<tr class="%s%s"%s><td class="nm">%s</td><td class="cd" colspan="3">%s</td><td class="w">%s</td></tr>'
             % (cls, extra, tip, nm, escape(str(it.get("cond") or "—")), w))
    if sub:
        h += '<tr class="%s sub%s"%s><td colspan="5">%s</td></tr>' % (cls, " warn" if it.get("warn") else "", tip, sub)
    return h


def render(items, btc=None, foot="시각 UTC · 줄에 마우스를 올리면 근거"):
    """items: item() 목록(넣은 순서대로, 방향별로 묶음).
    btc: dict(px=BTC 현재가, tip=설명, cols=[열 이름], rows=[dict(name, target, cells=[(값, 색, 설명) 또는 None])])"""
    out = [CSS, '<table class="pt"><tr class="hd"><th>자리</th><th class="c">진입</th><th class="c">손절</th><th class="c">익절</th><th class="w">승률</th></tr>']
    for side, cls, label in (("hold", "H", "● 보유"), ("long", "L", "▲ 롱"), ("short", "S", "▼ 숏")):
        g = [i for i in items if i.get("side") == side]
        if not g and side == "hold":
            continue
        out.append('<tr class="sec %s"><td colspan="5">%s</td></tr>' % (cls, label))
        out += [_row(i) for i in g]
        out.append(MARK % side)
    if btc and btc.get("rows"):
        px = btc.get("px")
        out.append('<tr class="sec B"%s><td colspan="5">BTC 하락 시 XRP%s</td></tr>'
                   % ((' title="%s"' % escape(str(btc["tip"]), quote=True)) if btc.get("tip") else "",
                      (' <span class="m">지금 %s</span>' % format(int(round(px)), ",")) if px else ""))
        out.append('<tr class="hd2"><th></th>%s<th class="w"></th></tr>' % "".join('<th class="c">%s</th>' % escape(str(c)) for c in btc["cols"]))
        for r in btc["rows"]:
            pct = (' <span class="m pc">%+.0f%%</span>' % ((r["target"] / px - 1) * 100)) if (px and r.get("target")) else ""
            tds = ""
            for c in r["cells"]:
                if c is None:
                    tds += '<td class="m">—</td>'
                else:
                    tds += '<td style="color:%s"%s>%s</td>' % (c[1], (' title="%s"' % escape(str(c[2]), quote=True)) if c[2] else "", _num(c[0]))
            out.append('<tr class="B"><td class="nm">%s%s</td>%s<td class="w"></td></tr>' % (escape(str(r["name"])), pct, tds))
    out.append("</table>")
    if foot:
        out.append('<div class="pf">%s</div>' % escape(foot))
    return "".join(out)


# ---------- html 로만 나오는 칸 읽기 ----------
class _Tree(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.root = dict(tag="root", a={}, k=[])
        self.st = [self.root]

    def handle_starttag(self, tag, attrs):
        n = dict(tag=tag, a=dict(attrs), k=[])
        self.st[-1]["k"].append(n)
        if tag not in ("br", "img", "hr", "input", "meta", "link"):
            self.st.append(n)

    def handle_endtag(self, tag):
        for i in range(len(self.st) - 1, 0, -1):
            if self.st[i]["tag"] == tag:
                del self.st[i:]
                break

    def handle_data(self, data):
        self.st[-1]["k"].append(data)


def _text(n):
    if isinstance(n, str):
        return n
    return "".join(_text(k) for k in n["k"])


def blocks(h):
    """칸 목록 [dict(name, badge, rows=[(이름, 값)])] — 제목 줄(<b>이름</b> + 배지)과 그 아래 .row 줄들"""
    t = _Tree(); t.feed(h or ""); t.close()
    out = []; cur = [None]

    def kids(n, tag):
        return [c for c in n["k"] if not isinstance(c, str) and c["tag"] == tag]

    def walk(n):
        for k in n["k"]:
            if isinstance(k, str):
                continue
            cls = (k["a"].get("class") or "").split(); sty = (k["a"].get("style") or "").replace(" ", "")
            if k["tag"] == "div" and "row" in cls:
                sp = kids(k, "span")
                if len(sp) >= 2:
                    if cur[0] is None:
                        cur[0] = dict(name="", badge="", rows=[]); out.append(cur[0])
                    cur[0]["rows"].append((_text(sp[0]).strip(), _text(sp[1]).strip()))
                continue
            if k["tag"] == "div" and "display:flex" in sty and kids(k, "b"):
                bd = kids(k, "span")
                cur[0] = dict(name=_text(kids(k, "b")[0]).strip(), badge=_text(bd[0]).strip() if bd else "", rows=[]); out.append(cur[0])
                continue
            if k["tag"] == "div" and "mut" in cls and not [c for c in k["k"] if not isinstance(c, str)]:
                cur[0] = dict(name=_text(k).strip(), badge="", rows=[]); out.append(cur[0])   # '추세 재진입 (반등·눌림)' 같은 제목 줄, 오류 줄
                continue
            walk(k)

    walk(t.root)
    return [b for b in out if b["name"] or b["rows"]]


_F = re.compile(r"\d+\.\d+")
_NM = (("숏 재진입", "재진입"), ("롱 재진입", "재진입"), ("추세 재진입", "재진입"), ("손절가 숏", "손절가"), ("급반등 숏", "급반등"), ("1시간 스윕", "1H 스윕"))
_UD = {"↑": "위", "↓": "아래"}
_T = lambda s: re.sub(r"\s*UTC", "", s or "").strip()


def _blk_item(b):
    name = b["name"] or "기타"; rows = {}
    for a, v in b["rows"]:
        rows.setdefault(a, v)
    num = lambda k: [float(x) for x in _F.findall(rows.get(k, ""))]
    side = "long" if ("롱" in name and "숏" not in name) else "short"
    nm = next((s for k, s in _NM if name.startswith(k)), name[:7])
    badge = b["badge"]
    tip = " · ".join([name + ((" [%s]" % badge) if badge else "")] + [("%s %s" % (a, v)).strip() for a, v in b["rows"]])
    m = re.search(r"승률\s*(\d+)\s*%", rows.get("확률", "")); win = int(m.group(1)) if m else None
    if "오류" in name:
        return item(side, nm, "none", cond="오류", tip=name)
    if badge == "쉼":
        return item(side, nm, "rest", cond=("쉼 · " + _T(rows.get("재개", ""))).rstrip(" ·"), win=win, tip=tip)
    en = (num("진입") or [None])[0]
    cf = re.search(r"(\d+\.\d+)\s*(위|아래|↑|↓)", rows.get("확정", ""))
    if en is None:
        if cf:                                       # 1시간 스윕 예고: 확정 전에는 진입가가 없음
            sub = []
            ms = re.search(r"손절\s*(\d+\.\d+)", rows.get("예상", ""))
            if ms:
                sub.append("손절 " + ms.group(1))
            md = re.search(r"다음 마감\s*([\d:]+)", rows.get("확정", ""))
            if md:
                sub.append("다음 마감 " + md.group(1))
            return item(side, nm, "wait", cond="%s %s 마감 시" % (cf.group(1), _UD.get(cf.group(2), cf.group(2))), win=win,
                        sub=" · ".join(sub), tip=tip, hot=badge == "이번 봉 확정 예상")
        txt = rows.get("추세") or rows.get("상태") or (b["rows"][0][1] if b["rows"] else "")
        head = txt.split(" · ")[0].strip()
        return item(side, nm, "none", cond=(head + " · 자리 없음") if head in ("상승", "하락", "엇갈림") else (txt or "자리 없음"), win=win, tip=tip)
    sl = (num("손절") or [None])[0]; tps = num("익절"); sub = []
    if badge in ("진입가 도달", "1차 익절"):
        st = "open"
        if rows.get("유효"):
            sub.append("시한 " + _T(rows["유효"].split(" · ")[0]).replace("진입 뒤 ", ""))
    elif badge in ("주문 가능", "주문 유지"):
        st = "order"
        if "OKX" in rows.get("주문", ""):
            sub.append("OKX 주문 대기 중")
        if rows.get("유효"):
            sub.append("유효 " + _T(rows["유효"].split(" · ")[0]))
    else:                                            # 조건 대기 · 확인 대기 · 급반등 보류 — 아직 주문을 걸 단계가 아님
        st = "cond"
        if rows.get("주문"):
            sub.append(rows["주문"].split(" · ")[-1].strip())
        if cf:
            sub.append("1H 종가 %s %s 마감 뒤 주문" % (cf.group(1), _UD.get(cf.group(2), cf.group(2))))
        mw = re.search(r"~\s*[\d/]+ [\d:]+", rows.get("경고", ""))
        if mw:
            sub.append(mw.group(0))
        if rows.get("시한"):
            sub.append(_T(rows["시한"]))
    return item(side, nm, st, en, sl, tps[0] if tps else None, tps[1] if len(tps) > 1 else None, win=win,
                sub=" · ".join(x for x in sub if x), tip=tip, tag=badge or None)


def from_html(h):
    """예전 방식 칸(html)을 표 줄 목록으로"""
    bs = blocks(h)
    for i in range(1, len(bs)):                      # '주문 OKX … 대기 중' 줄은 급반등 숏 칸 뒤에 붙어 나오지만 그 앞 재진입 칸의 것
        if bs[i]["name"].startswith("급반등"):
            mv = [r for r in bs[i]["rows"] if r[0] == "주문" and "OKX" in r[1]]
            if mv:
                bs[i]["rows"] = [r for r in bs[i]["rows"] if r not in mv]
                bs[i - 1]["rows"] += mv
    return [_blk_item(b) for b in bs]


def inject(html2, block_html):
    """html 로만 나오는 칸(예: dash.py 의 1시간 스윕 예고)을 표 안 같은 방향 묶음 끝에 한 줄로 넣는다. 표가 아니면 예전처럼 뒤에 붙임"""
    if SIMPLE in html2:                              # 롱·숏 한 줄씩 보기에서는 예고 줄을 넣지 않음
        return html2
    try:
        its = from_html(block_html)
        if not its or any((MARK % i["side"]) not in html2 for i in its):
            return html2 + block_html
        for it in its:
            m = MARK % it["side"]
            html2 = html2.replace(m, _row(it) + m, 1)
        return html2
    except Exception:
        return html2 + block_html


# ---------- 2026-12-09 사용자 "너무 복잡해 롱/숏 하나로만 제공해줘" ----------
SIMPLE = "<!--PT:simple-->"
_PREF = {"long": ["48H 돌파", "1H 전환", "4H 돌파", "4H 과매도", "1H 스윕", "반등"],
         "short": ["4H 교차", "1시간", "15분", "손절가", "재진입", "급반등", "1H 스윕"]}
_RANK = {"open": 0, "order": 1}


def pick(items, price):
    """방향마다 한 줄만: 진행 중 > 지금 주문 가능 > 신호 조건이 현재가에 가장 가까운 대기. 보유 줄은 그대로"""
    out = [i for i in items if i.get("side") == "hold"]
    for side in ("long", "short"):
        g = [i for i in items if i.get("side") == side]
        pref = lambda i: _PREF[side].index(i["name"]) if i["name"] in _PREF[side] else 99
        act = sorted([i for i in g if i.get("st") in _RANK], key=lambda i: (_RANK[i["st"]], pref(i)))
        if act:
            out.append(act[0]); continue
        wait = []
        for i in g:
            if i.get("st") != "wait":
                continue
            m = _F.search(i.get("cond") or "")
            d = abs(float(m.group(0)) / price - 1) if (m and price) else 9.0
            wait.append((d, pref(i), i))
        if wait:
            out.append(sorted(wait, key=lambda x: (x[0], x[1]))[0][2])
        else:   # 2026-12-14: 추세 반대쪽은 bounce15 가 넣은 rest 줄("하락 추세 · 롱 안 함" 등)을 그대로 보여 줌
            rs = [i for i in g if i.get("st") == "rest"]
            out.append(rs[0] if rs else item(side, "—", "none", cond="자리 없음"))
    # 2026-12-14 사용자 "서로 말이 안 맞잖아, 모순되는데": 숏이 진행 중이면 롱 줄은 숏이 끝날 때까지 쉼.
    #   백테스트(1H 숏 216건 중 진행 중에 4H 과매도 롱 신호가 난 57건): 숏 유지(그 시점부터) 58% +0.44% vs 숏 정리 후 롱 44% +0.07%
    if any(i.get("side") == "short" and i.get("st") == "open" for i in out):
        out = [i if i.get("side") != "long" else item("long", "—", "none", cond="숏 진행 중 · 숏 끝난 뒤",
               tip="숏 진행 중에 난 롱 신호 57건: 숏 유지 58% 건당 +0.44% · 숏 정리 후 롱 44% +0.07% → 숏 유지") for i in out]
    return out


def render_simple(items, price, top=None):
    """top: t15view.state() 결과 — 맨 위 「1시간 추세 · 15분」 칸(사용자 12/09 "1시간 추세 15분 봉으로")"""
    h = render(pick(items, price), None, foot="표의 시각은 UTC 기준 · PC에서 줄 위에 마우스를 올리면 백테스트 결과가 나옵니다")
    if top:
        a = "▲" if top["trend"] == 1 else "▼"; c = "L" if top["trend"] == 1 else "S"
        head = ('<tr class="sec %s"><td colspan="5">1시간 추세 %s · 15분 진입</td></tr>%s'
                '<tr class="sec B"><td colspan="5">백테스트 이익 자리</td></tr>') % (c, a, _row(top["item"]))
        h = h.replace('<th class="w">승률</th></tr>', '<th class="w">승률</th></tr>' + head, 1)
    return SIMPLE + h
