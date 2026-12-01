"""같은 날 캘린더 - 실행 시작점.

더블클릭하면 PC 안에서만 접속되는 작은 서버를 켜고 기본 브라우저로 화면을 연다.
이미 실행 중이면 새로 켜지 않고 기존 화면만 다시 연다.
"""
import json
import sys
import threading
import time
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
    after_update = "--after-update" in sys.argv
    try:
        import updater
        threading.Thread(target=updater.cleanup_old, daemon=True).start()
    except Exception:
        pass
    if after_update:
        time.sleep(1.5)   # 이전 버전이 완전히 종료될 시간
    if already_running(PREFERRED_PORT):
        if not no_browser:
            webbrowser.open(f"http://127.0.0.1:{PREFERRED_PORT}/")
        return
    httpd = None
    for _ in range(10 if after_update else 1):   # 업데이트 직후엔 이전 버전이 포트를 놓을 때까지 잠시 재시도
        try:
            httpd = server.make_server(PREFERRED_PORT)
            break
        except OSError:
            time.sleep(1)
    if httpd is None:  # 다른 프로그램이 포트를 쓰고 있으면 빈 포트 사용
        httpd = server.make_server(0)
    server.HTTPD = httpd
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    print(f"같은 날 캘린더 실행 중: {url}")
    threading.Thread(target=server.watchdog, daemon=True).start()
    if after_update:
        # 업데이트 전에 열어 둔 화면이 있으면 그 화면이 알아서 새로고침한다. 8초 안에 접속이 없으면 새로 연다.
        started = time.time()
        server.STATE["last_ping"] = 0

        def maybe_open():
            if server.STATE["last_ping"] < started:
                webbrowser.open(url)
            server.STATE["last_ping"] = max(server.STATE["last_ping"], time.time())
        threading.Timer(8, maybe_open).start()
    elif not no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    # 업데이트 중이면 서버만 닫힌 것이다. 업데이트 스레드가 새 버전을 실행하고 종료할 때까지 기다린다.
    import updater
    deadline = time.time() + 120
    while updater.STATE["state"] in ("installing", "restarting") and time.time() < deadline:
        time.sleep(0.2)


if __name__ == "__main__":
    main()
