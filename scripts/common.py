"""Общие помощники: HTTP, время, хранение состояния, сравнение названий команд."""
import difflib
import http.client
import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "docs" / "data"
STATE_DIR = ROOT / "state"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


def http_json(url, headers=None, timeout=30, retries=2):
    """GET -> (json, headers в нижнем регистре). Повторяет при сетевых сбоях и 5xx."""
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read().decode("utf-8")
                return json.loads(body), {k.lower(): v for k, v in r.headers.items()}
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            last = HttpError(e.code, msg)
            if e.code < 500 and e.code != 429:
                raise last
        except (OSError, http.client.HTTPException, ValueError) as e:  # сеть, обрыв, битый JSON
            last = HttpError(0, f"{type(e).__name__}: {e}")
        time.sleep(2 * (attempt + 1))
    raise last


def http_post_json(url, payload, timeout=30):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, e.read().decode("utf-8", "replace")[:300])
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise HttpError(0, f"{type(e).__name__}: {e}")


def now_ms():
    return int(time.time() * 1000)


def iso_to_ms(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def utc_date(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def local_dt(ms, offset_hours):
    return datetime.fromtimestamp(ms / 1000, timezone(timedelta(hours=offset_hours)))


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, obj, pretty=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    if pretty:
        text = json.dumps(obj, ensure_ascii=False, indent=1)
    else:
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def log(*a):
    print(datetime.now(timezone.utc).strftime("%H:%M:%S"), *a, flush=True)


# ---------- сравнение названий команд (азербайджанская транслитерация vs английский) ----------

_AZ = str.maketrans({"ə": "e", "ı": "i", "ş": "s", "ç": "c", "ğ": "g", "ö": "o", "ü": "u", "İ": "i", "Ə": "e"})
_STOP = {
    "fc", "cf", "sc", "ac", "fk", "afc", "club", "de", "ssc", "as", "sv", "vfl", "vfb", "tsg", "rc", "ogc",
    "ss", "us", "cd", "ud", "sd", "rcd", "ca", "sk", "bk", "if", "ff", "kv", "krc", "rsc", "spor", "kulubu",
    "the", "and", "&", "calcio", "futbol", "football", "1", "u", "jk", "nk", "hnk", "pfk", "fkk",
}
# одинаковые замены для обеих сторон, чтобы «Mançester Yunayted» ≈ «Manchester United»
_PAIRS = [("igh", "ai"), ("sch", "s"), ("ch", "c"), ("sh", "s"), ("th", "t"), ("ph", "f"), ("w", "v"), ("q", "g"),
          ("x", "h"), ("j", "y"), ("ck", "k"), ("ou", "u"), ("ee", "i"), ("oo", "u"), ("yu", "u"), ("ay", "ai"),
          ("ey", "ei"), ("z", "s"), ("c", "k")]


# misli пишет эти клубы так, что по буквам их не узнать
ALIASES = {
    "psj": "Paris Saint Germain", "olimpik lion": "Lyon", "olimpik marsel": "Marseille", "trua": "Troyes",
    "suonsi siti": "Swansea City", "vulverhempton": "Wolverhampton Wanderers", "milluoll": "Millwall",
    "bavariya": "Bayern Munich",
    "olympique lyonnais": "Lyon", "stade rennais fc 1901": "Rennes", "stade rennais fc": "Rennes", "stade brestois 29": "Brest",
}


def norm_team(name):
    name = ALIASES.get(name.lower().strip(), name)
    s = name.lower().translate(_AZ)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    toks = [t for t in s.split() if t not in _STOP and not re.fullmatch(r"\d{2,4}", t)]
    s = " ".join(toks)
    for a, b in _PAIRS:
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)  # двойные буквы
    return s.strip()


def team_sim(a, b):
    na, nb = norm_team(a), norm_team(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    r = difflib.SequenceMatcher(None, na, nb).ratio()
    # одно название содержит другое («Inter» / «Inter Milan»)
    ta, tb = set(na.split()), set(nb.split())
    if ta and tb and (ta <= tb or tb <= ta):
        r = max(r, 0.85)
    # совпадает самое длинное слово («Wolverhampton Wanderers» / «Vulverhempton»)
    la, lb = max(na.split(), key=len), max(nb.split(), key=len)
    if len(la) >= 5 and difflib.SequenceMatcher(None, la, lb).ratio() > 0.8:
        r = max(r, 0.75)
    return r


def match_events(ours, theirs, get_ours, get_theirs, max_dt_min=20, min_score=0.55):
    """Сопоставляет матчи двух источников по времени начала и названиям.
    get_* -> (kickoff_ms, home, away). Возвращает {index_ours: index_theirs}."""
    cands = []
    for i, o in enumerate(ours):
        ko, oh, oa = get_ours(o)
        for j, t in enumerate(theirs):
            kt, th, ta = get_theirs(t)
            if abs(ko - kt) > max_dt_min * 60000:
                continue
            sh, sa = team_sim(oh, th), team_sim(oa, ta)
            score = (sh + sa) / 2
            if min(sh, sa) < 0.35 and score < 0.8:
                continue
            if score >= min_score:
                cands.append((score, i, j))
    cands.sort(reverse=True)
    used_i, used_j, out = set(), set(), {}
    for score, i, j in cands:
        if i in used_i or j in used_j:
            continue
        used_i.add(i)
        used_j.add(j)
        out[i] = j
    return out
