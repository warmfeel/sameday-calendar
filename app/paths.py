"""파일 위치 관리: 프로그램 리소스, 사용자 데이터(로그인 토큰·설정·캐시) 폴더."""
import os
import sys
from pathlib import Path

APP_DIR_NAME = "SameDayCalendar"


def resource_dir() -> Path:
    """프로그램에 함께 묶인 파일(화면 HTML, 배포용 client_secret.json)이 있는 폴더."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def exe_dir() -> Path:
    """실행 파일이 놓인 폴더 (Mac .app이면 .app 바깥 폴더)."""
    if getattr(sys, "frozen", False):
        p = Path(sys.executable).resolve().parent
        # Mac: SameDayCalendar.app/Contents/MacOS/SameDayCalendar -> .app 바깥
        for parent in [p] + list(p.parents):
            if parent.suffix == ".app":
                return parent.parent
        return p
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """사용자별 데이터 폴더. 로그인 정보, 설정, 캐시가 저장된다."""
    override = os.environ.get("SAMEDAY_DATA_DIR")
    if override:
        d = Path(override)
    elif sys.platform == "win32":
        d = Path(os.environ.get("APPDATA", Path.home())) / APP_DIR_NAME
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    else:
        d = Path.home() / ".samedaycalendar"
    d.mkdir(parents=True, exist_ok=True)
    (d / "cache").mkdir(exist_ok=True)
    return d


def client_secret_path():
    """구글 OAuth 클라이언트 파일 찾기. 우선순위: 데이터 폴더 > 실행파일 옆 > 프로그램 내장."""
    for cand in (data_dir() / "client_secret.json",
                 exe_dir() / "client_secret.json",
                 resource_dir() / "client_secret.json"):
        if cand.is_file():
            return cand
    return None
