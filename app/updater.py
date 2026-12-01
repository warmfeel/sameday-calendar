"""새 버전 확인과 자동 업데이트.

- GitHub 공개 릴리스(releases/latest)에서 최신 버전을 확인한다. 로그인이 필요 없다.
- 자동 업데이트: 새 zip을 받아 SHA256SUMS.txt로 무결성을 확인한 뒤,
  실행 중인 프로그램 파일 이름을 .old로 바꾸고 새 파일을 같은 자리에 넣어 다시 실행한다.
  (Windows는 실행 중인 .exe도 이름 바꾸기는 허용한다. Mac은 .app 폴더를 바꾼다.)
- 자동 업데이트가 안 되는 경우(폴더 쓰기 권한 없음 등)에는 다운로드 링크를 준다.
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from paths import resource_dir

DEFAULT_REPO = "warmfeel/sameday-calendar"
API_BASE = os.environ.get("SAMEDAY_UPDATE_API", "https://api.github.com")   # 시험용으로만 바꿈
UA = {"User-Agent": "SameDayCalendar-Updater", "Accept": "application/vnd.github+json"}

STATE = {"state": "idle", "done": 0, "total": 0, "error": None}
_cache = {"at": 0, "data": None}


def repo():
    f = resource_dir() / "build_info.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8")).get("repo") or DEFAULT_REPO
        except Exception:
            pass
    return DEFAULT_REPO


def asset_name():
    if sys.platform == "win32":
        return "SameDayCalendar-Windows.zip"
    if sys.platform == "darwin":
        return ("SameDayCalendar-Mac-AppleSilicon.zip" if platform.machine() == "arm64"
                else "SameDayCalendar-Mac-Intel.zip")
    return "SameDayCalendar-Linux.zip"   # 리눅스(시험용)


def vtuple(v):
    out = []
    for p in str(v).lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out + [0] * (3 - len(out)))


# ---------------------------------------------------------------- 설치 위치
def install_target():
    """바꿔 끼울 대상: Windows는 .exe 파일, Mac은 .app 폴더. 개발 실행이면 None."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        for p in exe.parents:
            if p.suffix == ".app":
                return p
        return None
    return exe   # Windows .exe (리눅스 시험 빌드도 같은 방식)


def old_path(target):
    if target.suffix == ".app":
        return target.with_name(target.stem + ".old.app")
    return target.with_name(target.stem + ".old" + target.suffix)


def can_auto_update():
    t = install_target()
    if t is None:
        return False, "개발용 실행에서는 자동 업데이트를 하지 않습니다."
    if not os.access(t.parent, os.W_OK):
        return False, f"프로그램 폴더({t.parent})에 쓸 권한이 없습니다. 다운로드 받아 직접 바꿔 주세요."
    return True, ""


def cleanup_old():
    """지난 업데이트에서 남은 .old 파일을 지운다 (프로그램 시작 시 호출)."""
    t = install_target()
    if not t:
        return
    o = old_path(t)
    for _ in range(10):
        try:
            if o.is_dir():
                shutil.rmtree(o)
            elif o.exists():
                o.unlink()
            break
        except OSError:
            time.sleep(1)  # 이전 프로세스가 아직 파일을 쥐고 있을 수 있음
    for tmp in t.parent.glob(".sdc_update_*"):
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 새 버전 확인
def _get_json(url, timeout=15):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def check(current, force=False):
    if not force and _cache["data"] and time.time() - _cache["at"] < 6 * 3600:
        d = dict(_cache["data"])
    else:
        rel = _get_json(f"{API_BASE}/repos/{repo()}/releases/latest")
        assets = {a["name"]: a for a in rel.get("assets", [])}
        name = asset_name()
        a = assets.get(name) if name else None
        sums = assets.get("SHA256SUMS.txt")
        d = {
            "latest": rel.get("tag_name", "").lstrip("vV"),
            "notes": rel.get("body") or "",
            "published": (rel.get("published_at") or "")[:10],
            "page_url": rel.get("html_url", ""),
            "asset_name": name,
            "asset_url": a["browser_download_url"] if a else "",
            "asset_size": a["size"] if a else 0,
            "sums_url": sums["browser_download_url"] if sums else "",
        }
        _cache.update(at=time.time(), data=dict(d))
    ok, why = can_auto_update()
    d.update(current=current,
             has_update=vtuple(d["latest"]) > vtuple(current),
             can_auto=ok and bool(d["asset_url"]) and bool(d["sums_url"]),
             auto_reason=why if not ok else ("" if d["sums_url"] else "이 릴리스에는 검증 파일이 없어 자동 설치를 할 수 없습니다."))
    return d


# ---------------------------------------------------------------- 자동 업데이트
def _download(url, dest, progress=True):
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        if progress:
            STATE.update(total=total, done=0)
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            if progress:
                STATE["done"] += len(chunk)


def _sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def start_update(current, shutdown_server):
    """백그라운드에서 내려받기 → 검증 → 교체 → 새 버전 실행 → 현재 프로그램 종료."""
    if STATE["state"] in ("downloading", "installing", "restarting"):
        return
    STATE.update(state="downloading", done=0, total=0, error=None)

    def run():
        tmp = None
        try:
            info = check(current, force=True)
            if not info["has_update"]:
                raise RuntimeError("이미 최신 버전입니다.")
            if not info["can_auto"]:
                raise RuntimeError(info["auto_reason"] or "자동 업데이트를 할 수 없습니다.")
            target = install_target()
            tmp = Path(tempfile.mkdtemp(prefix=".sdc_update_", dir=str(target.parent)))
            zpath = tmp / info["asset_name"]
            _download(info["asset_url"], zpath)

            STATE["state"] = "installing"
            sums = tmp / "SHA256SUMS.txt"
            _download(info["sums_url"], sums, progress=False)
            expected = None
            for line in sums.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1].lstrip("*") == info["asset_name"]:
                    expected = parts[0].lower()
            if not expected or _sha256(zpath) != expected:
                raise RuntimeError("내려받은 파일 검증에 실패했습니다. 잠시 후 다시 시도하세요.")

            ext = tmp / "x"
            ext.mkdir()
            if sys.platform == "darwin":
                # .app 안의 실행 권한·링크를 지키려면 ditto로 풀어야 한다
                subprocess.run(["ditto", "-x", "-k", str(zpath), str(ext)], check=True)
                new = ext / "SameDayCalendar.app"
            else:
                with zipfile.ZipFile(zpath) as z:
                    z.extractall(ext)
                found = list(ext.rglob("SameDayCalendar.exe" if sys.platform == "win32" else "SameDayCalendar"))
                new = found[0] if found else ext / "missing"
            if not new.exists():
                raise RuntimeError("내려받은 파일에서 프로그램을 찾지 못했습니다.")

            old = old_path(target)
            if old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
            elif old.exists():
                old.unlink()
            os.replace(target, old)              # 실행 중인 파일은 이름만 바꾼다
            try:
                shutil.move(str(new), str(target))
            except Exception:
                os.replace(old, target)          # 실패하면 원래대로 되돌린다
                raise
            if sys.platform == "darwin":
                subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(target)],
                               capture_output=True)

            # 실행 파일 묶음(PyInstaller)이 남긴 내부 환경변수를 지워야 새 버전이 '처음 실행'으로 시작된다.
            # 지우지 않으면 새 프로그램이 이전 버전의 압축 해제 폴더를 그대로 써 버린다.
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith("_PYI_") and k not in ("_MEIPASS2", "_MEIPASS")}
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"

            STATE["state"] = "restarting"
            time.sleep(0.8)                      # 화면이 '다시 시작 중'을 받아 갈 시간
            shutdown_server()                    # 같은 주소(포트)를 새 버전이 쓰도록 비운다
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-n", str(target), "--args", "--after-update"], env=env)
            elif sys.platform == "win32":
                flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                subprocess.Popen([str(target), "--after-update"], creationflags=flags,
                                 close_fds=True, cwd=str(target.parent), env=env)
            else:
                os.chmod(target, 0o755)
                subprocess.Popen([str(target), "--after-update"], start_new_session=True,
                                 close_fds=True, cwd=str(target.parent), env=env)
            time.sleep(0.5)
            os._exit(0)
        except Exception as e:
            STATE.update(state="error", error=str(e))
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)

    threading.Thread(target=run, daemon=True).start()
