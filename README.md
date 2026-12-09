# FlowDesk

한국 표준시 기준으로 KIS 국내주식 자동매매와 유튜브 콘텐츠 제작·공개 예약을 관리하는 개인용 대시보드입니다.

## Windows 설치와 업데이트

Windows 10/11 x64에서 `FlowDesk-Setup-<버전>-x64.exe`를 실행합니다. 사용자 계정에 설치되며 시작 메뉴나 바탕 화면의 **FlowDesk**에서 열 수 있습니다. Python, FFmpeg, 한글 글꼴, 쇼츠용 오프라인 한국어 음성 모델은 설치 파일에 포함됩니다.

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

## 한국투자증권 국내주식 자동매매

1. KIS Developers에서 사용할 실계좌 또는 증권사 모의 계좌의 앱 키를 발급받습니다. 두 계좌의 키는 각각 등록할 수 있습니다. [KIS Developers](https://apiportal.koreainvestment.com/)
2. 설치한 FlowDesk의 **주식 자동화 → 계좌 연결**에서 계좌 모드, 계좌번호 앞 8자리, 상품코드 2자리와 앱 키를 입력합니다. 앱이 해당 계좌의 잔고 조회 권한을 확인합니다.
3. 사용할 계좌 모드와 종목 코드, 주문당 최대 금액, 단기·장기 이동평균을 저장하고 **자동매매 시작**에서 주문 대상을 확인합니다. 초기 상태의 자동매매는 중지되어 있습니다.

국내 KRX 정규장 연속 거래 시간인 평일 오전 9시부터 오후 3시 20분 전까지 최근 체결을 5초 간격으로 조회합니다. 확정된 1분봉의 단기 이동평균이 장기 평균보다 높을 때 지정가로 매수하고, 단기 평균이 장기 평균 이하가 되면 전략에서 체결한 보유분을 지정가로 매도합니다. 지정가에 수량을 곱한 금액은 설정한 주문 한도 이내입니다. 앱이 켜져 있어야 시세 조회와 신규 주문이 이어집니다.

**신규 주문 중지**를 누르면 신규 주문을 막습니다. 접수한 주문의 미체결분 취소는 증권사에서 관리합니다. 주문 응답을 확인할 수 없으면 자동매매를 멈춥니다. **미확인 주문 확인**에서 KIS 주문 내역으로 접수 여부를 확인할 수 있습니다.

## 주식 모의매매

기본 화면은 가상의 샘플 종가를 사용합니다. **주식 자동화 → 종가 가져오기**에서 원화 종가가 들어 있는 UTF-8 CSV를 불러올 수 있습니다. 같은 종목으로 다시 가져오면 저장된 종가가 교체됩니다.

```csv
date,close
2026-11-02,68000
2026-11-03,68700
```

저장한 종가를 사용해 전략을 계산합니다. 이전 거래일까지의 단기 이동평균이 장기 이동평균보다 높고 보유 주식이 없으면 지정 비중으로 그날 종가에 모의 매수합니다. 단기 평균이 장기 평균 이하가 되면 보유 수량을 그날 종가에 모의 매도합니다. 종가는 장기 이동평균 기간보다 많아야 거래를 계산할 수 있습니다. 수수료와 세금은 계산에 포함하지 않습니다.

## 유튜브 스튜디오

**초안 만들기**에서 주제, 화면 비율, 선택적으로 핵심 내용을 입력합니다. **MP4 만들기**로 9:16 쇼츠 또는 16:9 자막 영상을 생성한 뒤 화면에서 재생하거나 다운로드할 수 있습니다. 업로드를 시작하지 않은 쇼츠는 영상 상세 화면에서 **다시 제작**할 수 있습니다.

**설정**에서 두 작업의 예약 시간과 활성화 여부를 지정합니다. 유튜브 예약에 **초안 생성 후 MP4 만들기**를 켜면 영상 생성까지 진행합니다. 예약은 서버가 켜져 있을 때 한국 표준시 기준 하루 한 번 실행됩니다. 같은 날 재시작하면 지나간 예약을 처리합니다.

### 하루 두 편 트렌드 쇼츠

Windows 앱의 **유튜브 스튜디오 → 쇼츠 자동화**에서 채널을 연결한 뒤 **하루 쇼츠 두 편 자동 예약**을 켭니다. 공개 시간의 기본값은 한국 표준시 **12:00과 19:00**입니다. 공개 시간 두 개와 아동용 콘텐츠 여부를 확인한 뒤 저장하세요. 이 모드를 켜면 주제 목록을 사용하던 기존 일일 자동 예약이 꺼집니다. 이미 YouTube에 등록된 예약은 YouTube Studio에서 관리합니다.

FlowDesk는 최근 7일 YouTube에서 게임·밈·편집 챌린지에 범위를 제한해 검색합니다. 정치·종교·도박·성인·폭력 관련 키워드를 검색에서 제외하고, 영상 제목·설명·태그를 다시 검사합니다. 통과한 소재는 제목과 카테고리를 바탕으로 장면별 예시를 구성하고 출처 링크를 달아, 움직이는 그래픽과 자막을 곁들인 1080×1920, 30fps 쇼츠로 제작합니다. Windows 설치본에서는 한국어 내레이션과 자체 배경음이 들어갑니다. 같은 출처 영상이나 같은 제목은 재사용하지 않습니다. [YouTube 검색 API](https://developers.google.com/youtube/v3/docs/search/list)

포함된 한국어 음성 모델 사용 및 재배포에는 OpenRAIL-M 모델 라이선스 제5항과 부록 A가 적용됩니다. 라이선스 전문은 설치 폴더의 `resources/backend/tools/voice/Supertonic-3-Model-LICENSE`에 있습니다. [Supertonic 3 모델 라이선스](https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE)

앱이 켜져 있는 동안 앞으로 24시간의 공개를 준비합니다. 오늘 공개 시간을 놓쳤다면 당일 예약이 가능한 남은 시간으로 옮겨 배정합니다. 조건을 통과한 소재가 부족하면 다음 검색에서 다시 확인합니다. YouTube에 업로드가 끝나 **공개 예약 완료**가 표시된 영상은 FlowDesk를 닫아도 YouTube에서 공개됩니다.

**쇼츠 명령창**에서 `트렌드 찾기`, `게임 쇼츠 만들기`, `밈 쇼츠 만들기`, `트렌드 쇼츠 만들기`, `쇼츠 두 편 만들기`, `오늘 두 편 예약`, `예약 현황`, `자동화 일시정지`를 사용할 수 있습니다. **만들기** 명령은 앱에 MP4를 준비합니다. **오늘 두 편 예약**은 하루 두 편 자동 예약을 켠 채널에서 실행할 수 있습니다.

## YouTube 채널 연결과 예약 업로드

1. Google Cloud 프로젝트에서 YouTube Data API v3를 사용 설정하고 OAuth 클라이언트 유형을 **데스크톱 앱**으로 만듭니다. OAuth 동의 화면이 테스트 상태라면 사용하는 Google 계정을 테스트 사용자에 포함합니다. [Google 데스크톱 앱 OAuth](https://developers.google.com/identity/protocols/oauth2/native-app)
2. **유튜브 스튜디오 → 채널 연결**에 OAuth 클라이언트 ID와 보안 비밀번호를 입력합니다. **Google에서 계속**으로 열리는 브라우저에서 게시할 채널의 권한을 승인합니다. Windows에서는 연결 정보를 현재 Windows 사용자 계정으로 암호화해 저장합니다.
3. 제작한 영상은 상세 화면의 **예약 업로드**에서 한국 표준시 공개 시간을 정할 수 있습니다. 반복 작업은 **설정 → 유튜브 제작 예약**에서 자동 공개 예약을 켜고 제작 시간, 공개 시간, 아동용 콘텐츠 여부, 주제 목록을 지정합니다. 매일 제작 시간에 목록 첫 주제로 자막 MP4를 만들고, 해당 시간 이후에 잡을 수 있는 공개 시간에 예약합니다.

영상 업로드가 끝날 때까지 FlowDesk를 실행해 두세요. YouTube에 등록된 공개 예약은 FlowDesk를 종료한 뒤에도 실행됩니다. 실제 공개는 채널의 업로드 권한, 프로젝트의 YouTube API 정책과 할당량을 따릅니다. [YouTube 예약 공개 규격](https://developers.google.com/youtube/v3/docs/videos#status.publishAt)

기존 환경 변수 인증으로는 수동 비공개 업로드를 계속 사용할 수 있습니다.

- `YOUTUBE_CLIENT_ID`
- `YOUTUBE_CLIENT_SECRET`
- `YOUTUBE_REFRESH_TOKEN`

계좌와 채널 연결은 데스크톱 앱이나 같은 컴퓨터의 로컬 브라우저에서 설정합니다. Codex Cloud 미리보기에서는 모의 계산과 영상 제작을 사용할 수 있습니다.

## 사용한 자산

- 로컬 글꼴 [Pretendard](https://github.com/orioncactus/pretendard)와 [Remix Icon](https://github.com/Remix-Design/RemixIcon)의 라이선스는 `web/assets/`에 있습니다.
- 대기열 사진은 [Unsplash](https://unsplash.com/license)의 [주식](https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3), [스튜디오](https://images.unsplash.com/photo-1499750310107-5fef28a66643), [업무](https://images.unsplash.com/photo-1460925895917-afdab827c52f) 사진입니다.
