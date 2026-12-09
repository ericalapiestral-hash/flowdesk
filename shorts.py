"""Discover scoped YouTube topics and manage two original Shorts per day."""
import re
import unicodedata
from html import unescape
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlencode

from youtube import API, access_token, request_json
from shorts_research import (MIN_VIEWS, in_window, marked_short, observe_covers, production_plan,
                             profile, subject_terms)

TOPICS = {
    "game": ("게임", "20", "게임|게임 공략|게임 챌린지|페이커|마인크래프트|로블록스"),
    "meme": ("밈", "23", "유행 밈|요즘 밈|밈 챌린지"),
    "trend": ("트렌드", "24", "편집 챌린지|착시|댄스 챌린지|챌린지|화면 전환"),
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
    "game": re.compile(r"게임|플레이|공략|스피드런|페이커|마인크래프트|로블록스|리그\s*오브\s*레전드|게임팁|gameplay|gaming|speedrun", re.I),
    "meme": re.compile(r"밈|유행어|드립|meme", re.I),
    "trend": re.compile(r"챌린지|편집|착시|유행|challenge|transition", re.I),
}
COMMANDS = {
    "인기 쇼츠 분석": ("scan", None, 0),
    "요즘 쇼츠 분석": ("scan", None, 0),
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
CACHE_AGE = timedelta(hours=4)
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
    title = " ".join(unescape(str(snippet.get("title", ""))).split())
    description = unescape(str(snippet.get("description", "")))
    channel = " ".join(str(snippet.get("channelTitle", "")).split())
    text = " ".join([title, description, channel, *(str(tag) for tag in (snippet.get("tags") or []))])
    video_id = item.get("id", "")
    if (not isinstance(video_id, str) or not re.fullmatch(r"[\w-]{11}", video_id, re.ASCII)
            or not title or not channel or snippet.get("categoryId") != TOPICS[category][1] or blocked(text)
            or not POSITIVE_CONTEXT[category].search(text) or not re.search(r"[가-힣]", title)
            or snippet.get("liveBroadcastContent") in {"live", "upcoming"} or not marked_short(snippet, video_id)):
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
    thumbnail = (snippet.get("thumbnails") or {}).get("high") or {}
    return {
        "videoId": video_id, "category": category, "title": title[:120], "channel": channel[:100],
        "channelId": snippet.get("channelId") or channel[:100], "duration": duration,
        "terms": subject_terms(title, [str(tag) for tag in (snippet.get("tags") or [])][:12]),
        "thumbnail": thumbnail.get("url") or "",
        "views": views, "publishedAt": snippet["publishedAt"], "score": views / (12 + age) ** 0.6,
    }


def discover(credentials, now, category=None):
    token = access_token(credentials)
    matches = {}
    categories = (category,) if isinstance(category, str) else (category or TOPICS)
    for name in categories:
        _, category_id, query = TOPICS[name]
        params = {
            "part": "snippet", "type": "video", "order": "viewCount", "maxResults": 50,
            "regionCode": "KR", "relevanceLanguage": "ko", "safeSearch": "strict",
            "videoCategoryId": category_id, "videoDuration": "short",
            "publishedAfter": api_time(now - timedelta(days=7)),
            "q": query + " " + " ".join(f"-{term}" for term in SEARCH_EXCLUSIONS),
        }
        for _ in range(2):
            response = api_get("search", params.copy(), token)
            for item in response.get("items", []):
                snippet = item.get("snippet") or {}
                if blocked(unescape(" ".join(str(snippet.get(key, "")) for key in ("title", "description", "channelTitle")))):
                    continue
                video_id = (item.get("id") or {}).get("videoId", "")
                if isinstance(video_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    matches.setdefault(video_id, name)
            if not (page := response.get("nextPageToken")) or page == params.get("pageToken"):
                break
            params["pageToken"] = page
    results = []
    ids = list(matches)
    for start in range(0, len(ids), 50):
        details = api_get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[start:start + 50])}, token)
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
        popular = [item for item in eligible if item["views"] >= MIN_VIEWS]
        eligible = popular or eligible
        item = next((item for item in eligible if item["category"] not in recent_categories), eligible[0])
        picked.append(item)
        seen_ids.add(item["videoId"])
        seen_titles.add(text_key(item["title"]))
        recent_categories.add(item["category"])
    return picked


STORIES = {
    "dance": (
        ("같은 동작, 다른 박자", "손을 드는 똑같은 동작도 어느 박자에 멈추느냐에 따라 느낌이 달라져요."),
        ("첫 박에 멈추기", "손을 들고 하나", "카운트를 하나, 둘 세면서 첫 박에 손을 들어 멈춰요."),
        ("둘째 박에 멈추기", "한 박 쉬고 손 들기", "다음에는 첫 박을 비워요. 둘째 박에 같은 손을 들어 보세요."),
        ("달라진 건 타이밍", "손의 위치는 같아요", "손의 높이는 똑같지만 쉬는 자리가 달라졌죠. 이번에는 두 박을 바꿔 따라 해 보세요."),
    ),
    "chat": (
        ("한 글자로 달라지는 답장", "같은 질문에 답장 한 글자만 바꿔 볼게요."),
        ("“뭐 해?”라고 물었어요", "첫 답장은 ‘일해’", "친구가 뭐 하냐고 물어요. 첫 답장은 일해, 두 글자예요."),
        ("두 번째 답장은 ‘일해?’", "물음표 하나 추가", "끝에 물음표 하나를 붙여 보세요. 일해? 이번에는 질문을 돌려줬죠."),
        ("말투를 바꾼 한 글자", "내용은 그대로, 말끝만 다르게", "두 답장을 소리 내어 읽어 보세요. 물음표 하나로 두 사람의 역할까지 바뀌었어요."),
    ),
    "build": (
        ("세 블록으로 만드는 실루엣", "블록 세 개로 모양을 얼마나 바꿀 수 있을까요?"),
        ("한 줄로 쌓기", "같은 블록 세 개", "첫 번째에는 같은 블록 세 개를 옆으로 붙여 놓아요."),
        ("한 칸 위로", "끝 블록 하나만 옮기기", "이번에는 끝 블록을 가운데 블록 위에 올려 보세요."),
        ("같은 수, 다른 윤곽", "위치 하나가 만든 차이", "블록 수는 여전히 셋이죠. 위치 하나로 납작한 선이 계단 모양으로 바뀌었어요."),
    ),
    "reaction": (
        ("표정이 바뀌는 순간", "표정 두 개를 겹쳐 보면 작은 움직임이 눈에 들어와요."),
        ("첫 표정을 기억해요", "눈썹과 입꼬리 중 한 곳", "첫 얼굴에서는 눈썹과 입꼬리를 함께 봐 주세요."),
        ("두 번째 얼굴", "어디가 먼저 움직였을까요?", "두 번째 얼굴이에요. 눈썹과 입꼬리 중 어디가 움직였나요?"),
        ("눈썹이 먼저", "입꼬리는 같은 높이", "두 얼굴에서 입꼬리는 같은 자리에 있어요. 왼쪽 눈썹만 올라갔죠."),
    ),
    "wordgame": (
        ("다음 단어를 떠올려요", "하나의 단어가 다음 단어를 어디까지 데려갈까요?"),
        ("첫 단어는 사과", "사과에서 떠오르는 것", "첫 단어는 사과예요. 곧바로 떠오르는 단어 하나를 골라요."),
        ("제 선택은 나무", "사과가 자라는 곳", "저는 나무를 골랐어요. 사과가 자라는 곳을 떠올렸거든요."),
        ("나무에서 그늘로", "세 단어를 잇는 나만의 이유", "나무에서 그늘까지 이어졌어요. 같은 사과로 시작한 여러분의 세 단어는 뭔가요?"),
    ),
    "game": (
        ("조작 하나만 바꿔 보세요", "조작 하나만 바꿔 보면, 어떤 동작이 차이를 만드는지 보여요."),
        ("같은 위치에서 시작", "같은 지점 · 같은 상황", "예를 들어, 두 번 모두 같은 위치와 같은 상황에서 시작해요."),
        ("두 번째에는 한 번만", "입력 타이밍만 바꿔 보기", "두 번째 시도에선 버튼을 누르는 타이밍만 바꿔 봐요."),
        ("전후를 한 화면에", "바뀐 결과 하나만 비교", "두 장면을 붙여 보면, 어떤 입력이 결과를 바꿨는지 더 잘 보여요."),
    ),
    "update": (
        ("패치 전후, 한 장면으로", "업데이트가 체감되는지 궁금하면 같은 장면을 두 번 보면 돼요."),
        ("패치 전 장면", "같은 버튼을 한 번만", "예시로, 같은 위치에서 같은 버튼을 한 번 눌러 봐요."),
        ("패치 후 장면", "첫 반응까지 걸리는 시간", "다음엔 설정을 그대로 두고 첫 반응이 나오는 순간을 비교해요."),
        ("차이만 남기기", "비교할 동작은 하나면 충분", "비교할 동작이 하나면, 무엇이 달라졌는지 훨씬 잘 보여요."),
    ),
    "meme": (
        ("반전은 한 박자 뒤에", "같은 대사라도 반전 컷을 보여주는 타이밍에 따라 느낌이 달라져요."),
        ("“5분만 쉴게”", "첫 컷은 평범하게", "예를 들어 첫 컷에서, 오 분만 쉰다고 말해요."),
        ("다음 컷은 내일 아침", "한 박자 쉰 뒤 반전", "잠깐 쉬고 다음 컷. 알람을 보니 벌써 내일 아침이에요."),
        ("설정 한 컷, 반전 한 컷", "반전 앞에 짧은 쉼", "같은 농담이라도 반전 앞을 한 박자 비워 보세요."),
    ),
    "trend": (
        ("컷이 매끄럽게 이어지는 이유", "컷을 바꿔도 화면이 이어져 보이는 건, 시선이 같은 곳에 있기 때문이에요."),
        ("첫 컷에서 시선 고정", "인물을 중앙에 둬 보세요", "예를 들어, 첫 컷에서 인물을 화면 한가운데에 둬요."),
        ("다음 컷도 같은 자리", "컷이 바뀌어도 위치는 그대로", "장면을 바꿀 때 인물을 같은 자리에 두면, 시선이 튀지 않아요."),
        ("위치와 움직임 맞추기", "전환 전후를 나란히 확인", "편집할 때 전환 앞뒤를 멈추고, 위치와 움직임이 이어지는지 확인해 보세요."),
    ),
    "illusion": (
        ("처음 본 모양이 전부일까?", "착시는 첫눈에 본 모양과 다시 본 모양이 다르게 느껴지는 데서 시작해요."),
        ("첫눈에 본 모양", "가운데의 원에 시선 고정", "예를 들어 화면 한가운데의 원만 잠깐 봐요."),
        ("이번에는 주변을 보기", "같은 원, 다른 주변", "이제 원은 그대로 두고, 주변의 선이나 도형으로 시선을 옮겨 봐요."),
        ("시선이 바뀌는 순간", "어느 쪽이 먼저 보였나요?", "모양이 바뀐 것처럼 느껴졌다면, 처음 어디에 시선을 뒀는지 떠올려 보세요."),
    ),
}


def story_theme(category, topic):
    if category == "game":
        if re.search(r"반응|리액션|표정", topic):
            return "reaction"
        if re.search(r"단어|연상어|끝말잇기", topic):
            return "wordgame"
        if re.search(r"건축|블록|마인크래프트|마크\s", topic):
            return "build"
        if re.search(r"업데이트|패치", topic):
            return "update"
    if category == "trend":
        if "착시" in topic:
            return "illusion"
        if re.search(r"댄스|안무|춤|프리티걸|댄챌|dance|박자", topic, re.I):
            return "dance"
    if category == "meme" and re.search(r"채팅|답장|카톡|메시지|단톡", topic):
        return "chat"
    return category


def planned_short(source, plan, theme):
    hook, before, after, payoff = STORIES[theme]
    subject = plan["subject"]
    style = plan["style"]
    openings = {
        "question": ("어디가 달라졌을까요?", "어디가 달라졌는지 한번 찾아보세요."),
        "comparison": ("두 장면, 한 가지 차이", "두 장면을 나란히 보세요. 한 가지만 바꿀 거예요."),
        "steps": ("세 컷으로 따라 하기", "세 컷이면 따라 할 수 있어요. 첫 번째부터 볼게요."),
        "challenge": ("공개 전에 맞혀 보세요", "마지막 장면이 나오기 전에 답을 하나 골라 보세요."),
        "reveal": (payoff[0], "결과부터 보여드릴게요. 여기까지 어떻게 왔을까요?"),
        "moment": (hook[0], "눈여겨볼 순간은 딱 하나예요."),
        "story": (hook[0], hook[1]),
    }
    title, opening = openings[style]
    if theme == "reaction" and style == "question":
        title, opening = "눈썹일까, 입꼬리일까?", "두 얼굴 사이에서 딱 한 곳이 달라져요. 어디일까요?"
    elif theme == "wordgame" and style in {"question", "challenge"}:
        title, opening = "사과 다음은 뭘까요?", "사과에서 시작해요. 다음 단어를 먼저 떠올려 보세요."

    def scene(label, headline, caption, narration, visual):
        return {"label": label, "headline": headline, "caption": caption, "text": narration,
                "visual": visual, "kicker": f"{subject} · 오리지널 예시"}

    introduction = f"{subject} 리액션에서 아이디어를 얻은 표정 퀴즈예요." if theme == "reaction" else f"오늘의 소재, {subject}."
    start = scene("오프닝", title, subject, f"{introduction} {opening}", "result" if style == "reveal" else "hook")
    first = scene("첫 장면", *before, "before")
    second = scene("두 번째 장면", *after, "after")
    end = scene("마무리", *payoff, "result")
    if style == "steps":
        for i, beat in enumerate((first, second, end), 1):
            beat["headline"] = f"{i}. {beat['headline']}"
    seconds = plan["targetSeconds"]
    if seconds <= 18:
        # A three-cut version combines the second observation with the answer.
        end["text"] = after[2] + " " + payoff[2] if theme == "wordgame" else payoff[2]
        scenes = [start, first, end]
    else:
        scenes = [start, first, second, end]
        if seconds >= 25:
            pause = ("답을 정해 보세요", "다음 컷에서 확인", "여기서 잠깐. 어떤 차이를 발견했는지 머릿속에 답을 정해 보세요.")
            if style in {"steps", "story", "reveal"}:
                pause = ("첫 장면 다시 보기", before[1], f"처음 장면을 한 번 더 볼게요. {before[2]}")
            scenes.insert(-1, scene("다시 보기", *pause, "before"))
        if seconds >= 37:
            scenes.insert(1, scene("관찰 포인트", hook[0], before[1], hook[1], "source"))
            scenes.insert(-1, scene("나란히 비교", before[0] + " / " + after[0], after[1],
                                    f"{before[0]}. 그리고 {after[0]}. 순서대로 다시 보면 어떻게 이어지는지 보여요.", "result"))
    tag = TOPICS[source["category"]][0]
    return {
        "topic": subject, "title": f"{subject} · {title}"[:100], "format": "short", "scenes": scenes,
        "shortSource": source, "productionPlan": plan, "storyTheme": theme, "categoryId": TOPICS[source["category"]][1],
        "description": f"{subject}\n{payoff[2]}\n\n참고 소재 · {source['channel']}\nhttps://youtu.be/{source['videoId']}\n\n#Shorts #{tag}",
    }


def make_short(source, plan=None):
    category = source["category"]
    label = TOPICS[category][0]
    topic = source["title"].strip(" #!.?")[:54]
    theme = story_theme(category, topic)
    if plan:
        return planned_short(source, plan, theme)
    hook, before, after, payoff = STORIES[theme]
    title = f"{hook[0]} · {topic}"
    ref = f"https://youtu.be/{source['videoId']}"
    scenes = [
        {"label": "오프닝", "headline": hook[0], "caption": hook[0], "text": hook[1], "visual": "hook"},
        {"label": "소재 소개", "headline": "오늘의 소재", "caption": topic,
         "text": f"오늘 소재는 {topic}. 이 주제로 짧은 예시를 볼게요.",
         "kicker": f"참고 영상 · {source['channel']}", "visual": "source"},
    ]
    for (headline, caption, narration), visual, scene_label in zip(
        (before, after, payoff), ("before", "after", "result"), ("비교 포인트", "두 번째 장면", "한 줄 정리")
    ):
        scenes.append({"label": scene_label, "headline": headline, "caption": caption,
                       "text": narration, "kicker": "해설을 위한 예시", "visual": visual})
    return {
        "topic": topic, "title": title[:100], "format": "short", "scenes": scenes,
        "categoryId": TOPICS[category][1], "shortSource": source,
        "description": f"{topic}\n{payoff[2]}\n\n참고 영상 · {source['channel']}\n{ref}\n\n#Shorts #{label}",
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
        self.busy = False
        self.message = ""
        self.error = ""
        self.next_check = None

    def channel(self):
        return self.workspace.youtube.public_state()["channel"]

    def active(self):
        channel = self.channel()
        return self.config["enabled"] and channel and channel["id"] == self.config["channelId"]

    def studies(self, channel_id):
        saved = self.workspace.state.get("shortsResearch", {})
        return saved.get("groups", {}) if channel_id and saved.get("channelId") == channel_id else {}

    def plan_for_remake(self, video):
        if plan := video.get("productionPlan"):
            return plan
        source = video.get("shortSource")
        channel = self.channel()
        if source and channel:
            study = self.studies(channel["id"]).get(source["category"])
            if study and self.now() - datetime.fromisoformat(study["checkedAt"]) < CACHE_AGE:
                return production_plan(source, study["profile"])
        return None

    def snapshot(self):
        now = self.now()
        today = now.date().isoformat()
        videos = self.workspace.state["videos"]
        slots = [video for video in videos if video.get("shortDay") == today and video.get("uploadChannel") == self.config["channelId"]]
        channel = self.channel()
        reports = {name: study["profile"] for name, study in self.studies(channel and channel["id"]).items()
                   if now - datetime.fromisoformat(study["checkedAt"]) < timedelta(days=7)}
        return {
            **self.config, "busy": self.busy, "message": self.message, "error": self.error, "reports": reports,
            "candidates": [{**s, "category": name} for name, group in reports.items() for s in group["examples"][:2]],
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
        self.message = "최근 7일의 인기 쇼츠를 확인하고 있습니다."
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
            categories = [category] if category else list(TOPICS)
            with ws.lock:
                previous = self.studies(channel_id)
                cached = {name: previous[name] for name in categories if name in previous and
                          timedelta(0) <= now - datetime.fromisoformat(previous[name]["checkedAt"]) < CACHE_AGE}
            missing = [name for name in categories if name not in cached]
            fresh = discover(ws.youtube.credentials_for(channel_id), now, missing) if missing else []
            studies = {}
            found = []
            repeated = {}
            for name in categories:
                if name in cached:
                    checked = cached[name]["checkedAt"]
                    items = [item for item in cached[name]["items"] if in_window(item, now)]
                else:
                    checked = now.isoformat()
                    items = [item for item in fresh if item["category"] == name and in_window(item, now)]
                    observe_covers(items)
                studies[name] = {"checkedAt": checked, "items": items, "profile": profile(items, checked)}
                repeated[name] = {row["term"] for row in studies[name]["profile"]["terms"]}
                found.extend(items)

            def priority(item):
                terms = item.get("terms") or subject_terms(item["title"])
                return (item["views"] >= MIN_VIEWS, not repeated[item["category"]].isdisjoint(terms), item["score"])

            found.sort(key=priority, reverse=True)
            with ws.lock:
                channel = self.channel()
                if not channel or channel["id"] != channel_id:
                    self.message = "연결된 채널이 바뀌어 작업을 중지했습니다."
                    return
                ws.state["shortsResearch"] = {"channelId": channel_id, "groups": {**self.studies(channel_id), **studies}}
                ws.save()
                if action == "scan":
                    high = sum(study["profile"]["popularCount"] for study in studies.values())
                    self.message = f"최근 7일 쇼츠 후보 {len(found)}편 중 조회수 1만 회 이상 {high}편을 확인했습니다."
                    return
                if slots:
                    if not self.active() or self.config["channelId"] != channel_id:
                        self.message = "자동 예약이 중지됐습니다."
                        return
                    slots = self.available(self.now(), action == "today")
                    count = len(slots)
                picks = pick_sources(found, ws.state["videos"], count)
                if not picks:
                    self.message = "조건에 맞는 중복 없는 새 소재가 확보되면 제작합니다."
                    return
                render_ids = []
                for index, source in enumerate(picks):
                    plan = production_plan(source, studies[source["category"]]["profile"])
                    video = ws.add_video(make_short(source, plan))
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
