# FlowDesk

한국 표준시 기준으로 주식 모의매매와 유튜브 콘텐츠 제작을 예약하는 개인용 대시보드입니다.

## Windows 설치와 업데이트

Windows 10/11 x64에서 `FlowDesk-Setup-<버전>-x64.exe`를 실행합니다. 사용자 계정에 설치되며 시작 메뉴나 바탕 화면의 **FlowDesk**에서 열 수 있습니다. Python, FFmpeg, 영상용 한글 글꼴은 설치 파일에 포함됩니다.

설치된 앱은 시작할 때와 실행 중 4시간마다 [GitHub Releases](https://github.com/ericalapiestral-hash/flowdesk/releases)의 안정 버전을 확인합니다. 새 버전의 설치 파일을 다운로드해 SHA-512를 검사하고 앱을 닫을 때 설치합니다. **설정 → 프로그램 업데이트**에서 바로 확인하거나 다운로드가 끝난 버전을 재시작해 설치할 수도 있습니다.

데스크톱 앱의 데이터는 `%APPDATA%\FlowDesk\data`에 저장됩니다. 재설치와 업데이트에도 이 경로를 사용합니다. 현재 설치 파일에는 Windows 코드 서명 인증서가 적용되어 있지 않습니다.

## Windows 배포 빌드

Node.js 24와 Python 3.11 이상을 사용합니다. Windows에서 아래 명령을 실행하면 `dist/`에 설치 파일, 블록맵, `latest.yml`이 생성됩니다.

```sh
npm ci
python packaging/stage_backend.py
npm run pack:win
python packaging/verify_release.py
```

GitHub Actions는 `main`에서 설치 파일을 빌드하고 Windows에서 실제 설치, 대시보드 표시, MP4 생성을 확인합니다. `package.json`의 버전과 일치하는 `vX.Y.Z` 태그를 푸시하면 검증된 설치 파일과 업데이트 메타데이터를 같은 릴리스에 게시합니다. 배포 저장소를 바꾸면 `package.json`의 `repository`와 `build.publish`도 바꾸고 새로 빌드합니다.

## 실행

Python 3.10 이상, FFmpeg와 한국어 영상 글꼴이 필요합니다. Debian 계열에서는 `fonts-noto-cjk`를 설치하면 기본 영상 글꼴을 사용할 수 있습니다. 다른 환경에서는 `FLOWDESK_VIDEO_FONT`에 한국어를 지원하는 TTF 또는 OTF 파일의 절대 경로를 지정하세요.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 app.py
```

로컬 브라우저에서 `http://127.0.0.1:3000/`을 엽니다. Codex Cloud의 개인 미리보기에서 사용하려면 `python3 app.py --host 0.0.0.0 --port 3000`으로 실행하세요. 앱의 상태와 생성한 영상은 기본적으로 `data/`에 저장됩니다. 별도 작업 공간은 `--data`로 지정할 수 있습니다.

## 주식 모의매매

기본 화면은 가상의 샘플 종가를 사용합니다. **주식 자동화 → 종가 가져오기**에서 원화 종가가 들어 있는 UTF-8 CSV를 불러올 수 있습니다. 같은 종목으로 다시 가져오면 저장된 종가가 교체됩니다.

```csv
date,close
2026-11-02,68000
2026-11-03,68700
```

저장한 종가를 사용해 전략을 계산합니다. 이전 거래일까지의 단기 이동평균이 장기 이동평균보다 높고 보유 주식이 없으면 지정 비중으로 그날 종가에 모의 매수합니다. 단기 평균이 장기 평균 이하가 되면 보유 수량을 그날 종가에 모의 매도합니다. 종가는 장기 이동평균 기간보다 많아야 거래를 계산할 수 있습니다. 수수료와 세금은 계산에 포함하지 않습니다.

## 유튜브 스튜디오

**초안 만들기**에서 주제, 화면 비율, 선택적으로 핵심 내용을 입력합니다. 기본 템플릿으로 장면별 자막과 영상 설명을 만들고, **MP4 만들기**로 9:16 또는 16:9 자막 영상을 생성할 수 있습니다. 결과에는 오디오 트랙이 없으며 화면에서 재생하거나 다운로드할 수 있습니다.

**설정**에서 두 작업의 예약 시간과 활성화 여부를 지정합니다. 유튜브 예약에 **초안 생성 후 MP4 만들기**를 켜면 영상 생성까지 진행합니다. 예약은 서버가 켜져 있을 때 한국 표준시 기준 하루 한 번 실행됩니다. 같은 날 재시작하면 지나간 예약을 처리합니다.

## YouTube 비공개 업로드

Google Cloud 프로젝트에 YouTube Data API v3를 사용 설정하고 OAuth 클라이언트를 준비합니다. 업로드하려는 채널로 `https://www.googleapis.com/auth/youtube.upload` 범위의 오프라인 동의를 받아 갱신 토큰을 확보합니다. 비밀 값은 실행 환경에만 설정합니다.

- `YOUTUBE_CLIENT_ID`
- `YOUTUBE_CLIENT_SECRET`
- `YOUTUBE_REFRESH_TOKEN`

서버를 재시작한 뒤 완성한 영상의 상세 화면에서 **비공개 업로드**를 선택합니다. 아동용 콘텐츠 여부를 선택하고 전송을 누르면 인증된 채널에 비공개 영상으로 전송됩니다. 자격 증명이 없으면 기본 상태에서 초안 생성과 MP4 다운로드를 사용할 수 있습니다.

이 앱은 개인용 로컬 환경이나 인증된 Cloud 미리보기에서 쓰도록 구성됐습니다. 앱 자체의 사용자 인증은 포함돼 있지 않습니다.

## 사용한 자산

- 로컬 글꼴 [Pretendard](https://github.com/orioncactus/pretendard)와 [Remix Icon](https://github.com/Remix-Design/RemixIcon)의 라이선스는 `web/assets/`에 있습니다.
- 대기열 사진은 [Unsplash](https://unsplash.com/license)의 [주식](https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3), [스튜디오](https://images.unsplash.com/photo-1499750310107-5fef28a66643), [업무](https://images.unsplash.com/photo-1460925895917-afdab827c52f) 사진입니다.
