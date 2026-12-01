"""구글 캘린더 읽기 전용 연동.

- 권한 범위는 calendar.readonly 하나뿐이라 일정을 만들거나 고칠 수 없다.
- 연도 단위로 일정을 받아 캐시에 저장하고, 화면은 캐시에서 바로 그린다.
"""
import hashlib
import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import quote

from paths import client_secret_path, data_dir

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
API = "https://www.googleapis.com/calendar/v3"
FIELDS = ("items(id,status,summary,start,end,eventType,recurringEventId,location),"
          "nextPageToken")

_lock = threading.Lock()
_login_state = {"running": False, "error": None}


# ---------------------------------------------------------------- 로그인
def _token_file():
    return data_dir() / "token.json"


def load_credentials():
    """저장된 로그인 정보를 읽고, 만료됐으면 갱신한다. 없거나 실패하면 None."""
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request

    tf = _token_file()
    if not tf.exists():
        return None
    try:
        creds = Credentials.from_authorized_user_file(str(tf), SCOPES)
    except Exception:
        return None
    if creds.valid:
        return creds
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            tf.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except Exception:
            return None
    return None


def login_status():
    creds = load_credentials()
    return {
        "has_client_secret": client_secret_path() is not None,
        "logged_in": creds is not None,
        "login_running": _login_state["running"],
        "login_error": _login_state["error"],
    }


SUCCESS_HTML = ("<html><head><meta charset='utf-8'></head><body style='font-family:sans-serif;"
                "text-align:center;padding-top:80px'><h2>구글 계정 연결이 완료됐습니다.</h2>"
                "<p>이 탭을 닫고 프로그램 화면으로 돌아가세요.</p></body></html>")


def start_login():
    """브라우저에서 구글 로그인 창을 연다. 끝날 때까지 별도 스레드에서 기다린다."""
    if _login_state["running"]:
        return

    def run():
        from google_auth_oauthlib.flow import InstalledAppFlow
        _login_state.update(running=True, error=None)
        try:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path()), SCOPES)
            creds = flow.run_local_server(
                host="localhost", port=0, open_browser=True,
                authorization_prompt_message="", success_message=SUCCESS_HTML,
                timeout_seconds=600, prompt="consent")
            _token_file().write_text(creds.to_json(), encoding="utf-8")
        except Exception as e:  # 사용자가 창을 닫거나 거부한 경우 등
            _login_state["error"] = f"구글 연결에 실패했습니다: {e}"
        finally:
            _login_state["running"] = False

    threading.Thread(target=run, daemon=True).start()


def logout():
    tf = _token_file()
    if tf.exists():
        tf.unlink()
    clear_cache()


# ---------------------------------------------------------------- API 호출
def _session():
    from google.auth.transport.requests import AuthorizedSession
    creds = load_credentials()
    if creds is None:
        raise PermissionError("구글 계정이 연결되어 있지 않습니다.")
    return AuthorizedSession(creds)


def list_calendars():
    s = _session()
    out, token = [], None
    while True:
        params = {"maxResults": 250, "showHidden": "true"}
        if token:
            params["pageToken"] = token
        r = s.get(f"{API}/users/me/calendarList", params=params, timeout=30)
        r.raise_for_status()
        j = r.json()
        for c in j.get("items", []):
            out.append({
                "id": c["id"],
                "name": c.get("summaryOverride") or c.get("summary", c["id"]),
                "color": c.get("backgroundColor", "#4285f4"),
                "primary": bool(c.get("primary")),
                "is_holiday": "#holiday@" in c["id"],
                "is_birthday": "#contacts@" in c["id"] or c["id"].startswith("addressbook#"),
            })
        token = j.get("nextPageToken")
        if not token:
            break
    out.sort(key=lambda c: (not c["primary"], c["is_holiday"], c["name"]))
    return out


def _fetch_year(cal_id, year):
    s = _session()
    items, token = [], None
    tmin = f"{year}-01-01T00:00:00Z"
    tmax = f"{year + 1}-01-01T00:00:00Z"
    while True:
        params = {"timeMin": tmin, "timeMax": tmax, "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": 2500, "fields": FIELDS}
        if token:
            params["pageToken"] = token
        r = s.get(f"{API}/calendars/{quote(cal_id, safe='')}/events", params=params, timeout=60)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        j = r.json()
        items.extend(j.get("items", []))
        token = j.get("nextPageToken")
        if not token:
            break
    return [_normalize(e) for e in items if e.get("status") != "cancelled"]


def _normalize(e):
    st, en = e.get("start", {}), e.get("end", {})
    if "date" in st:  # 종일 일정
        d = st["date"]
        t = ""
        end_d = en.get("date")
        last = (date.fromisoformat(end_d) - timedelta(days=1)).isoformat() if end_d else d
    else:
        sdt = datetime.fromisoformat(st["dateTime"].replace("Z", "+00:00")).astimezone()
        d, t = sdt.date().isoformat(), sdt.strftime("%H:%M")
        last = d
        if en.get("dateTime"):
            edt = datetime.fromisoformat(en["dateTime"].replace("Z", "+00:00")).astimezone()
            last = (edt - timedelta(seconds=1)).date().isoformat()
    return {
        "id": e.get("id", ""),
        "date": d, "time": t, "end": last if last != d else "",
        "title": (e.get("summary") or "(제목 없음)").strip(),
        "location": e.get("location", ""),
        "type": e.get("eventType", "default"),
        "recurring": "recurringEventId" in e,
    }


# ---------------------------------------------------------------- 일정 세부 정보
DETAIL_FIELDS = ("id,status,summary,description,location,start,end,created,updated,htmlLink,"
                 "creator(email,displayName),organizer(email,displayName),"
                 "attendees(email,displayName,responseStatus,organizer,self,optional),"
                 "hangoutLink,conferenceData(entryPoints(entryPointType,uri,label)),"
                 "attachments(title,fileUrl),recurringEventId,recurrence,eventType,visibility,"
                 "transparency,colorId")


def _html_to_text(s):
    """구글 일정 설명은 HTML일 수 있다. 태그를 빼고 줄바꿈과 링크 주소만 남긴다."""
    if not s:
        return ""
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s)
    s = re.sub(r'(?is)<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
               lambda m: m.group(2) if m.group(1) in m.group(2) else f"{m.group(2)} ({m.group(1)})", s)
    s = re.sub(r"(?s)<[^>]+>", "", s)
    s = html.unescape(s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def get_event_detail(cal_id, event_id):
    """일정 하나의 세부 정보를 구글에서 바로 읽어 온다 (읽기 전용)."""
    s = _session()
    r = s.get(f"{API}/calendars/{quote(cal_id, safe='')}/events/{quote(event_id, safe='')}",
              params={"fields": DETAIL_FIELDS}, timeout=30)
    r.raise_for_status()
    e = r.json()
    recurrence = e.get("recurrence")
    if not recurrence and e.get("recurringEventId"):
        try:  # 반복 일정의 한 회차면 원본 일정에서 반복 규칙을 읽는다
            m = s.get(f"{API}/calendars/{quote(cal_id, safe='')}/events/"
                      f"{quote(e['recurringEventId'], safe='')}",
                      params={"fields": "recurrence"}, timeout=30)
            if m.ok:
                recurrence = m.json().get("recurrence")
        except Exception:
            pass
    video = e.get("hangoutLink", "")
    for ep in (e.get("conferenceData") or {}).get("entryPoints", []):
        if ep.get("entryPointType") == "video" and ep.get("uri"):
            video = ep["uri"]
    return {
        "title": (e.get("summary") or "(제목 없음)").strip(),
        "start": e.get("start", {}), "end": e.get("end", {}),
        "location": e.get("location", ""),
        "description": _html_to_text(e.get("description", "")),
        "organizer": e.get("organizer", {}), "creator": e.get("creator", {}),
        "attendees": e.get("attendees", []),
        "video": video,
        "attachments": e.get("attachments", []),
        "recurrence": recurrence or [],
        "recurring": bool(e.get("recurringEventId") or recurrence),
        "html_link": e.get("htmlLink", ""),
        "status": e.get("status", ""),
        "visibility": e.get("visibility", "default"),
        "busy": e.get("transparency", "opaque") != "transparent",
        "created": e.get("created", ""), "updated": e.get("updated", ""),
    }


# ---------------------------------------------------------------- 캐시
def _cache_file(cal_id, year):
    h = hashlib.sha1(cal_id.encode()).hexdigest()[:16]
    return data_dir() / "cache" / f"v2_{h}_{year}.json"   # v2: 일정 id 포함 (세부 정보 조회용)


def clear_cache():
    for f in (data_dir() / "cache").glob("*.json"):
        f.unlink()


def _is_fresh(meta, year):
    age = time.time() - meta.get("fetched_at", 0)
    this_year = date.today().year
    if year < this_year:
        return age < 7 * 24 * 3600      # 지난 해: 7일간 재사용
    return age < 10 * 60                # 올해·내년: 10분간 재사용


def get_events(cal_ids, years, force=False, progress=None):
    """{cal_id: [event,...]} 반환. 필요한 연도만 구글에서 받아온다."""
    jobs = []
    result = {c: [] for c in cal_ids}
    for c in cal_ids:
        for y in years:
            f = _cache_file(c, y)
            if not force and f.exists():
                try:
                    j = json.loads(f.read_text(encoding="utf-8"))
                    if _is_fresh(j, y):
                        result[c].extend(j["events"])
                        continue
                except Exception:
                    pass
            jobs.append((c, y))

    total, done = len(jobs), 0
    if progress:
        progress(done, total)

    def work(job):
        c, y = job
        ev = _fetch_year(c, y)
        _cache_file(c, y).write_text(
            json.dumps({"fetched_at": time.time(), "events": ev}, ensure_ascii=False),
            encoding="utf-8")
        return c, ev

    errors = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for fut in [ex.submit(work, j) for j in jobs]:
            try:
                c, ev = fut.result()
                with _lock:
                    result[c].extend(ev)
            except Exception as e:
                errors.append(str(e))
            done += 1
            if progress:
                progress(done, total)
    if errors and len(errors) == len(jobs):
        raise RuntimeError(errors[0])
    return result


# ---------------------------------------------------------------- 걸러내기
LUNAR = re.compile(r"^(음|윤)\s?\d{1,2}\.\d{1,2}")
JEOLGI = set("소한 대한 입춘 우수 경칩 춘분 청명 곡우 입하 소만 망종 하지 소서 대서 "
             "입추 처서 백로 추분 한로 상강 입동 소설 대설 동지".split())
BIRTHDAY_WORDS = re.compile(r"생일|생신|birthday", re.I)


def keep_event(ev, opts):
    title = ev["title"]
    if opts.get("hide_birthdays", True):
        if str(ev.get("type", "")).lower() == "birthday" or BIRTHDAY_WORDS.search(title):
            return False
    if opts.get("hide_lunar", True):
        base = re.sub(r"\(.*?\)", "", title).strip()
        if LUNAR.match(title) or base in JEOLGI:
            return False
    for kw in opts.get("exclude_keywords", []):
        kw = kw.strip()
        if kw and kw in title:
            return False
    return True
