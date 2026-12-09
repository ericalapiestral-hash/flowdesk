import argparse
import hmac
import json
import logging
import os
import re
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from kis import BrokerAutomation, KisRejected, KisUnavailable
from secrets_store import SecretStore
from shorts import ShortsAutomation, make_short
from studio import FORMATS, TOPICS, make_draft, render_video
from trading import DEMO_SYMBOL, demo_prices, parse_prices, simulate
from youtube import YoutubeConnection, finish_upload, legacy_credentials, start_upload

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
SEOUL = ZoneInfo("Asia/Seoul")
JOB_NAMES = {"stock": "주식 모의매매", "youtube": "유튜브 초안"}
MIME_TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2",
    ".jpg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4",
}
STATIC_FILES = {"/": WEB / "index.html", "/styles.css": WEB / "styles.css", "/app.js": WEB / "app.js",
                "/icons.css": WEB / "icons.css", "/favicon.png": WEB / "assets" / "favicon.png"}
LOGGER = logging.getLogger("flowdesk")
DESKTOP_TOKEN = os.getenv("FLOWDESK_DESKTOP_TOKEN", "")


def seoul_now():
    return datetime.now(SEOUL)


def text_value(value, label, maximum, required=True):
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
        raise ValueError(f"{label}을 확인하세요. 최대 {maximum}자까지 입력할 수 있습니다.")
    return value.strip()


def publish_datetime(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("예약 공개 시간을 확인하세요.")
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("예약 공개 시간을 확인하세요.") from None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=SEOUL)
    return stamp.astimezone(SEOUL)


def confirmed_publish(requested, response):
    if not requested or not isinstance(response, dict):
        return False
    try:
        return publish_datetime(response.get("publishAt")) == publish_datetime(requested)
    except ValueError:
        return False


class Workspace:
    def __init__(self, data_dir, *, local=True):
        self.data_dir = data_dir
        self.local = local
        self.media_dir = data_dir / "media"
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "state.json"
        self.lock = threading.RLock()
        self.workers = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flowdesk-video")
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.state = self.initial_state()
        self.state["settings"] = {
            "autoUpload": False, "youtubeQueue": [], "publishTime": "20:00", "youtubeKids": None,
            **self.state["settings"],
        }
        self.secrets = SecretStore(data_dir)
        self.youtube = YoutubeConnection(self.secrets)
        self.broker = BrokerAutomation(self, self.secrets, seoul_now)
        self.shorts = ShortsAutomation(self, seoul_now)
        retry = []
        uploads = []
        for video in self.state["videos"]:
            if video["status"] == "rendering":
                retry.append(video["id"])
            elif video["status"] == "uploading":
                if self.local and video.get("uploadChannel"):
                    uploads.append(video["id"])
                else:
                    video["status"] = "ready"
                    video["error"] = "이전 업로드 상태가 확인되지 않았습니다. 이어서 시도할 수 있습니다."
        self.save()
        for video_id in retry:
            self.workers.submit(self.render, video_id)
        for video_id in uploads:
            self.workers.submit(self.upload, video_id)

    def initial_state(self):
        now = seoul_now()
        settings = {
            "symbol": DEMO_SYMBOL, "capital": 10_000_000, "shortWindow": 5, "longWindow": 20,
            "allocation": 40, "stockEnabled": True, "stockTime": "09:00",
            "youtubeEnabled": True, "youtubeTime": "18:00", "autoRender": False,
            "defaultTopic": TOPICS[0][0], "defaultFormat": "short",
        }
        prices = demo_prices(now.date())
        self.state = {
            "settings": settings, "datasets": {DEMO_SYMBOL: prices}, "portfolio": simulate(prices, settings),
            "videos": [], "activity": [], "lastRuns": {}, "lastScheduled": {},
        }
        self.record("stock", "샘플 종가로 모의매매를 실행했습니다.")
        self.state["lastRuns"]["stock"] = now.isoformat()
        for topic, format_name in zip(TOPICS, ["short", "wide", "short"]):
            self.add_draft(topic[0], format_name)
        self.state["lastRuns"]["youtube"] = now.isoformat()
        for kind in JOB_NAMES:
            if now.time() >= time.fromisoformat(settings[f"{kind}Time"]):
                self.state["lastScheduled"][kind] = now.date().isoformat()
        return self.state

    def save(self):
        with tempfile.NamedTemporaryFile(dir=self.data_dir, mode="w", encoding="utf-8", delete=False) as file:
            json.dump(self.state, file, ensure_ascii=False)
            filename = Path(file.name)
        try:
            filename.replace(self.path)
        finally:
            filename.unlink(missing_ok=True)

    def snapshot(self):
        with self.lock:
            data = {k: v for k, v in self.state.items() if k not in {"datasets", "broker", "shortsResearch"}}
            data["datasets"] = [
                {"symbol": symbol, "count": len(rows), "lastClose": rows[-1]["date"]}
                for symbol, rows in self.state["datasets"].items()
            ]
            data["videos"] = [
                {**{k: v for k, v in video.items() if k != "uploadLocation"},
                 "hasUploadSession": bool(video.get("uploadLocation"))}
                for video in self.state["videos"]
            ]
            data["youtubeConnection"] = connection = self.youtube.public_state()
            data["youtubeConfigured"] = bool(connection["channel"] or legacy_credentials())
            data["broker"] = self.broker.snapshot()
            data["shorts"] = self.shorts.snapshot()
            data["localIntegrations"] = self.local
            data["serverTime"] = seoul_now().isoformat()
            return json.dumps(data, ensure_ascii=False).encode()

    def record(self, kind, title, status="success"):
        self.state["activity"].insert(0, {
            "id": uuid.uuid4().hex, "kind": kind, "title": title, "status": status,
            "at": seoul_now().isoformat(),
        })
        del self.state["activity"][200:]

    def add_draft(self, topic, format_name, notes=""):
        return self.add_video(make_draft(topic, format_name, notes))

    def add_video(self, video):
        video.update({"id": uuid.uuid4().hex, "created": seoul_now().isoformat(), "status": "draft"})
        self.state["videos"].insert(0, video)
        self.record("youtube", f"‘{video['title']}’ 영상 초안을 만들었습니다.")
        return video

    def create_draft(self, payload):
        topic = text_value(payload.get("topic"), "주제", 65)
        notes = text_value(payload.get("notes", ""), "핵심 내용", 600, required=False)
        if len([line for line in notes.splitlines() if line.strip()]) > 4 or any(len(line.strip()) > 150 for line in notes.splitlines()):
            raise ValueError("핵심 내용은 최대 네 줄까지 입력하세요. 한 줄은 150자까지 입력할 수 있습니다.")
        format_name = payload.get("format", "short")
        if not isinstance(format_name, str) or format_name not in FORMATS:
            raise ValueError("영상 형식을 선택하세요.")
        with self.lock:
            video = self.add_draft(topic, format_name, notes)
            self.save()
            return {"id": video["id"]}

    def import_prices(self, payload):
        symbol = text_value(payload.get("symbol"), "종목 코드", 15)
        source = text_value(payload.get("csv"), "CSV 내용", 900_000)
        symbol, prices = parse_prices(symbol, source, seoul_now().date())
        with self.lock:
            self.state["datasets"][symbol] = prices
            self.state["settings"]["symbol"] = symbol
            self.state["portfolio"] = simulate(prices, self.state["settings"])
            self.record("stock", f"{symbol} 종가 {len(prices):,}개를 가져와 모의 결과를 계산했습니다.")
            self.state["lastRuns"]["stock"] = seoul_now().isoformat()
            self.save()

    def update_settings(self, payload):
        with self.lock:
            settings = self.state["settings"].copy()
            for key in ("stockEnabled", "youtubeEnabled", "autoRender", "autoUpload"):
                if key in payload:
                    if type(payload[key]) is not bool:
                        raise ValueError("켜짐 또는 꺼짐을 선택하세요.")
                    settings[key] = payload[key]
            for key in ("stockTime", "youtubeTime", "publishTime"):
                if key in payload:
                    value = payload[key]
                    if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
                        raise ValueError("실행 시간을 확인하세요.")
                    settings[key] = value
            for key, minimum, maximum in (("capital", 1000, 10**12), ("shortWindow", 2, 60),
                                          ("longWindow", 3, 250), ("allocation", 1, 100)):
                if key in payload:
                    value = payload[key]
                    if type(value) is not int or not minimum <= value <= maximum:
                        raise ValueError("투자금, 이동평균 기간 또는 투자 비중의 범위를 확인하세요.")
                    settings[key] = value
            if settings["shortWindow"] >= settings["longWindow"]:
                raise ValueError("단기 이동평균 기간은 장기 기간보다 짧아야 합니다.")
            if "symbol" in payload:
                symbol = payload["symbol"]
                if not isinstance(symbol, str) or symbol not in self.state["datasets"]:
                    raise ValueError("가져온 종목을 선택하세요.")
                settings["symbol"] = symbol
            if "defaultTopic" in payload:
                settings["defaultTopic"] = text_value(payload["defaultTopic"], "예약 주제", 65)
            if "defaultFormat" in payload:
                format_name = payload["defaultFormat"]
                if not isinstance(format_name, str) or format_name not in FORMATS:
                    raise ValueError("영상 형식을 선택하세요.")
                settings["defaultFormat"] = format_name
            if "youtubeQueue" in payload:
                queue = payload["youtubeQueue"]
                if not isinstance(queue, list) or len(queue) > 90:
                    raise ValueError("예약 제작 주제는 최대 90개까지 입력할 수 있습니다.")
                settings["youtubeQueue"] = [text_value(topic, "예약 제작 주제", 65) for topic in queue]
            if "youtubeKids" in payload:
                kids = payload["youtubeKids"]
                if kids is not None and type(kids) is not bool:
                    raise ValueError("아동용 콘텐츠 여부를 선택하세요.")
                settings["youtubeKids"] = kids
            if settings["autoUpload"]:
                if self.shorts.config["enabled"]:
                    raise ValueError("하루 두 편 자동 예약을 중지한 뒤 주제 목록 자동 업로드를 설정하세요.")
                channel = self.youtube.public_state()["channel"]
                if not self.local or not channel or not settings["youtubeEnabled"] or type(settings["youtubeKids"]) is not bool:
                    raise ValueError("채널 연결, 유튜브 제작 예약과 아동용 콘텐츠 설정이 필요합니다.")
                if settings.get("autoUploadChannel") != channel["id"] and payload.get("autoUpload") is not True:
                    raise ValueError("현재 채널의 자동 업로드를 설정에서 다시 켜 주세요.")
                settings["autoUploadChannel"] = channel["id"]
            keys = ("symbol", "capital", "shortWindow", "longWindow", "allocation")
            if any(settings[key] != self.state["settings"][key] for key in keys):
                self.state["portfolio"] = simulate(self.state["datasets"][settings["symbol"]], settings)
            self.state["settings"] = settings
            self.save()

    def run(self, kind, scheduled=False):
        if not isinstance(kind, str) or kind not in (*JOB_NAMES, "all"):
            raise ValueError("실행할 자동화 작업을 선택하세요.")
        with self.lock:
            now = seoul_now()
            settings = self.state["settings"]
            renders = []
            for job in JOB_NAMES if kind == "all" else (kind,):
                if scheduled and not self.due(job, now):
                    continue
                if job == "stock":
                    symbol = settings["symbol"]
                    result = simulate(self.state["datasets"][symbol], settings)
                    self.state["portfolio"] = result
                    self.record("stock", f"{symbol} 종가 기준으로 모의매매를 계산했습니다.")
                else:
                    scheduled_upload = scheduled and settings["autoUpload"]
                    topic = settings["youtubeQueue"].pop(0) if scheduled_upload else settings["defaultTopic"]
                    video = self.add_draft(topic, settings["defaultFormat"])
                    if scheduled_upload:
                        channel_id = settings["autoUploadChannel"]
                        video.update(autoUpload=True, madeForKids=settings["youtubeKids"], uploadChannel=channel_id,
                                     publishAt=self.next_publish_time(now, channel_id).isoformat())
                    if scheduled_upload or settings["autoRender"]:
                        video["status"] = "rendering"
                        renders.append(video["id"])
                self.state["lastRuns"][job] = now.isoformat()
                if scheduled:
                    self.state["lastScheduled"][job] = now.date().isoformat()
            self.save()
            for video_id in renders:
                self.workers.submit(self.render, video_id)

    def next_publish_time(self, now, channel):
        at = datetime.combine(now.date(), time.fromisoformat(self.state["settings"]["publishTime"]), SEOUL)
        used = {video["publishAt"] for video in self.state["videos"]
                if video.get("uploadChannel") == channel and video.get("publishAt")}
        while at <= now or at.isoformat() in used:
            at += timedelta(days=1)
        return at

    def due(self, job, now):
        settings = self.state["settings"]
        if job == "youtube" and self.shorts.config["enabled"]:
            return False
        if not settings[f"{job}Enabled"] or now.time() < time.fromisoformat(settings[f"{job}Time"]):
            return False
        if self.state["lastScheduled"].get(job) == now.date().isoformat():
            return False
        if job == "youtube" and settings["autoUpload"]:
            channel = self.youtube.public_state()["channel"]
            return self.local and bool(settings["youtubeQueue"] and channel and channel["id"] == settings.get("autoUploadChannel"))
        return True

    def disconnect_youtube(self):
        with self.lock:
            self.youtube.disconnect()
            self.state["settings"]["autoUpload"] = False
            self.state["settings"].pop("autoUploadChannel", None)
            self.state.pop("shortsResearch", None)
            self.shorts.pause()

    def schedule(self):
        while True:
            try:
                with self.lock:
                    now = seoul_now()
                    if any(self.due(job, now) for job in JOB_NAMES):
                        self.run("all", scheduled=True)
                self.shorts.tick(now)
            except Exception:
                LOGGER.exception("Scheduler failed")
            threading.Event().wait(15)

    def find_video(self, video_id):
        for video in self.state["videos"]:
            if video["id"] == video_id:
                return video
        raise FileNotFoundError

    def queue_render(self, video_id, *, remake=False):
        with self.lock:
            video = self.find_video(video_id)
            if video["status"] == "rendering":
                return
            if remake:
                if video["status"] != "ready" or video["format"] != "short" or video.get("uploadLocation"):
                    raise ValueError("업로드를 시작하기 전의 쇼츠만 다시 제작할 수 있습니다.")
                video.update(remake=True, autoUpload=False, shortAutoDispatch=False)
            elif video["status"] != "draft":
                raise ValueError("이 영상은 이미 만들어졌습니다.")
            video["status"] = "rendering"
            video.pop("error", None)
            self.save()
            self.workers.submit(self.render, video_id)

    def render(self, video_id):
        with self.lock:
            video = self.find_video(video_id)
            remake = video.get("remake")
            render_input = dict(video)
            plan = self.shorts.plan_for_remake(video) if remake else None
        destination = self.media_dir / f"{video_id}.mp4"
        changes = {}
        try:
            if remake and video.get("shortSource"):
                changes = make_short(video["shortSource"], plan)
                render_input.update(changes)
            info = render_video(render_input, destination)
        except Exception as exc:
            LOGGER.exception("Video creation failed")
            message = str(exc) if isinstance(exc, RuntimeError) else "영상을 만들지 못했습니다. FFmpeg와 영상용 글꼴을 확인하세요."
            with self.lock:
                video.update(status="ready" if remake and destination.is_file() else "draft", error=message)
                video.pop("remake", None)
                self.record("youtube", f"‘{video['title']}’ 영상 생성에 실패했습니다.", "error")
                self.save()
        else:
            upload_ready = False
            with self.lock:
                video.update(changes)
                video.pop("remake", None)
                if isinstance(info, dict):
                    video["renderInfo"] = info
                video["status"] = "ready"
                self.record("youtube", f"‘{video['title']}’ MP4를 만들었습니다.")
                is_short_slot = "shortDay" in video
                auto_enabled = self.shorts.can_upload(video) if is_short_slot else self.state["settings"]["autoUpload"]
                if self.local and video.get("autoUpload") and auto_enabled:
                    try:
                        upload_ready = self.prepare_upload(video, video["madeForKids"], video["publishAt"],
                                                           automatic=is_short_slot)
                    except (ValueError, RuntimeError) as exc:
                        video["error"] = str(exc)
                self.save()
            if upload_ready:
                self.upload(video_id)

    def queue_upload(self, video_id, made_for_kids, publish_at=None, confirmed_channel=None, *, automatic=False):
        with self.lock:
            video = self.find_video(video_id)
            if self.prepare_upload(video, made_for_kids, publish_at, confirmed_channel, automatic=automatic):
                self.save()
                self.workers.submit(self.upload, video_id)

    def prepare_upload(self, video, made_for_kids, publish_at, confirmed_channel=None, *, automatic=False):
        if type(made_for_kids) is not bool:
            raise ValueError("아동용 콘텐츠 여부를 선택하세요.")
        if video["status"] == "uploading":
            return False
        if video["status"] != "ready":
            raise ValueError("MP4 생성 완료 후 업로드할 수 있습니다.")
        channel = self.youtube.public_state()["channel"]
        expected = video.get("uploadChannel") or (channel["id"] if channel else None)
        if confirmed_channel is not None and confirmed_channel != expected:
            raise ValueError("연결된 채널이 바뀌었습니다. 업로드를 다시 확인해 주세요.")
        if publish_at and (not self.local or not expected):
            raise ValueError("예약 공개를 위해 데스크톱 앱에서 YouTube 채널을 연결하세요.")
        if video.get("uploadLocation"):
            if video["madeForKids"] != made_for_kids or video.get("publishAt") != publish_at:
                raise ValueError("이어 올리기에는 처음 선택한 업로드 설정이 적용됩니다.")
        elif publish_at:
            stamp = publish_datetime(publish_at)
            if stamp <= seoul_now():
                raise ValueError("현재보다 나중인 공개 시간을 입력하세요.")
            publish_at = stamp.isoformat()
        self.youtube.credentials_for(expected)
        video.update(status="uploading", madeForKids=made_for_kids, uploadChannel=expected, publishAt=publish_at)
        if "shortDay" in video:
            video.update(shortAutoDispatch=automatic, autoUpload=automatic)
        video.pop("error", None)
        return True

    def upload(self, video_id):
        with self.lock:
            video = self.find_video(video_id)
            if video.get("shortAutoDispatch") and not self.shorts.can_upload(video):
                video.update(status="ready", error="자동 예약이 중지됐거나 공개 시간이 가까워졌습니다.")
                self.save()
                return
            location = video.get("uploadLocation")
        path = self.media_dir / f"{video_id}.mp4"
        try:
            resuming = bool(location)
            credentials = self.youtube.credentials_for(video.get("uploadChannel"))
            if not location:
                location = start_upload(video, path, credentials)
                with self.lock:
                    video["uploadLocation"] = location
                    self.save()
            uploaded = finish_upload(location, path, resuming)
            youtube_id = uploaded.get("id")
            if not isinstance(youtube_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", youtube_id):
                raise RuntimeError("YouTube에서 영상 ID를 받지 못했습니다.")
        except Exception as exc:
            LOGGER.warning("YouTube upload failed (%s)", type(exc).__name__)
            if isinstance(exc, HTTPError):
                message = f"YouTube 업로드를 확인하지 못했습니다. (HTTP {exc.code})"
            elif isinstance(exc, RuntimeError):
                message = str(exc)
            else:
                message = "YouTube 업로드를 확인하지 못했습니다. 이어서 시도할 수 있습니다."
            with self.lock:
                video.update(status="ready", error=message)
                self.record("youtube", f"‘{video['title']}’ 업로드에 실패했습니다.", "error")
                self.save()
        else:
            with self.lock:
                confirmed = confirmed_publish(video.get("publishAt"), uploaded.get("status"))
                video.update(status="scheduled" if confirmed else "uploaded", youtubeId=youtube_id)
                video.pop("uploadLocation", None)
                if confirmed:
                    self.record("youtube", f"‘{video['title']}’ 영상의 YouTube 공개를 예약했습니다.")
                elif video.get("publishAt"):
                    video["error"] = "영상은 업로드됐지만 공개 예약을 확인하지 못했습니다. YouTube Studio에서 확인하세요."
                    self.record("youtube", f"‘{video['title']}’ 영상의 공개 예약을 확인하지 못했습니다.", "error")
                else:
                    self.record("youtube", f"‘{video['title']}’ 영상을 비공개로 업로드했습니다.")
                self.save()


class Handler(BaseHTTPRequestHandler):
    def local_connector(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        permitted = re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]+)?", host)
        return self.server.workspace.local and bool(permitted) and (not origin or origin == f"http://{host}")

    def authorized(self):
        if not DESKTOP_TOKEN:
            return True
        token = self.headers.get("X-FlowDesk-Desktop", "").encode("utf-8")
        if hmac.compare_digest(token, DESKTOP_TOKEN.encode()):
            return True
        self.json_reply(403, {"error": "FlowDesk 앱에서 열어 주세요."})
        return False

    def security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        if DESKTOP_TOKEN:
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")

    def reply(self, code, data, content_type="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.security_headers()
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def json_reply(self, code, data):
        self.reply(code, json.dumps(data, ensure_ascii=False).encode())

    def do_GET(self):
        if not self.authorized():
            return
        path = urlsplit(self.path).path
        if path == "/api/state":
            self.reply(200, self.server.workspace.snapshot())
            return
        file = STATIC_FILES.get(path)
        if re.fullmatch(r"/assets/[a-zA-Z0-9_-]+\.(?:woff2|jpg|png)", path):
            file = WEB / path[1:]
        video = re.fullmatch(r"/media/([a-f0-9]{32})\.mp4", path)
        if video:
            file = self.server.workspace.media_dir / f"{video[1]}.mp4"
        if file and file.is_file():
            self.serve_file(file)
        else:
            self.json_reply(404, {"error": "항목을 찾을 수 없습니다."})

    do_HEAD = do_GET

    def serve_file(self, file):
        size = file.stat().st_size
        start, end = 0, size - 1
        range_header = self.headers.get("Range")
        if range_header and file.suffix == ".mp4":
            span = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", range_header)
            if span and (span[1] or span[2]):
                if span[1]:
                    start = int(span[1])
                    if span[2]:
                        end = min(end, int(span[2]))
                else:
                    start = max(0, size - int(span[2]))
            if not span or not (span[1] or span[2]) or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", MIME_TYPES[file.suffix])
        self.send_header("Content-Length", str(end - start + 1))
        self.security_headers()
        self.send_header("Cache-Control", "no-cache")
        if file.suffix == ".mp4":
            self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        if self.command == "HEAD":
            return
        with file.open("rb") as resource:
            resource.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = resource.read(min(128 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_POST(self):
        if not self.authorized():
            return
        if self.headers.get("Sec-Fetch-Site") == "cross-site" or self.headers.get_content_type() != "application/json":
            self.json_reply(403, {"error": "이 작업은 앱에서 실행해 주세요."})
            return
        workspace = self.server.workspace
        path = urlsplit(self.path).path
        if path.startswith(("/api/kis/", "/api/youtube/", "/api/shorts/")) and not self.local_connector():
            self.json_reply(403, {"error": "증권사와 채널은 로컬 FlowDesk 앱에서 연결하세요."})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 1_100_000:
                raise ValueError("요청 크기를 확인하세요.")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("입력 내용을 확인하세요.")
            result = {"ok": True}
            if path == "/api/settings":
                workspace.update_settings(payload)
            elif path == "/api/run":
                workspace.run(payload.get("kind"))
            elif path == "/api/prices":
                workspace.import_prices(payload)
            elif path == "/api/videos":
                result.update(workspace.create_draft(payload))
            elif path == "/api/youtube/connect":
                result["url"] = workspace.youtube.begin(payload)
            elif path == "/api/youtube/disconnect":
                workspace.disconnect_youtube()
            elif path == "/api/shorts/settings":
                result["message"] = workspace.shorts.configure(payload)
            elif path == "/api/shorts/command":
                result["message"] = workspace.shorts.command(payload.get("command"))
            elif path == "/api/kis/connect":
                workspace.broker.connect(payload)
            elif path == "/api/kis/settings":
                workspace.broker.update(payload)
            elif path == "/api/kis/enable":
                workspace.broker.set_enabled(payload)
            elif path == "/api/kis/resolve":
                workspace.broker.resolve(payload)
            elif (video := re.fullmatch(r"/api/videos/([a-f0-9]{32})/(render|upload)", path)):
                if video[2] == "render":
                    workspace.queue_render(video[1], remake=payload.get("remake") is True)
                else:
                    workspace.queue_upload(video[1], payload.get("madeForKids"), payload.get("publishAt"),
                                           payload.get("channelId"))
            else:
                raise FileNotFoundError
        except (json.JSONDecodeError, UnicodeError):
            self.json_reply(400, {"error": "입력 형식을 확인하세요."})
        except (KisRejected, KisUnavailable, ValueError, RuntimeError) as exc:
            self.json_reply(400, {"error": str(exc)})
        except FileNotFoundError:
            self.json_reply(404, {"error": "항목을 찾을 수 없습니다."})
        except Exception:
            LOGGER.exception("Request failed")
            self.json_reply(500, {"error": "작업을 완료하지 못했습니다. 다시 시도하세요."})
        else:
            self.json_reply(200, result)


def main():
    parser = argparse.ArgumentParser(description="FlowDesk server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        local = server.server_address[0] == "127.0.0.1"
        server.workspace = Workspace(args.data, local=local)
        scheduler = threading.Thread(target=server.workspace.schedule, daemon=True)
        scheduler.start()
        if local:
            trading_worker = threading.Thread(target=server.workspace.broker.run, daemon=True)
            trading_worker.start()
        LOGGER.info("FlowDesk listening on %s:%s", *server.server_address)
        if DESKTOP_TOKEN:
            def stop_with_parent():
                sys.stdin.read(1)
                server.shutdown()

            threading.Thread(target=stop_with_parent, daemon=True).start()
            print(f"FLOWDESK_PORT={server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
