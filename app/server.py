"""PC 안에서만 동작하는 작은 웹서버. 브라우저 화면(static/index.html)과 데이터 API를 제공한다."""
import io
import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import gcal
import updater
from paths import data_dir, resource_dir

APP_ID = "SameDayCalendar"
def _read_version():
    for p in (resource_dir() / "VERSION", resource_dir().parent / "VERSION"):
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    return "0.0.0"


VERSION = _read_version()
WEEKDAYS = "월화수목금토일"

DEFAULT_SETTINGS = {
    "years": 5,
    "calendars": {},            # {cal_id: {"enabled": bool, "color": "#rrggbb"}}
    "hide_birthdays": True,
    "hide_lunar": True,
    "exclude_keywords": [],
    "year_order": "desc",       # "desc" = 최신 연도부터, "asc" = 오래된 연도부터
}

STATE = {
    "calendars": [],            # 구글에서 받은 캘린더 목록
    "events": {},               # {cal_id: [event]}
    "loaded_key": None,
    "loading": False,
    "progress": [0, 0],
    "error": None,
    "last_ping": time.time(),
}
DEMO = os.environ.get("SAMEDAY_DEMO")
HTTPD = None   # main.py가 넣어 준다 (업데이트 때 포트를 비우는 데 사용)


def shutdown_server():
    if HTTPD is not None:
        HTTPD.shutdown()
        HTTPD.server_close()


# ---------------------------------------------------------------- 설정
def settings_path():
    return data_dir() / "settings.json"


def load_settings():
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    p = settings_path()
    if p.exists():
        try:
            s.update(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    s["years"] = max(1, min(30, int(s.get("years", 5))))
    if s.get("year_order") not in ("asc", "desc"):
        s["year_order"] = "desc"
    return s


def ordered_years(years, s=None):
    """설정한 정렬 방향으로 연도를 늘어놓는다."""
    s = s or load_settings()
    return sorted(years, reverse=(s["year_order"] == "desc"))


def save_settings(s):
    settings_path().write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def year_range(s):
    this = date.today().year
    return list(range(this - s["years"] + 1, this + 1))


def readable(hex_color):
    """구글 캘린더 색은 배경용이라 밝은 색이 많다. 흰 바탕 글자로 읽히도록 충분히 어둡게 만든다."""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "#333333"
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))

    def lum(r, g, b):
        def ch(c):
            c /= 255
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)

    while lum(r, g, b) > 0.18:
        r, g, b = int(r * 0.85), int(g * 0.85), int(b * 0.85)
    return f"#{r:02x}{g:02x}{b:02x}"


def calendars_with_settings(s):
    out = []
    for c in STATE["calendars"]:
        cs = s["calendars"].get(c["id"], {})
        default_on = not (c["is_holiday"] or c["is_birthday"])
        out.append({**c,
                    "enabled": cs.get("enabled", default_on),
                    "color": cs.get("color", readable(c["color"])),
                    "show_desc": bool(cs.get("show_desc", False)),
                    "default_color": readable(c["color"])})
    return out


# ---------------------------------------------------------------- 데이터 불러오기
def refresh_calendars():
    if DEMO:
        STATE["calendars"] = json.loads(open(DEMO, encoding="utf-8").read())["calendars"]
    else:
        STATE["calendars"] = gcal.list_calendars()


def start_load(force=False):
    if STATE["loading"]:
        return
    STATE.update(loading=True, error=None, progress=[0, 0])

    def run():
        try:
            if not STATE["calendars"] or force:
                refresh_calendars()
            s = load_settings()
            cals = [c["id"] for c in calendars_with_settings(s) if c["enabled"]]
            years = year_range(s)
            if DEMO:
                demo = json.loads(open(DEMO, encoding="utf-8").read())["events"]
                STATE["events"] = {c: [e for e in demo.get(c, []) if int(e["date"][:4]) in years]
                                   for c in cals}
                STATE["progress"] = [1, 1]
            else:
                STATE["events"] = gcal.get_events(
                    cals, years, force=force,
                    progress=lambda d, t: STATE.__setitem__("progress", [d, t]))
            STATE["loaded_key"] = (tuple(sorted(cals)), tuple(years))
        except Exception as e:
            STATE["error"] = f"일정을 불러오지 못했습니다: {e}"
        finally:
            STATE["loading"] = False

    threading.Thread(target=run, daemon=True).start()


def filtered_events():
    """설정을 적용한 (cal, event) 목록."""
    s = load_settings()
    cals = {c["id"]: c for c in calendars_with_settings(s) if c["enabled"]}
    years = set(year_range(s))
    out = []
    for cid, evs in STATE["events"].items():
        if cid not in cals:
            continue
        for e in evs:
            if int(e["date"][:4]) in years and gcal.keep_event(e, s):
                out.append((cals[cid], e))
    out.sort(key=lambda x: (x[1]["date"], x[1]["time"] or "00:00", x[1]["title"]))
    return out, years


def _ev_json(cal, e):
    return {"time": e["time"], "title": e["title"], "end": e["end"], "location": e["location"],
            "recurring": e["recurring"], "cal": cal["name"], "color": cal["color"],
            "cid": cal["id"], "id": e.get("id", ""), "date": e["date"],
            "desc": e.get("desc", "") if cal.get("show_desc") else "",
            "has_desc": bool(e.get("desc"))}   # 설명이 있으면 메모 아이콘 표시


def event_detail(cal_id, event_id, day, title="", tm=""):
    """세부 정보 창에 보여 줄 내용. 데모 모드나 일정 id가 없으면 저장된 정보만 쓴다."""
    cal = next((c for c in STATE["calendars"] if c["id"] == cal_id), {"name": cal_id, "color": "#333"})
    s = load_settings()
    color = s["calendars"].get(cal_id, {}).get("color", readable(cal.get("color", "#333333")))
    base = {"calendar": cal.get("name", cal_id), "color": color}
    if not DEMO and event_id:
        return {**base, **gcal.get_event_detail(cal_id, event_id), "source": "google"}
    # 저장된 사본에서 찾기
    for e in STATE["events"].get(cal_id, []):
        if (event_id and e.get("id") == event_id) or (
                not event_id and e["date"] == day and e["title"] == title and e["time"] == tm):
            start = {"date": e["date"]} if not e["time"] else {"dateTime": f"{e['date']}T{e['time']}:00"}
            # 구글 형식에 맞춰 종일 일정의 끝은 '마지막 날 다음 날'로 준다
            last = date.fromisoformat(e["end"] or e["date"])
            end = {"date": (last + timedelta(days=1)).isoformat()} if not e["time"] else {}
            return {**base, "title": e["title"], "start": start, "end": end,
                    "location": e["location"], "description": "", "attendees": [],
                    "video": "", "attachments": [],
                    "recurrence": [], "recurring": e["recurring"], "html_link": "",
                    "status": "confirmed", "busy": True, "source": "cache"}
    raise LookupError("일정을 찾을 수 없습니다. [새로고침] 후 다시 시도하세요.")


def day_view(mmdd):
    evs, years = filtered_events()
    res = []
    for y in ordered_years(years):
        try:
            d = date.fromisoformat(f"{y}-{mmdd}")
        except ValueError:  # 2월 29일이 없는 해
            res.append({"year": y, "exists": False, "events": []})
            continue
        items = [_ev_json(c, e) for c, e in evs if e["date"] == d.isoformat()]
        res.append({"year": y, "exists": True, "weekday": WEEKDAYS[d.weekday()],
                    "future": d > date.today(), "events": items})
    return {"mmdd": mmdd, "years": res, "year_order": load_settings()["year_order"]}


def month_view(month):
    evs, years = filtered_events()
    ys = ordered_years(years)
    rows = {}
    for c, e in evs:
        if int(e["date"][5:7]) != month:
            continue
        mmdd = e["date"][5:]
        rows.setdefault(mmdd, {str(y): [] for y in ys})
        rows[mmdd][e["date"][:4]].append(_ev_json(c, e))
    today = date.today()
    today_mmdd = today.strftime("%m-%d") if today.month == month else None
    if today_mmdd and today_mmdd not in rows:
        rows[today_mmdd] = {str(y): [] for y in ys}   # 오늘은 일정이 없어도 행을 보여 준다
    out = []
    for mmdd in sorted(rows):
        cells = []
        for y in ys:
            try:
                wd = WEEKDAYS[date.fromisoformat(f"{y}-{mmdd}").weekday()]
            except ValueError:
                wd = ""
            cells.append({"year": y, "weekday": wd, "events": rows[mmdd][str(y)]})
        out.append({"mmdd": mmdd, "count": sum(1 for x in cells if x["events"]), "cells": cells,
                    "is_today": mmdd == today_mmdd})
    return {"month": month, "years": ys, "rows": out, "today": today_mmdd,
            "this_year": today.year, "year_order": load_settings()["year_order"]}


# ---------------------------------------------------------------- 엑셀 내보내기
def export_xlsx():
    from openpyxl import Workbook
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    FN = "맑은 고딕"
    evs, years = filtered_events()
    ys = ordered_years(years)
    by = {}
    for c, e in evs:
        by.setdefault(e["date"][5:], {}).setdefault(e["date"][:4], []).append((c, e))

    wb = Workbook()
    ws = wb.active
    ws.title = "연도별 비교"
    ws["A1"] = f"연도별 같은 날 일정 비교 ({min(ys)}~{max(ys)})"
    ws["A1"].font = Font(name=FN, bold=True, size=14)
    ws["A2"] = f"만든 날: {date.today().isoformat()} · 글자색은 프로그램 설정의 캘린더 색상"
    ws["A2"].font = Font(name=FN, size=9, color="595959")
    thin = Side(style="thin", color="BFBFBF")
    bor = Border(left=thin, right=thin, top=thin, bottom=thin)
    hf = PatternFill("solid", fgColor="1F3864")
    head = ["월", "날짜", "일정 있는 연도 수"] + [str(y) for y in ys]
    for i, h in enumerate(head, 1):
        c = ws.cell(4, i, h)
        c.font = Font(name=FN, bold=True, color="FFFFFF", size=10)
        c.fill = hf
        c.border = bor
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    today_mmdd = date.today().strftime("%m-%d")
    today_fill = PatternFill("solid", fgColor="FFF2CC")
    r = 5
    for mmdd in sorted(by):
        ws.cell(r, 1, f"{int(mmdd[:2])}월")
        ws.cell(r, 2, mmdd.replace("-", "."))
        last_col = get_column_letter(3 + len(ys))
        ws.cell(r, 3, f"=COUNTA(D{r}:{last_col}{r})")
        lines_max = 1
        for j, y in enumerate(ys):
            items = by[mmdd].get(str(y), [])
            if not items:
                continue
            wd = WEEKDAYS[date.fromisoformat(f"{y}-{mmdd}").weekday()]
            blocks = [TextBlock(InlineFont(rFont=FN, sz=9, color="7F7F7F"), f"({wd})\n")]
            for n, (cal, e) in enumerate(items):
                t = (e["time"] + " " if e["time"] else "") + e["title"]
                if e["end"]:
                    t += f" (~{e['end'][5:].replace('-', '.')})"
                last = n == len(items) - 1
                desc = e.get("desc", "") if cal.get("show_desc") else ""
                blocks.append(TextBlock(InlineFont(rFont=FN, sz=9, color=cal["color"].lstrip("#").upper()),
                                        "• " + t + ("" if last and not desc else "\n")))
                if desc:  # 설명 표시를 켠 캘린더는 설명을 회색 작은 글씨로 덧붙인다
                    short = desc if len(desc) <= 300 else desc[:300] + "…"
                    blocks.append(TextBlock(InlineFont(rFont=FN, sz=8, color="7F7F7F"),
                                            "   " + short.replace("\n", "\n   ") + ("" if last else "\n")))
            ws.cell(r, 4 + j).value = CellRichText(blocks)
            lines_max = max(lines_max, 1 + sum(
                1 + len(e["title"]) // 30
                + ((e.get("desc", "")[:300].count("\n") + 1 + len(e.get("desc", "")[:300]) // 40)
                   if cal.get("show_desc") and e.get("desc") else 0)
                for cal, e in items))
        ws.row_dimensions[r].height = max(18, lines_max * 12.5 + 4)
        for i in range(1, 4 + len(ys)):
            c = ws.cell(r, i)
            c.border = bor
            c.alignment = Alignment(vertical="top", wrap_text=True,
                                    horizontal="center" if i <= 3 else "left")
            if i <= 3:
                c.font = Font(name=FN, size=10, bold=(i == 2))
            if mmdd == today_mmdd:
                c.fill = today_fill
        if mmdd == today_mmdd:
            ws.cell(r, 2).value = f"{mmdd.replace('-', '.')} 오늘"
        r += 1
    for i, w in enumerate([6, 8, 9] + [40] * len(ys), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "D5"
    ws.auto_filter.ref = f"A4:{get_column_letter(3 + len(ys))}{max(r - 1, 4)}"

    w2 = wb.create_sheet("일정 목록")
    for i, h in enumerate(["날짜", "요일", "시간", "종료일", "캘린더", "일정명"], 1):
        c = w2.cell(1, i, h)
        c.font = Font(name=FN, bold=True, color="FFFFFF", size=10)
        c.fill = hf
    for n, (cal, e) in enumerate(evs, 2):
        d = date.fromisoformat(e["date"])
        vals = [d, WEEKDAYS[d.weekday()], e["time"] or "종일", e["end"], cal["name"], e["title"]]
        for i, v in enumerate(vals, 1):
            c = w2.cell(n, i, v)
            c.font = Font(name=FN, size=10, color=cal["color"].lstrip("#").upper())
        w2.cell(n, 1).number_format = "yyyy-mm-dd"
    for i, w in enumerate([12, 6, 8, 12, 18, 70], 1):
        w2.column_dimensions[get_column_letter(i)].width = w
    w2.freeze_panes = "A2"
    w2.auto_filter.ref = f"A1:F{max(len(evs) + 1, 1)}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- HTTP 처리
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _local_only(self):
        # 다른 사이트가 이 프로그램을 몰래 호출하지 못하게, 같은 주소에서 온 요청만 받는다.
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin and not origin.endswith(host):
            self._send(403, {"error": "forbidden"})
            return False
        if not (host.startswith("127.0.0.1") or host.startswith("localhost")):
            self._send(403, {"error": "forbidden"})
            return False
        return True

    def do_GET(self):
        if not self._local_only():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        STATE["last_ping"] = time.time()
        try:
            if u.path in ("/", "/index.html"):
                html = (resource_dir() / "static" / "index.html").read_bytes()
                return self._send(200, html, "text/html; charset=utf-8")
            if u.path == "/api/ping":
                return self._send(200, {"app": APP_ID, "version": VERSION})
            if u.path == "/api/status":
                st = {"has_client_secret": True, "logged_in": True, "login_running": False,
                      "login_error": None} if DEMO else gcal.login_status()
                s = load_settings()
                return self._send(200, {**st, "demo": bool(DEMO), "version": VERSION,
                                        "loading": STATE["loading"], "progress": STATE["progress"],
                                        "error": STATE["error"],
                                        "loaded": STATE["loaded_key"] is not None,
                                        "years": year_range(s), "data_dir": str(data_dir())})
            if u.path == "/api/settings":
                s = load_settings()
                return self._send(200, {**s, "calendar_list": calendars_with_settings(s)})
            if u.path == "/api/day":
                d = q.get("date") or date.today().isoformat()
                return self._send(200, day_view(d[5:10]))
            if u.path == "/api/month":
                return self._send(200, month_view(int(q.get("month") or date.today().month)))
            if u.path == "/api/update/check":
                try:
                    return self._send(200, updater.check(VERSION, force=q.get("force") == "1"))
                except Exception as e:
                    return self._send(200, {"current": VERSION, "error":
                                            f"업데이트 정보를 확인하지 못했습니다(인터넷 연결 확인): {e}"})
            if u.path == "/api/update/status":
                return self._send(200, {**updater.STATE, "version": VERSION})
            if u.path == "/api/event":
                try:
                    return self._send(200, event_detail(q.get("cal", ""), q.get("id", ""),
                                                        q.get("date", ""), q.get("title", ""),
                                                        q.get("time", "")))
                except LookupError as e:
                    return self._send(404, {"error": str(e)})
            if u.path == "/api/export.xlsx":
                data = export_xlsx()
                fn = f"같은날_일정비교_{datetime.now():%Y%m%d}.xlsx"
                from urllib.parse import quote as q_
                return self._send(200, data,
                                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": f"attachment; filename*=UTF-8''{q_(fn)}"})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": str(e)})

    def do_POST(self):
        if not self._local_only():
            return
        u = urlparse(self.path)
        STATE["last_ping"] = time.time()
        try:
            b = self._body()
            if u.path == "/api/login":
                gcal.start_login()
                return self._send(200, {"ok": True})
            if u.path == "/api/logout":
                gcal.logout()
                STATE.update(calendars=[], events={}, loaded_key=None)
                return self._send(200, {"ok": True})
            if u.path == "/api/load":
                start_load(force=bool(b.get("force")))
                return self._send(200, {"ok": True})
            if u.path == "/api/settings":
                s = load_settings()
                for k in ("years", "hide_birthdays", "hide_lunar", "exclude_keywords", "calendars",
                          "year_order"):
                    if k in b:
                        s[k] = b[k]
                s["years"] = max(1, min(30, int(s["years"])))
                if s.get("year_order") not in ("asc", "desc"):
                    s["year_order"] = "desc"
                save_settings(s)
                return self._send(200, {"ok": True})
            if u.path == "/api/update/apply":
                updater.start_update(VERSION, shutdown_server)
                return self._send(200, {"ok": True})
            if u.path == "/api/quit":
                self._send(200, {"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.5), os._exit(0)), daemon=True).start()
                return
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": str(e)})


def watchdog(idle_minutes=20):
    """브라우저 화면이 닫히고 오래 지나면 프로그램을 스스로 종료한다."""
    while True:
        time.sleep(30)
        if time.time() - STATE["last_ping"] > idle_minutes * 60:
            os._exit(0)


def make_server(port):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
