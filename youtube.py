import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib import error, parse, request

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPES = ("https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly")


def client_credentials(payload):
    client_id, client_secret = payload.get("clientId"), payload.get("clientSecret")
    if not isinstance(client_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{4,128}\.apps\.googleusercontent\.com", client_id):
        raise ValueError("Google 데스크톱 앱 OAuth 클라이언트 ID를 확인하세요.")
    if not isinstance(client_secret, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", client_secret):
        raise ValueError("Google 데스크톱 앱 OAuth 클라이언트 보안 비밀번호를 확인하세요.")
    return {"client_id": client_id, "client_secret": client_secret}


def request_json(url, *, fields=None, token=None, timeout=20):
    data = parse.urlencode(fields).encode() if fields is not None else None
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    req = request.Request(url, data=data, headers=headers)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:
        suffix = f" (HTTP {exc.code})" if isinstance(exc, error.HTTPError) else ""
        raise RuntimeError(f"Google에서 요청을 처리하지 못했습니다.{suffix}") from None


def channel_for(token):
    params = parse.urlencode({"part": "snippet", "mine": "true", "maxResults": 2})
    try:
        channels = request_json(f"{API}/channels?{params}", token=token)["items"]
        if len(channels) == 1:
            channel = channels[0]
            if re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel["id"]):
                return {"id": channel["id"], "title": channel["snippet"]["title"],
                        "handle": channel["snippet"].get("customUrl", "")}
    except (KeyError, TypeError):
        pass
    raise RuntimeError("연결할 YouTube 채널 하나를 선택해 주세요.")


def legacy_credentials():
    values = {key: os.getenv(f"YOUTUBE_{key.upper()}") for key in ("client_id", "client_secret", "refresh_token")}
    return values if all(values.values()) else None


class YoutubeConnection:
    def __init__(self, store):
        self.store = store
        self.lock = threading.RLock()
        self.pending = None
        self.error = ""

    def public_state(self):
        with self.lock:
            credentials = self.store.get("youtube")
            return {"channel": credentials["channel"] if credentials else None,
                    "pending": self.pending is not None, "error": self.error}

    def disconnect(self):
        with self.lock:
            self.pending = None
            self.error = ""
            self.store.set("youtube", None)

    def begin(self, payload):
        client = client_credentials(payload)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        with self.lock:
            self.pending = state
            self.error = ""
        connection = self

        class Callback(BaseHTTPRequestHandler):
            timeout = 15

            def log_message(self, *args):
                pass

            def do_GET(self):
                parsed = parse.urlsplit(self.path)
                query = parse.parse_qs(parsed.query)
                received = query.get("state", [""])[0]
                if parsed.path != "/flowdesk/oauth" or not hmac.compare_digest(received.encode(), state.encode()):
                    self.send_error(400)
                    return
                message = connection.complete(state, client, verifier, callback, query.get("code", [""])[0])
                content = message.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

        try:
            with self.lock:
                server = HTTPServer(("127.0.0.1", 0), Callback)
                callback = f"http://127.0.0.1:{server.server_port}/flowdesk/oauth"
        except OSError:
            with self.lock:
                if self.pending == state:
                    self.pending = None
            raise ValueError("Google 인증을 받을 로컬 포트를 열 수 없습니다.") from None

        def wait_for_browser():
            import time
            deadline = time.monotonic() + 300
            server.timeout = 1
            try:
                while time.monotonic() < deadline:
                    with self.lock:
                        if self.pending != state:
                            return
                    server.handle_request()
            finally:
                server.server_close()
                with self.lock:
                    if self.pending == state:
                        self.pending = None
                        self.error = "인증 시간이 지났습니다. 다시 연결해 주세요."

        threading.Thread(target=wait_for_browser, daemon=True).start()
        query = parse.urlencode({
            "client_id": client["client_id"], "redirect_uri": callback, "response_type": "code",
            "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "select_account consent",
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        })
        return f"{AUTH}?{query}"

    def complete(self, state, client, verifier, callback, code):
        with self.lock:
            if self.pending != state:
                return "이미 종료된 연결입니다. FlowDesk로 돌아가 주세요."
        try:
            if not code:
                raise RuntimeError("Google 연결이 취소됐습니다.")
            credentials = request_json(TOKEN, fields={
                **client, "code": code, "grant_type": "authorization_code",
                "code_verifier": verifier, "redirect_uri": callback,
            })
            if not credentials.get("refresh_token"):
                raise RuntimeError("Google 동의 화면에서 채널 권한을 확인하고 다시 연결해 주세요.")
            channel = channel_for(credentials["access_token"])
            with self.lock:
                if self.pending != state:
                    return "이미 종료된 연결입니다. FlowDesk로 돌아가 주세요."
                self.store.set("youtube", {**client, "refresh_token": credentials["refresh_token"], "channel": channel})
                self.pending = None
                self.error = ""
        except (KeyError, OSError, RuntimeError, ValueError) as exc:
            with self.lock:
                if self.pending == state:
                    self.pending = None
                    self.error = str(exc) if isinstance(exc, RuntimeError) else "YouTube 채널 연결을 저장하지 못했습니다."
            return "YouTube 채널을 연결하지 못했습니다. FlowDesk에서 상태를 확인해 주세요."
        return "YouTube 채널을 연결했습니다. 이 창을 닫고 FlowDesk로 돌아가세요."

    def credentials_for(self, channel_id=None):
        credentials = self.store.get("youtube")
        if channel_id and (not credentials or credentials["channel"]["id"] != channel_id):
            raise RuntimeError("업로드를 요청한 YouTube 채널을 다시 연결해 주세요.")
        if not credentials:
            credentials = legacy_credentials()
        if not credentials:
            raise RuntimeError("YouTube 채널을 먼저 연결하세요.")
        return credentials


def access_token(credentials):
    response = request_json(TOKEN, fields={
        **{name: credentials[name] for name in ("client_id", "client_secret", "refresh_token")},
        "grant_type": "refresh_token",
    })
    token = response.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Google 인증을 갱신하지 못했습니다. YouTube 채널을 다시 연결해 주세요.")
    return token


def start_upload(video, path, credentials):
    token = access_token(credentials)
    if expected := credentials.get("channel"):
        if channel_for(token)["id"] != expected["id"]:
            raise RuntimeError("업로드 대상 채널이 인증한 채널과 다릅니다. 채널을 다시 연결하세요.")
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": video["madeForKids"]}
    if publish_at := video.get("publishAt"):
        when = datetime.fromisoformat(publish_at)
        if when <= datetime.now(timezone.utc):
            raise RuntimeError("예약 공개 시간이 지났습니다. 공개 시간을 다시 선택해 주세요.")
        status["publishAt"] = when.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    metadata = json.dumps({
        "snippet": {"title": video["title"], "description": video["description"], "categoryId": video.get("categoryId", "27")},
        "status": status,
    }).encode()
    upload = request.Request(f"{UPLOAD}?uploadType=resumable&part=snippet,status", data=metadata, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "X-Upload-Content-Length": str(path.stat().st_size), "X-Upload-Content-Type": "video/mp4",
    })
    with request.urlopen(upload, timeout=20) as response:
        location = response.headers.get("Location", "")
    parsed = parse.urlsplit(location)
    if parsed.scheme != "https" or parsed.netloc != "www.googleapis.com" or parsed.path != "/upload/youtube/v3/videos":
        raise RuntimeError("YouTube 업로드 세션을 확인할 수 없습니다.")
    return location


def finish_upload(location, path, resume):
    size = path.stat().st_size
    start = 0
    if resume:
        status = request.Request(location, method="PUT", data=b"", headers={"Content-Range": f"bytes */{size}"})
        try:
            with request.urlopen(status, timeout=30) as response:
                return json.load(response)
        except error.HTTPError as exc:
            if exc.code != 308:
                raise
            received = exc.headers.get("Range")
            if received and (match := re.fullmatch(r"bytes=0-(\d+)", received)):
                start = int(match[1]) + 1
    if start >= size:
        raise RuntimeError("YouTube에서 업로드 완료 응답을 받지 못했습니다. YouTube Studio에서 확인해 주세요.")
    with path.open("rb") as file:
        file.seek(start)
        upload = request.Request(location, method="PUT", data=file, headers={
            "Content-Type": "video/mp4", "Content-Length": str(size - start),
            "Content-Range": f"bytes {start}-{size - 1}/{size}",
        })
        with request.urlopen(upload, timeout=120) as response:
            return json.load(response)
