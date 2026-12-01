"""실행 파일 만들기 (Windows .exe / Mac .app).

GitHub Actions가 자동으로 실행하지만, PC에서 직접 돌려도 된다:
    pip install -r requirements.txt pyinstaller pillow
    python build.py

구글 연동 파일은 다음 중 하나로 넣는다.
  1) 환경변수 GOOGLE_CLIENT_SECRET_JSON 에 파일 내용 전체 (GitHub Actions 시크릿)
  2) app/client_secret.json 파일을 직접 둠
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent
APP = ROOT / "app"
NAME = "SameDayCalendar"
SEP = os.pathsep


def main():
    secret = os.environ.get("GOOGLE_CLIENT_SECRET_JSON", "").strip()
    secret_file = APP / "client_secret.json"
    if secret:
        secret_file.write_text(secret, encoding="utf-8")
    has_secret = secret_file.exists()
    print("구글 연동 파일 포함:", "예" if has_secret else "아니오 (실행 시 직접 넣어야 함)")

    # 업데이트 확인에 쓸 GitHub 저장소 (GitHub Actions에서는 자동으로 채워짐)
    import json
    repo = os.environ.get("GITHUB_REPOSITORY", "warmfeel/sameday-calendar")
    (APP / "build_info.json").write_text(json.dumps({"repo": repo}), encoding="utf-8")

    args = [str(APP / "main.py"), "--noconfirm", "--clean", "--windowed",
            "--name", NAME, "--paths", str(APP),
            "--add-data", f"{APP / 'static'}{SEP}static",
            "--add-data", f"{ROOT / 'VERSION'}{SEP}.",
            "--add-data", f"{APP / 'build_info.json'}{SEP}.",
            "--icon", str(ROOT / "assets" / "icon.png")]
    if has_secret:
        args += ["--add-data", f"{secret_file}{SEP}."]
    if sys.platform == "darwin":
        args += ["--onedir", "--osx-bundle-identifier", "com.samedaycalendar.app"]
    else:
        args += ["--onefile"]
    PyInstaller.__main__.run(args)

    dist = ROOT / "dist"
    out = ROOT / "release"
    out.mkdir(exist_ok=True)
    if sys.platform == "win32":
        zip_name = f"{NAME}-Windows"
        stage = dist / zip_name
        stage.mkdir(exist_ok=True)
        shutil.copy(dist / f"{NAME}.exe", stage / f"{NAME}.exe")
        shutil.copy(ROOT / "docs" / "사용설명서.txt", stage / "사용설명서.txt")
        shutil.make_archive(str(out / zip_name), "zip", dist, zip_name)
    elif sys.platform == "darwin":
        arch = "AppleSilicon" if platform.machine() == "arm64" else "Intel"
        zip_name = f"{NAME}-Mac-{arch}.zip"
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                        str(dist / f"{NAME}.app"), str(out / zip_name)], check=True)
    else:
        shutil.make_archive(str(out / f"{NAME}-Linux"), "zip", dist, NAME)
    print("완료:", list(out.iterdir()))


if __name__ == "__main__":
    main()
