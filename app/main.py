"""같은 날 캘린더 - 실행 시작점.

더블클릭하면 PC 안에서만 접속되는 작은 서버를 켜고 기본 브라우저로 화면을 연다.
이미 실행 중이면 새로 켜지 않고 기존 화면만 다시 연다.
"""
import json
import sys
import threading
import urllib.request
import webbrowser

import server

PREFERRED_PORT = 47811


def already_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.loads(r.read()).get("app") == server.APP_ID
    except Exception:
        return False


def main():
    no_browser = "--no-browser" in sys.argv
    if already_running(PREFERRED_PORT):
        if not no_browser:
            webbrowser.open(f"http://127.0.0.1:{PREFERRED_PORT}/")
        return
    try:
        httpd = server.make_server(PREFERRED_PORT)
    except OSError:  # 다른 프로그램이 포트를 쓰고 있으면 빈 포트 사용
        httpd = server.make_server(0)
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    print(f"같은 날 캘린더 실행 중: {url}")
    threading.Thread(target=server.watchdog, daemon=True).start()
    if not no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
