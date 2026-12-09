import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib import error, parse, request
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

FORMATS = {"short": "쇼츠 · 9:16", "wide": "자막 영상 · 16:9"}
TOPICS = [
    ("직장인을 위한 ETF 입문", "한 종목 대신 여러 자산을 한 번에 담는 방법부터 살펴봅니다.", [
        "ETF는 여러 자산을 묶어 거래소에서 사고팔 수 있게 만든 펀드입니다.",
        "이름이 비슷해도 추종 지수, 보수, 환율 노출은 서로 다를 수 있습니다.",
        "관심 ETF 두 개를 골라 운용보수와 구성 종목을 비교해 보세요.",
    ]),
    ("한 달 가계부, 3분으로 시작하기", "이번 달 소비를 다섯 가지 항목으로 나눠 보세요.", [
        "지난 한 달의 결제 내역을 한곳에 모읍니다.",
        "고정비와 변동비로 나누고 반복되는 지출에 표시하세요.",
        "이번 달에 조정할 수 있는 항목을 하나만 골라 금액을 정해 보세요.",
    ]),
    ("하루를 정리하는 생산성 루틴", "할 일이 쌓이는 날에는 마무리 순서부터 정해 보세요.", [
        "오늘 끝낸 일을 기록하고 남은 일은 내일 목록으로 옮깁니다.",
        "내일 가장 먼저 할 작업 하나를 구체적인 문장으로 적습니다.",
        "그 작업에 필요한 파일이나 도구를 미리 열어 두세요.",
    ]),
]

GOOGLE_UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"


def make_draft(topic, format_name, notes=""):
    preset = next((entry for entry in TOPICS if entry[0] == topic), None)
    details = [" ".join(line.split()) for line in notes.splitlines() if line.strip()]
    if preset:
        hook, points = preset[1], preset[2]
    else:
        hook = f"{topic}, 처음 접하는 사람은 어디서 시작하면 좋을까요?"
        points = [
            f"{topic}에 관심을 갖게 된 상황을 떠올려 보세요. 궁금한 점을 한 문장으로 적으면 시작점이 보입니다.",
            "궁금한 점 하나를 골라 실제 사례를 찾아보세요. 사례가 어떤 상황에서 적용됐는지 함께 살펴봅니다.",
            "지금 할 수 있는 가장 작은 행동 하나를 정해 보세요. 시도한 뒤 무엇이 달라졌는지 적어두면 다음 행동을 고르기 쉽습니다.",
        ]
    if details:
        points = details[:4]
    scenes = [{"label": "오프닝", "text": hook}]
    scenes += [{"label": f"핵심 {index}", "text": point} for index, point in enumerate(points, 1)]
    scenes.append({"label": "마무리", "text": "오늘 바로 해볼 수 있는 한 가지를 댓글로 남겨 주세요."})
    description = "\n\n".join([hook, "\n".join(f"• {point}" for point in points), "오늘의 내용을 저장해 두고 다시 실천해 보세요."])
    return {"topic": topic, "title": topic, "format": format_name, "scenes": scenes, "description": description}


def wrap(draw, text, font, width):
    lines = []
    current = ""
    for character in text:
        if current and draw.textlength(current + character, font=font) > width:
            lines.append(current.strip())
            current = ""
        current += character
    if current.strip():
        lines.append(current.strip())
    return lines


@lru_cache(maxsize=24)
def font(size, bold=False):
    override = os.getenv("FLOWDESK_VIDEO_FONT")
    if override:
        return ImageFont.truetype(override, size)
    variant = "Bold" if bold else "Regular"
    return ImageFont.truetype(f"/usr/share/fonts/opentype/noto/NotoSansCJK-{variant}.ttc", size, index=1)


def render_video(video, destination):
    ffmpeg = os.getenv("FLOWDESK_FFMPEG") or shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("영상 생성에는 FFmpeg가 필요합니다.")
    width, height = (720, 1280) if video["format"] == "short" else (1280, 720)
    horizontal = 65 if width < height else 105
    vertical = 65
    accent = "#7af3bc"
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp_name:
        temp = Path(temp_name)
        playlist = []
        for index, scene in enumerate(video["scenes"]):
            frame = Image.new("RGB", (width, height), "#0e1513")
            draw = ImageDraw.Draw(frame)
            for x in range(horizontal, width, 42):
                draw.line((x, 0, x, height), fill="#131f1b")
            for y in range(vertical, height, 42):
                draw.line((0, y, width, y), fill="#131f1b")
            outline = (horizontal, vertical, width - horizontal, height - vertical)
            draw.rounded_rectangle(outline, radius=30, fill="#182521", outline="#31483e", width=2)
            inset = horizontal + 36
            text_width = width - inset * 2
            draw.text((inset, vertical + 33), "FLOWDESK STUDIO", font=font(24, True), fill=accent)
            title_font = font(19)
            title_lines = wrap(draw, video["title"], title_font, text_width)
            for row, line in enumerate(title_lines):
                draw.text((inset, vertical + 72 + 23 * row), line, font=title_font, fill="#a1b5ab")
            draw.text((inset, int(height * 0.30)), scene["label"], font=font(25, True), fill=accent)
            size = 53 if width < height else 50
            body = font(size, True)
            lines = wrap(draw, scene["text"], body, text_width)
            while len(lines) * (size + 14) > height * 0.46 and size > 24:
                size -= 3
                body = font(size, True)
                lines = wrap(draw, scene["text"], body, text_width)
            for row, line in enumerate(lines):
                draw.text((inset, int(height * 0.38) + row * (size + 14)), line, font=body, fill="#f0f7f3")
            progress = text_width * (index + 1) / len(video["scenes"])
            track = height - vertical - 38
            draw.rounded_rectangle((inset, track, width - inset, track+5), radius=3, fill="#344940")
            draw.rounded_rectangle((inset, track, inset + progress, track+5), radius=3, fill=accent)
            frame_path = f"scene-{index}.png"
            frame.save(temp / frame_path)
            duration = max(4, min(12, round(len(scene["text"]) / 8)))
            playlist.extend([f"file '{frame_path}'", f"duration {duration}"])
        playlist.append(f"file '{frame_path}'")
        (temp / "scenes.txt").write_text("\n".join(playlist) + "\n", encoding="utf-8")
        result = subprocess.run(
            [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "concat", "-safe", "1", "-i", "scenes.txt", "-vf", "fps=24,format=yuv420p",
             "-c:v", "libx264", "-threads", "2", "-preset", "fast", "-crf", "22",
             "-movflags", "+faststart", "video.mp4"],
            cwd=temp, capture_output=True, timeout=150, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise RuntimeError("FFmpeg에서 영상을 만들지 못했습니다. 잠시 후 다시 시도하세요.")
        (temp / "video.mp4").replace(destination)


def youtube_configured():
    return all(os.getenv(name) for name in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"))


def upload_message(exc, fallback):
    if isinstance(exc, error.HTTPError):
        return f"{fallback} (HTTP {exc.code})"
    return fallback


def start_upload(video, path):
    if not youtube_configured():
        raise ValueError("YouTube 인증 정보가 설정되어 있지 않습니다.")
    token_data = parse.urlencode({
        "client_id": os.environ["YOUTUBE_CLIENT_ID"],
        "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"],
        "refresh_token": os.environ["YOUTUBE_REFRESH_TOKEN"], "grant_type": "refresh_token",
    }).encode()
    try:
        with request.urlopen("https://oauth2.googleapis.com/token", data=token_data, timeout=20) as response:
            token = json.load(response)["access_token"]
        metadata = json.dumps({
            "snippet": {"title": video["title"], "description": video["description"], "categoryId": "27"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": video["madeForKids"]},
        }).encode()
        upload = request.Request(f"{GOOGLE_UPLOAD}?uploadType=resumable&part=snippet,status", data=metadata, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            "X-Upload-Content-Length": str(path.stat().st_size), "X-Upload-Content-Type": "video/mp4",
        })
        with request.urlopen(upload, timeout=20) as response:
            location = response.headers["Location"]
            host = parse.urlparse(location)
            if host.scheme != "https" or host.hostname != "www.googleapis.com":
                raise RuntimeError("YouTube에서 업로드 주소를 받지 못했습니다.")
    except (OSError, KeyError, ValueError) as exc:
        raise RuntimeError(upload_message(exc, "YouTube 업로드를 시작하지 못했습니다.")) from None
    return location


def finish_upload(location, path, resume):
    size = path.stat().st_size
    start = 0
    if resume:
        status = request.Request(location, method="PUT", data=b"", headers={"Content-Range": f"bytes */{size}"})
        try:
            with request.urlopen(status, timeout=30) as response:
                return json.load(response)["id"]
        except error.HTTPError as exc:
            if exc.code != 308:
                raise
            received = exc.headers.get("Range")
            if received:
                start = int(received.rsplit("-", 1)[-1]) + 1
    with path.open("rb") as file:
        file.seek(start)
        upload = request.Request(location, method="PUT", data=file, headers={
            "Content-Type": "video/mp4", "Content-Length": str(size - start),
            "Content-Range": f"bytes {start}-{size - 1}/{size}",
        })
        with request.urlopen(upload, timeout=120) as response:
            return json.load(response)["id"]
