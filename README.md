# 같은 날 캘린더 (SameDayCalendar)

구글 캘린더를 읽어서, 고른 날짜와 같은 월·일에 지난 몇 년 동안 어떤 일정이 있었는지 한 화면에 보여주는 PC 프로그램입니다.

- Windows(.exe), Mac(.app, Apple Silicon/Intel)용 실행 파일로 만듭니다.
- 구글 캘린더는 **읽기 전용**(`calendar.readonly`) 권한만 씁니다. 일정을 만들거나 고치는 기능이 없습니다.
- 조회 기간(최근 2~20년), 표시할 캘린더, 캘린더별 글자색, 제외할 일정(생일·음력 표기·특정 단어)은 사용자가 정합니다.
- 화면: 하루 보기(연도별 카드), 월별 표(날짜 × 연도), 엑셀로 저장

사용자용 설명은 [docs/사용설명서.txt](docs/사용설명서.txt)에 있습니다. 이 문서는 **배포하는 사람(관리자)** 이 처음 한 번 할 설정입니다.

---

## 처음 한 번 할 일 (배포 담당자)

전체 순서: ① 구글 연동 파일 만들기 → ② GitHub에 등록 → ③ 실행 파일 받기 → ④ 동료에게 전달

### ① 구글 연동 파일(client_secret.json) 만들기 — 약 10분

1. <https://console.cloud.google.com> 에 구글 계정으로 로그인합니다.
2. 위쪽 프로젝트 선택 → **새 프로젝트** → 이름 `SameDayCalendar` → 만들기.
3. 왼쪽 메뉴 **API 및 서비스 → 라이브러리** → `Google Calendar API` 검색 → **사용**.
4. 왼쪽 메뉴 **Google 인증 플랫폼(Google Auth Platform)** → **시작하기**
   - 앱 이름: `같은 날 캘린더` (동료가 로그인할 때 보이는 이름)
   - 사용자 지원 이메일: 본인 메일
   - 대상(Audience): **외부(External)**
   - 연락처 정보: 본인 메일 → 동의 → **만들기**
5. **대상(Audience)** 메뉴 → 게시 상태에서 **앱 게시(Publish app)** → 확인.
   - "테스트" 상태로 두면 동료들의 로그인이 **7일마다 풀립니다.** 반드시 게시하세요.
   - 구글 심사는 받지 않아도 됩니다. 대신 로그인할 때 "확인하지 않은 앱" 경고가 나오고, 사용자는 최대 100명까지입니다.
6. **데이터 액세스(Data Access)** 메뉴 → **범위 추가 또는 삭제** → `.../auth/calendar.readonly` 체크 → 업데이트 → 저장.
7. **클라이언트(Clients)** 메뉴 → **클라이언트 만들기**
   - 애플리케이션 유형: **데스크톱 앱**, 이름: `SameDayCalendar Desktop` → 만들기
   - 만들어진 창에서 **JSON 다운로드** → 받은 파일이 `client_secret_....json` 입니다.

> 이 파일은 프로그램 안에 들어가 동료들도 쓰게 됩니다. 구글은 데스크톱 앱의 이 파일을 비밀 정보로 취급하지 않지만, 공개 게시판 등에 올리지는 마세요.

### ② GitHub에 등록 — 약 5분

1. <https://github.com> 가입(이미 있으면 생략) → 오른쪽 위 **+ → New repository**
   - 이름: `sameday-calendar`, **Private** 선택, 나머지는 비워 둔 채 **Create repository**.
2. 만든 저장소 → **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `GOOGLE_CLIENT_SECRET_JSON`
   - Secret: ①에서 받은 JSON 파일을 메모장으로 열어 **내용 전체**를 붙여 넣기 → Add secret
3. claude.ai **설정 → 커넥터**에서 **GitHub**를 연결하고 이 저장소 접근을 허용한 뒤, Claude에게 저장소 이름을 알려 주세요. 코드를 올리고 첫 빌드를 시작해 드립니다.
   - 직접 올리려면: 저장소 첫 화면의 **uploading an existing file**에 이 폴더의 파일을 모두 끌어다 놓고 Commit. (`.github` 폴더는 숨김 폴더라 빠지기 쉬우니 꼭 함께 올리세요.)

### ③ 실행 파일 받기

- 코드가 올라간 뒤 **Releases** 페이지(저장소 오른쪽)에 아래 파일이 10분쯤 뒤 생깁니다.
  - `SameDayCalendar-Windows.zip`
  - `SameDayCalendar-Mac-AppleSilicon.zip` (M1~M4 Mac)
  - `SameDayCalendar-Mac-Intel.zip`
  - `SameDayCalendar-UserGuide-KR.txt` (사용설명서)
- 진행 상황은 **Actions** 탭에서 볼 수 있습니다. main 브랜치에 코드가 올라갈 때마다 다시 빌드되고, `VERSION` 파일의 번호(예: `1.0.0`)로 릴리스가 게시됩니다. 새 버전을 낼 때는 이 번호를 `1.0.1`처럼 올리세요. 번호를 그대로 두면 같은 릴리스의 파일이 새 빌드로 교체됩니다.

### 자동 업데이트 (v1.0.4부터)

- 프로그램의 [업데이트] 버튼이 이 저장소의 최신 릴리스를 확인합니다. **저장소가 공개(Public)여야** 로그인 없이 확인·다운로드할 수 있습니다.
- 릴리스에는 `SHA256SUMS.txt`(검증용 체크섬)가 함께 올라가며, 프로그램은 내려받은 파일이 이 값과 다르면 설치하지 않습니다.
- 업데이트 창의 "바뀐 내용"은 릴리스 설명(= 그 버전의 커밋 메시지)입니다.
- 새 버전 배포 = `VERSION` 번호 올리기 → main에 올리기. 사용자는 [업데이트] 버튼만 누르면 됩니다.

### ④ 동료에게 전달

- 저장소가 공개이면 동료에게 Releases 링크(https://github.com/warmfeel/sameday-calendar/releases/latest)만 보내면 됩니다. 비공개라면 zip을 구글 드라이브·메신저로 전달하세요.
- 서명(인증서) 없는 프로그램이라 처음 실행할 때 Windows "PC 보호", Mac "열 수 없음" 경고가 나옵니다. 넘어가는 방법은 사용설명서 1장에 있습니다.
- 회사 구글 워크스페이스 계정은 관리자가 외부 앱을 막아 둔 경우 연결되지 않습니다. 이때는 IT 담당자에게 허용을 요청해야 합니다.

---

## 폴더 구성

| 경로 | 내용 |
| --- | --- |
| `app/main.py` | 실행 시작점. PC 안에서만 접속되는 서버를 켜고 브라우저를 엽니다 |
| `app/server.py` | 화면용 데이터 API, 설정 저장, 엑셀 내보내기 |
| `app/gcal.py` | 구글 로그인(읽기 전용), 일정 받기, PC 캐시, 제외 규칙 |
| `app/updater.py` | 새 버전 확인, 내려받기·검증·교체·재시작(자동 업데이트) |
| `app/static/index.html` | 프로그램 화면 |
| `build.py` | 실행 파일 만들기(PyInstaller) |
| `.github/workflows/build.yml` | GitHub 자동 빌드 설정 (Windows, Mac Apple Silicon, Mac Intel) |
| `docs/사용설명서.txt` | 최종 사용자용 설명서 |

## 직접 실행해 보기 (개발자용)

```bash
pip install -r requirements.txt
# app/client_secret.json 을 두고
python app/main.py
```

저장 위치: Windows `%APPDATA%\SameDayCalendar`, Mac `~/Library/Application Support/SameDayCalendar` (로그인 토큰·설정·일정 사본).
