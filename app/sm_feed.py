# 2026-11-20 사용자 "SM을 차트에 연결": GitHub Actions(xrp-sm.yml)가 sm-data 브랜치에 올린 sm_xrp.json 을 5분마다 읽어 옴
# (하이퍼리퀴드 공개 데이터로 계산한 XRP 스마트머니/스튜피드머니 롱·숏. stupidmoney.io 는 직접 긁지 않음 - 약관·가짜 데이터)
# 2026-11-21 "에러 없이 잘 작동하도록 해결": Actions 결과가 40분 넘게 안 오면(예약 실행 밀림·중단) 대시보드가
#   직접 XRP 보유 지갑(결과의 pos 목록) + 순번 150개만 다시 조회해 숫자를 갱신 - 백그라운드, 30분에 한 번, 실패해도 이전 값 유지.
#   보유 지갑 목록이 없으면(옛 형식 데이터) 처음 한 번만 _sm_wallets.json 전체(6천여 개)를 초당 4건으로 훑어 만든다(약 27분).
import json, os, re, sys, time, threading, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.expanduser(r"~\Documents\pgodrl77")
REPO_CFG = os.path.join(REPO, ".git", "config")
LOCAL = os.path.join(BASE, "sm_xrp.json")
STALE = 40 * 60          # 이보다 오래되면 로컬 갱신
LOCAL_EVERY = 30 * 60    # 로컬 갱신 간격 (선박 회선: 1회 약 300건·0.6MB)
_c = {"t": 0, "d": None, "err": None, "lt": 0, "busy": False, "lerr": None}
_lk = threading.Lock()


def _token():
    try:
        m = re.search(r"https://([^@/\s]+)@github\.com/([^\s]+?)(?:\.git)?\s", open(REPO_CFG, encoding="utf-8").read() + "\n")
        tok = m.group(1).split(":")[-1]
        return tok, m.group(2)
    except Exception:
        return None, None


def _load_local():
    try:
        return json.load(open(LOCAL, encoding="utf-8"))
    except Exception:
        return None


def _save_local(d):
    try:
        tmp = LOCAL + ".tmp"
        json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
        os.replace(tmp, LOCAL)
    except Exception:
        pass


def _fetch():
    tok, repo = _token()
    if not tok:
        raise RuntimeError("GitHub 토큰 없음")
    req = urllib.request.Request("https://api.github.com/repos/%s/contents/sm_xrp.json?ref=sm-data" % repo,
                                 headers={"Authorization": "token " + tok, "Accept": "application/vnd.github.raw",
                                          "User-Agent": "xrp-dash"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read())


def _sm_mod():
    p = os.path.join(REPO, "ops", "okx")
    if p not in sys.path:
        sys.path.insert(0, p)
    import sm_xrp
    return sm_xrp


WALLETS = os.path.join(BASE, "_sm_wallets.json")  # {smart:[주소], stupid:[주소]} - 리더보드에서 뽑아 둔 지갑 목록
ROT_N = 150  # 로컬 갱신마다 새 보유자 찾기용으로 돌려 보는 지갑 수 (약 22시간에 전체 한 바퀴)


def _wallets():
    try:
        w = json.load(open(WALLETS, encoding="utf-8"))
        return sorted((a, k) for k in ("smart", "stupid") for a in w.get(k, []))
    except Exception:
        return []


def _local_refresh(base):
    """보유 지갑 + 순번 150개를 다시 조회해 새 결과를 만든다 (백그라운드 스레드).
    보유 지갑 목록(pos)이 아예 없으면 처음 한 번만 전체 지갑을 천천히 훑어 목록을 만든다."""
    try:
        S = _sm_mod()
        allw = _wallets()
        hold = {p["a"]: p["g"] for p in base.get("pos") or []}
        boot = "pos" not in base
        lcur = int(base.get("lcur", 0) or 0)
        if boot:
            if not allw:
                raise RuntimeError("지갑 목록 없음")
            items, budget = allw, 3000
        else:
            rest = [x for x in allw if x[0] not in hold]
            lcur %= max(1, len(rest))
            rot = (rest[lcur:] + rest[:lcur])[:ROT_N]
            items, budget = list(hold.items()) + rot, 300
        found, ok, fails, skipped = S.scan(items, budget=budget, rate=4, threads=4)
        if len(ok) < len(items) * 0.6 and not boot:
            raise RuntimeError("조회 실패 %d/%d" % (len(items) - len(ok), len(items)))
        if not boot:
            lcur += len(items) - len(hold)
        pos = []
        for a, g in items:
            if a in ok:
                pos += [dict(p, g=g) for p in found.get(a, [])]
            elif a in hold:  # 실패한 보유 지갑은 직전 값 유지
                pos += [p for p in base["pos"] if p["a"] == a]
        mid = float(S.get(S.INFO, {"type": "allMids"}).get(S.COIN, 0))
        extra = {k: base.get(k) for k in ("wallets", "cursor")}
        extra.update(scanned=len(ok), fails=fails, skipped=skipped, carried=0, src="local", lcur=lcur,
                     base_t=base.get("base_t", base.get("t")))
        if boot:
            extra["wallets"] = len(allw)
        d = S.build(pos, mid, base, extra)
        with _lk:
            cur = _c["d"]
            if not cur or d["t"] > cur.get("t", 0):
                _c["d"] = d
                _save_local(d)
            _c["lerr"] = None
    except Exception as e:
        with _lk:
            _c["lerr"] = str(e)[:120]
    finally:
        with _lk:
            _c["busy"] = False


def get():
    with _lk:
        if _c["d"] is None:
            _c["d"] = _load_local()
        now = time.time()
        if now - _c["t"] > 300:
            _c["t"] = now
            try:
                g = _fetch()
                d0 = _c["d"]
                if not d0 or g.get("t", 0) >= d0.get("t", 0) or (d0.get("src") == "local" and g.get("t", 0) > (d0.get("base_t") or 0)):
                    _c["d"] = g
                    _save_local(g)
                _c["err"] = None
            except Exception as e:
                _c["err"] = str(e)[:120]
        d = _c["d"]
        if d and now - d.get("t", 0) > STALE and now - _c["lt"] > LOCAL_EVERY and not _c["busy"]:
            _c["lt"], _c["busy"] = now, True
            threading.Thread(target=_local_refresh, args=(d,), daemon=True).start()
        err, lerr, busy = _c["err"], _c["lerr"], _c["busy"]
    if not d:
        return dict(err=err or lerr or "데이터 없음")
    out = {k: v for k, v in d.items() if k not in ("hist", "pos")}
    age = int(time.time() - d.get("t", 0))
    # 오래돼도 숫자는 보여 주되, 에러 문구는 실제로 갱신이 막혔을 때만
    return dict(out, hist=None, age=age, err=(lerr or err) if age > STALE else None, updating=busy)
