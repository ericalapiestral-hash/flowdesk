"""Discover scoped YouTube topics and manage two original Shorts per day."""
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlencode

from youtube import API, access_token, request_json

TOPICS = {
    "game": ("게임", "20", "게임 플레이 팁|게임 업데이트|게임 챌린지"),
    "meme": ("밈", "23", "유행 밈|요즘 밈|밈 챌린지"),
    "trend": ("트렌드", "24", "편집 챌린지|착시 챌린지|유행하는 챌린지"),
}
EXCLUDED_KO = (
    "정치", "정당", "대통령", "국회의원", "국회", "선거", "대선", "총선", "탄핵", "정권",
    "민주당", "국민의힘", "이재명", "윤석열", "트럼프", "시위", "집회", "극우", "극좌",
    "국무총리", "대통령실", "시사뉴스", "정치인", "국정감사",
    "종교", "신앙", "교회", "기독교", "불교", "이슬람", "가톨릭", "천주교", "성경",
    "부처님", "예수", "목사", "교황", "설교", "찬송", "기도문", "무당", "점술", "사이비",
    "예배", "신천지", "성당미사", "종교단체", "선교",
    "성인물", "19금", "성폭력", "음란", "도박", "카지노", "토토", "마약", "혐오", "고문",
    "살인", "테러", "참사", "자해", "자살", "잔인", "폭력", "유혈",
)
EXCLUDED_EN = re.compile(
    r"\b(?:politic(?:s|al|ian|ians)?|elections?|presidents?|congress|parliament|trump|biden|"
    r"religi(?:on|ous)|church(?:es)?|christian(?:ity)?|islam|muslim|buddhis[tm]|bible|jesus|prayer|"
    r"porn(?:ography)?|nsfw|gambling|casino|hate\s*speech|terrorism|murder|suicide|gore|violence)\b"
)
SEARCH_EXCLUSIONS = (
    "정치", "대통령", "선거", "국회", "정당", "트럼프", "뉴스", "종교", "교회", "성경",
    "이슬람", "도박", "카지노", "폭력", "성인", "politics", "election", "religion", "church",
    "gambling", "nsfw", "gore",
)
POSITIVE_CONTEXT = {
    "game": re.compile(r"게임|플레이|공략|스피드런|게임팁|gameplay|gaming|speedrun", re.I),
    "meme": re.compile(r"밈|유행어|드립|meme", re.I),
    "trend": re.compile(r"챌린지|편집|착시|유행|challenge|transition", re.I),
}
COMMANDS = {
    "트렌드 찾기": ("scan", None, 0),
    "오늘 트렌드": ("scan", None, 0),
    "게임 쇼츠 만들기": ("make", "game", 1),
    "밈 쇼츠 만들기": ("make", "meme", 1),
    "트렌드 쇼츠 만들기": ("make", "trend", 1),
    "쇼츠 두 편 만들기": ("make", None, 2),
    "쇼츠 2개 만들어줘": ("make", None, 2),
    "오늘 두 편 예약": ("today", None, 0),
    "예약 현황": ("status", None, 0),
    "자동화 일시정지": ("pause", None, 0),
}
LOOKAHEAD = timedelta(hours=24)
MIN_LEAD = timedelta(minutes=10)
CHECK_INTERVAL = timedelta(minutes=10)
CACHE_AGE = timedelta(minutes=30)
RETRY_INTERVAL = timedelta(minutes=5)
MAX_ATTEMPTS = 3


def normalized(value):
    return "".join(
        char for char in unicodedata.normalize("NFKC", str(value)).casefold()
        if unicodedata.category(char) != "Cf"
    )


def blocked(text):
    plain = normalized(text)
    compact = re.sub(r"[^\w\uac00-\ud7a3]|_", "", plain)
    return any(word in compact for word in EXCLUDED_KO) or bool(EXCLUDED_EN.search(plain))


def text_key(value):
    return re.sub(r"[^\w]", "", normalized(value))


def parse_command(value):
    if not isinstance(value, str) or len(value) > 120:
        raise ValueError("120자 이내의 쇼츠 명령을 입력하세요.")
    if blocked(value):
        raise ValueError("정치·종교 등 제외 소재는 검색하거나 제작하지 않습니다.")
    key = " ".join(normalized(value).strip(" .?!").split())
    if key not in COMMANDS:
        raise ValueError("예시 명령을 골라 주세요. ‘게임 쇼츠 만들기’, ‘쇼츠 두 편 만들기’, ‘예약 현황’을 사용할 수 있습니다.")
    return COMMANDS[key]


def api_time(stamp):
    return stamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def api_get(resource, params, token):
    return request_json(f"{API}/{resource}?{urlencode(params)}", token=token)


def video_duration(value):
    match = re.fullmatch(r"PT(?:(\d{1,2})M)?(?:(\d{1,2})S)?", str(value))
    return int(match[1] or 0) * 60 + int(match[2] or 0) if match else 0


def candidate(item, category, now):
    snippet = item.get("snippet") or {}
    title = " ".join(str(snippet.get("title", "")).split())
    description = str(snippet.get("description", ""))
    channel = " ".join(str(snippet.get("channelTitle", "")).split())
    text = " ".join([title, description, channel, *(str(tag) for tag in (snippet.get("tags") or []))])
    if (not title or not channel or snippet.get("categoryId") != TOPICS[category][1] or blocked(text)
            or not POSITIVE_CONTEXT[category].search(text) or not re.search(r"[가-힣]", title)):
        return None
    try:
        published = datetime.fromisoformat(snippet["publishedAt"].replace("Z", "+00:00"))
        age = (now - published).total_seconds() / 3600
        views = int(item["statistics"]["viewCount"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    duration = video_duration((item.get("contentDetails") or {}).get("duration"))
    if not 0 <= age <= 168 or not 1 <= duration <= 180 or views < 1:
        return None
    return {
        "videoId": item["id"], "category": category, "title": title[:120], "channel": channel[:100],
        "views": views, "publishedAt": snippet["publishedAt"], "score": views / (12 + age) ** 0.6,
    }


def discover(credentials, now, category=None):
    token = access_token(credentials)
    matches = {}
    for name in (category,) if category else TOPICS:
        _, category_id, query = TOPICS[name]
        response = api_get("search", {
            "part": "snippet", "type": "video", "order": "viewCount", "maxResults": 15,
            "regionCode": "KR", "relevanceLanguage": "ko", "safeSearch": "strict",
            "videoCategoryId": category_id, "videoDuration": "short",
            "publishedAfter": api_time(now - timedelta(days=7)),
            "q": query + " " + " ".join(f"-{term}" for term in SEARCH_EXCLUSIONS),
        }, token)
        for item in response.get("items", []):
            snippet = item.get("snippet") or {}
            if blocked(" ".join(str(snippet.get(key, "")) for key in ("title", "description", "channelTitle"))):
                continue
            video_id = (item.get("id") or {}).get("videoId", "")
            if isinstance(video_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                matches.setdefault(video_id, name)
    if not matches:
        return []
    details = api_get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(matches)}, token)
    results = []
    for item in details.get("items", []):
        if (name := matches.get(item.get("id"))) and (result := candidate(item, name, now)):
            results.append(result)
    return sorted(results, key=lambda item: item["score"], reverse=True)


def pick_sources(candidates, videos, count):
    seen_ids = {video["shortSource"]["videoId"] for video in videos if video.get("shortSource")}
    seen_titles = {text_key(video["shortSource"]["title"]) for video in videos if video.get("shortSource")}
    recent_categories = set()
    picked = []
    while len(picked) < count:
        eligible = [item for item in candidates
                    if item["videoId"] not in seen_ids and text_key(item["title"]) not in seen_titles]
        if not eligible:
            break
        item = next((item for item in eligible if item["category"] not in recent_categories), eligible[0])
        picked.append(item)
        seen_ids.add(item["videoId"])
        seen_titles.add(text_key(item["title"]))
        recent_categories.add(item["category"])
    return picked


def make_short(source):
    category = source["category"]
    label = TOPICS[category][0]
    topic = source["title"].strip(" #!.?")[:54]
    title = f"{label} 한 컷 · {topic}"
    commentary = {
        "game": ("플레이 포인트", "같은 장면을 한 번 더 보고, 결과가 달라지는 조작이나 타이밍 하나를 찾아보세요."),
        "meme": ("밈 포인트", "대사가 나오기 전과 뒤를 비교해 보세요. 기대가 뒤집히는 순간이 웃음 포인트예요."),
        "trend": ("포맷 포인트", "첫 1초에 시선을 끄는 장면과 다음 컷으로 넘어가는 타이밍을 따로 보세요."),
    }[category]
    tailored = {
        "game": (
            ("업데이트", "비교 포인트", "업데이트를 체감하려면 같은 화면의 이전과 이후를 비교해 보세요. 메뉴 위치나 조작 하나만 잡아도 차이가 보여요."),
            ("스피드런", "기록 단축 포인트", "전체 기록보다 코너 하나를 보세요. 진입 속도와 다음 입력 타이밍이 어떻게 이어지는지 따라가 보세요."),
            ("챌린지", "도전 포인트", "도전 규칙을 한 문장으로 적고 첫 시도와 성공 시도를 비교해 보세요. 바뀐 한 가지를 찾기 좋아요."),
        ),
        "meme": (
            ("리믹스", "리믹스 포인트", "원래 형식에서 대사와 화면 중 어느 쪽이 바뀌었는지 찾아보세요. 한 요소만 바꿔도 같은 형식이 달리 느껴져요."),
            ("유행어", "말맛 포인트", "같은 말을 진지한 상황과 엉뚱한 상황에 놓아 보세요. 뜻과 상황이 어긋나는 순간이 핵심이에요."),
        ),
        "trend": (
            ("착시", "착시 포인트", "화면을 보자마자 눈에 들어온 모양과 한 번 더 본 뒤의 모양을 비교해 보세요. 시선이 옮겨가는 지점이 핵심이에요."),
            ("편집", "편집 포인트", "전환 직전 프레임에서 인물의 위치를 기억해 보세요. 다음 컷에서도 위치나 움직임이 이어지면 전환이 더 매끄럽게 느껴져요."),
        ),
    }
    for keyword, heading, text in tailored[category]:
        if keyword in topic:
            commentary = (heading, text)
            break
    views = f"{source['views']:,}회"
    ref = f"https://youtu.be/{source['videoId']}"
    scenes = [
        {"label": f"요즘 {label} 한 컷", "text": topic},
        {"label": "발견 기록", "text": f"최근 7일 공개 영상. 조회 시점 기준 {views} 조회를 기록했어요."},
        {"label": commentary[0], "text": commentary[1]},
        {"label": "원본 영상은 설명란에", "text": f"참고한 채널은 ‘{source['channel']}’입니다."},
    ]
    return {
        "topic": topic, "title": title, "format": "short", "scenes": scenes,
        "categoryId": TOPICS[category][1], "shortSource": source,
        "description": f"{topic}\n{commentary[1]}\n\n참고 영상 · {source['channel']}\n{ref}\n\n#Shorts #{label}",
    }


def upcoming(now, times, today=False):
    days = (now.date(),) if today else (now.date(), now.date() + timedelta(days=1))
    cutoff = now + MIN_LEAD
    catch_up = cutoff.replace(second=0, microsecond=0)
    if catch_up < cutoff:
        catch_up += timedelta(minutes=1)
    for day in days:
        preferred = [datetime.combine(day, time.fromisoformat(clock), now.tzinfo) for clock in times]
        for index, stamp in enumerate(preferred):
            if day == now.date() and stamp < cutoff:
                while catch_up in preferred:
                    catch_up += timedelta(minutes=1)
                stamp, catch_up = catch_up, catch_up + timedelta(minutes=15)
            if stamp.date() == day and cutoff <= stamp <= now + LOOKAHEAD:
                yield index, stamp


class ShortsAutomation:
    def __init__(self, workspace, now):
        self.workspace = workspace
        self.now = now
        self.config = workspace.state.setdefault("shortsSettings", {
            "enabled": False, "times": ["12:00", "19:00"], "madeForKids": None, "channelId": None,
        })
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flowdesk-trends")
        self.cache = {}
        self.busy = False
        self.message = ""
        self.error = ""
        self.results = []
        self.next_check = None

    def channel(self):
        return self.workspace.youtube.public_state()["channel"]

    def active(self):
        channel = self.channel()
        return self.config["enabled"] and channel and channel["id"] == self.config["channelId"]

    def snapshot(self):
        now = self.now()
        today = now.date().isoformat()
        videos = self.workspace.state["videos"]
        slots = [video for video in videos if video.get("shortDay") == today and video.get("uploadChannel") == self.config["channelId"]]
        return {
            **self.config, "busy": self.busy, "message": self.message, "error": self.error, "candidates": self.results[:6],
            "scheduledToday": sum(video["status"] == "scheduled" for video in slots),
            "pendingToday": sum(video["status"] in {"draft", "rendering", "ready", "uploading"}
                                and video.get("publishAt") and datetime.fromisoformat(video["publishAt"]) > now for video in slots),
        }

    def configure(self, payload):
        enabled, times, kids = (payload.get(key) for key in ("enabled", "times", "madeForKids"))
        if type(enabled) is not bool or (kids is not None and type(kids) is not bool):
            raise ValueError("자동 예약과 아동용 콘텐츠 여부를 확인하세요.")
        if (not isinstance(times, list) or len(times) != 2 or not all(isinstance(value, str) and
                re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value) for value in times) or times[0] == times[1]):
            raise ValueError("서로 다른 두 공개 시간을 입력하세요.")
        ws = self.workspace
        with ws.lock:
            channel = self.channel()
            if enabled and (not ws.local or not channel or kids is None):
                raise ValueError("YouTube 채널과 아동용 콘텐츠 여부를 먼저 설정하세요.")
            if enabled and payload.get("channelId") != channel["id"]:
                raise ValueError("연결된 채널을 확인한 뒤 자동 예약을 저장하세요.")
            self.config.update(enabled=enabled, times=sorted(times), madeForKids=kids,
                               channelId=channel["id"] if channel else None)
            if enabled:
                ws.state["settings"].update(youtubeEnabled=False, autoUpload=False)
            self.next_check = None
            self.error = ""
            self.message = "하루 두 편 자동 예약을 켰습니다." if enabled else "신규 쇼츠 자동 예약을 중지했습니다."
            ws.save()
        return self.message

    def pause(self):
        self.config["enabled"] = False
        self.message = "신규 쇼츠 자동 예약을 중지했습니다."
        self.error = ""
        self.workspace.save()
        return self.message

    def command(self, value):
        action, category, count = parse_command(value)
        with self.workspace.lock:
            if action == "pause":
                return self.pause()
            if action == "status":
                status = self.snapshot()
                return f"오늘 공개 예약 완료 {status['scheduledToday']}/2편 · 준비 중 {status['pendingToday']}편"
            if action == "today" and not self.active():
                raise ValueError("오늘 예약을 준비하려면 하루 두 편 자동 예약을 먼저 켜세요.")
            return self.submit(action, category, count)

    def submit(self, action, category=None, count=0):
        channel = self.channel()
        if not self.workspace.local or not channel:
            raise ValueError("트렌드 검색은 YouTube 채널 연결 후 사용할 수 있습니다.")
        if self.busy:
            return "기존 쇼츠 작업을 처리하고 있습니다."
        self.busy = True
        self.error = ""
        self.message = "최근 YouTube 소재를 확인하고 있습니다."
        self.worker.submit(self.run, action, category, count, channel["id"])
        return self.message

    def available(self, now, today=False):
        booked = {(video["shortDay"], video["shortSlot"]) for video in self.workspace.state["videos"]
                  if "shortDay" in video and video.get("uploadChannel") == self.config["channelId"]}
        occupied = {video.get("publishAt") for video in self.workspace.state["videos"]
                    if video.get("uploadChannel") == self.config["channelId"]}
        return [(index, stamp) for index, stamp in upcoming(now, self.config["times"], today)
                if (stamp.date().isoformat(), index) not in booked and stamp.isoformat() not in occupied]

    def run(self, action, category, count, channel_id):
        ws = self.workspace
        try:
            now = self.now()
            slots = []
            if action in {"auto", "today"}:
                with ws.lock:
                    if not self.active() or self.config["channelId"] != channel_id:
                        return
                    slots = self.available(now, action == "today")
                    if not slots:
                        self.message = "준비할 수 있는 공개 시간이 없거나 이미 예약 작업이 있습니다."
                        return
            cache_key = (channel_id, category)
            cached = self.cache.get(cache_key)
            if cached and now - cached[0] < CACHE_AGE:
                found = cached[1]
            else:
                found = discover(ws.youtube.credentials_for(channel_id), now, category)
                self.cache[cache_key] = (now, found)
            with ws.lock:
                channel = self.channel()
                if not channel or channel["id"] != channel_id:
                    self.message = "연결된 채널이 바뀌어 작업을 중지했습니다."
                    return
                self.results = found[:6]
                if action == "scan":
                    self.message = f"필터를 통과한 소재 {len(found)}개를 찾았습니다."
                    return
                if slots:
                    if not self.active() or self.config["channelId"] != channel_id:
                        self.message = "자동 예약이 중지됐습니다."
                        return
                    slots = self.available(self.now(), action == "today")
                    count = len(slots)
                picks = pick_sources(found, ws.state["videos"], count)
                if not picks:
                    self.message = "조건을 통과한 새 소재가 없어 다음 검색에서 다시 확인합니다."
                    return
                render_ids = []
                for index, source in enumerate(picks):
                    video = ws.add_video(make_short(source))
                    if slots:
                        slot, stamp = slots[index]
                        video.update(shortDay=stamp.date().isoformat(), shortSlot=slot, autoUpload=True,
                                     madeForKids=self.config["madeForKids"], uploadChannel=channel_id,
                                     publishAt=stamp.isoformat(), shortAttempts=1,
                                     shortRetryAt=(now + RETRY_INTERVAL).isoformat())
                    video["status"] = "rendering"
                    render_ids.append(video["id"])
                ws.save()
                for video_id in render_ids:
                    ws.workers.submit(ws.render, video_id)
                self.message = f"쇼츠 {len(render_ids)}편을 제작 대기열에 추가했습니다."
                if len(picks) < count:
                    self.message += " 남은 편은 새 소재가 확보되면 준비합니다." if slots else " 나머지는 중복 없는 소재가 부족합니다."
        except Exception as exc:
            with ws.lock:
                self.error = str(exc) if isinstance(exc, RuntimeError) else "트렌드 소재를 확인하지 못했습니다."
        finally:
            with ws.lock:
                self.busy = False

    def can_upload(self, video):
        return (self.workspace.local and self.active() and video.get("uploadChannel") == self.config["channelId"]
                and datetime.fromisoformat(video["publishAt"]) > self.now() + timedelta(minutes=1))

    def tick(self, now):
        ws = self.workspace
        with ws.lock:
            if not ws.local or not self.active():
                return
            for video in ws.state["videos"]:
                if ("shortDay" not in video or not video.get("autoUpload") or video["status"] not in {"draft", "ready"}
                        or video.get("shortAttempts", MAX_ATTEMPTS) >= MAX_ATTEMPTS
                        or (video["status"] == "draft" and not video.get("error")) or not self.can_upload(video)
                        or now < datetime.fromisoformat(video["shortRetryAt"])):
                    continue
                video["shortAttempts"] += 1
                video["shortRetryAt"] = (now + RETRY_INTERVAL).isoformat()
                ws.save()
                if video["status"] == "draft":
                    ws.queue_render(video["id"])
                else:
                    try:
                        ws.queue_upload(video["id"], video["madeForKids"], video["publishAt"], automatic=True)
                    except (RuntimeError, ValueError) as exc:
                        video["error"] = str(exc)
                        ws.save()
            if not self.busy and (self.next_check is None or now >= self.next_check) and self.available(now):
                self.next_check = now + CHECK_INTERVAL
                self.submit("auto")
