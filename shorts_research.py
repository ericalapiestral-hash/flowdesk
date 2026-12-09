"""Observable title, duration and cover patterns in a recent popular Shorts sample."""
import colorsys
import re
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import BytesIO
from statistics import median
from urllib.request import Request, urlopen

from PIL import Image

MIN_VIEWS = 10_000
SAMPLE_SIZE = 20
COVER_LIMIT = 6
STYLES = {
    "comparison": ("비교형", r"전후|비교|대결|차이|원본.{0,4}반전|(?:^|\s)(?:vs\.?|전\s*후)(?:\s|$)"),
    "steps": ("목록형", r"\d+\s*(?:가지|단계|위\b|선\b)|(?:두|세|네)\s*가지|top\s*\d|순위"),
    "question": ("질문형", r"[?？]|어떻게|무엇|왜\s|일까|할까|될까|나요\b|는 이유"),
    "challenge": ("도전형", r"챌린지|도전|맞혀|맞춰\s*보|맞히기|challenge"),
    "reveal": ("반전형", r"반전|알고\s*보니|알고\s*보면|결말|마지막에|뜻밖"),
    "moment": ("순간 포착형", r"순간|장면|하이라이트|리액션|반응|명장면|하자마자|했을 때"),
}
STYLE_LABELS = {key: label for key, (label, _) in STYLES.items()}
STYLE_LABELS["story"] = "상황 소개형"
PALETTE_LABELS = {"warm": "따뜻한 색", "cool": "차가운 색", "neutral": "무채색"}
SHORT_TAG = re.compile(r"(?:^|[^\w])#(?:shorts?|youtubeshorts|ytshorts|쇼츠|숏츠|유튜브쇼츠)(?![\w])", re.I)
KEYWORDS = re.compile(r"[가-힣A-Za-z0-9][가-힣A-Za-z0-9+]{1,27}")
STOP_TERMS = set("""
게임 게임팁 게이밍 쇼츠 숏츠 유튜브쇼츠 유튜브 shorts short ytshorts youtubeshorts
gaming game games gameplay 밈 meme memes 트렌드 유행 유행하는 최신 요즘 챌린지 challenge
영상 편집 하이라이트 꿀팁 공략 모음 모아보기 추천 한국 코미디 도전 업데이트 shortsfeed
오늘 이번 진짜 그냥 대박 레전드 역대급 처음 마지막 이유 순간 장면 반전 플레이 방법 가장
반응 리액션 결과 비교 도전하기 공개 사람들이 이렇게 바로 정말 결국 하는 되는 보는 있는
""".split())


def title_style(title):
    plain = unicodedata.normalize("NFKC", re.sub(r"#[\w]+", " ", title)).casefold()
    return next((key for key, (_, pattern) in STYLES.items() if re.search(pattern, plain)), None)


def subject_terms(title, tags=()):
    terms = []
    for word in KEYWORDS.findall(" ".join([title, *tags])):
        word = unicodedata.normalize("NFKC", word).casefold()
        if len(word) > 3:
            word = re.sub(r"(?:에게|에서|으로|이랑|처럼|보다|으로는)$", "", word)
        if (len(word) < 2 or word in STOP_TERMS or word.isdigit() or word in terms
                or re.fullmatch(r"\d+(?:초|분|위|탄|편|가지|단계)", word)):
            continue
        terms.append(word)
        if len(terms) == 12:
            break
    return terms


def marked_short(snippet, video_id):
    tags = [str(tag).strip(" #").casefold() for tag in (snippet.get("tags") or [])]
    text = unicodedata.normalize("NFKC", f'{snippet.get("title", "")} {snippet.get("description", "")}')
    thumbnails = snippet.get("thumbnails") or {}
    for size in ("high", "standard", "maxres"):
        image = thumbnails.get(size) or {}
        w, h = image.get("width"), image.get("height")
        if isinstance(w, int) and isinstance(h, int) and 0 < w < h:
            return True
    return (bool(SHORT_TAG.search(text))
            or any(tag in {"shorts", "short", "youtubeshorts", "ytshorts", "쇼츠", "숏츠", "유튜브쇼츠"} for tag in tags)
            or bool(re.search(r"(?:https?://)?(?:www\.|m\.)?youtube\.com/shorts/" + re.escape(video_id) + r"(?![\w-])", text)))


def top_sample(sources):
    chosen = []
    per_channel = Counter()
    for item in sorted(sources, key=lambda s: (-s["views"], s["videoId"])):
        channel = item.get("channelId") or item["channel"]
        if item["views"] >= MIN_VIEWS and per_channel[channel] < 2:
            chosen.append(item)
            per_channel[channel] += 1
        if len(chosen) == SAMPLE_SIZE:
            break
    return chosen


def cover_palette(image):
    width, height = image.size
    # Use the centre of the cover so letterboxing and borders do not decide its colour.
    area = image.crop((width // 4, height // 6, width * 3 // 4, height * 5 // 6))
    thumbnail = area.convert("RGB").resize((32, 32))
    counts = Counter()
    pixels = iter(thumbnail.tobytes())
    for r, g, b in zip(pixels, pixels, pixels):
        hue, saturation, value = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if saturation >= 0.28 and value >= 0.18:
            counts["warm" if hue < 0.18 or hue >= 0.86 else "cool"] += 1
    return counts.most_common(1)[0][0] if counts.total() >= 180 else "neutral"


def read_cover(item):
    # Only a thumbnail supplied by the Data API for this video is eligible.
    url = item["thumbnail"]
    allowed = r"https://i\.ytimg\.com/(?:vi|vi_webp)/" + re.escape(item["videoId"]) + r"/[\w-]+\.(?:jpg|webp)"
    if not re.fullmatch(allowed, url):
        return None
    try:
        with urlopen(Request(url), timeout=4) as response:
            data = response.read(1_000_001)
        if len(data) > 1_000_000:
            return None
        with Image.open(BytesIO(data)) as image:
            if max(image.size) <= 2048:
                return cover_palette(image)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    return None


def observe_covers(sources):
    selected = [s for s in top_sample(sources) if s.get("thumbnail")][:COVER_LIMIT]
    if selected:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for item, palette in zip(selected, pool.map(read_cover, selected)):
                if palette:
                    item["palette"] = palette


def in_window(source, now):
    try:
        published = datetime.fromisoformat(source["publishedAt"].replace("Z", "+00:00"))
        hours = (now - published).total_seconds() / 3600
        return 0 <= hours <= 168
    except (KeyError, ValueError, TypeError, OverflowError):
        return False


def profile(sources, checked_at):
    sample = top_sample(sources)
    styles, colors = Counter(), Counter()
    style_channels, term_channels, color_channels = defaultdict(set), defaultdict(set), defaultdict(set)
    channels = set()
    durations = []
    for item in sample:
        channel = item.get("channelId") or item["channel"]
        channels.add(channel)
        style = title_style(item["title"])
        if style:
            styles[style] += 1
            style_channels[style].add(channel)
        for term in item.get("terms") or subject_terms(item["title"]):
            term_channels[term].add(channel)
        if item.get("palette") in PALETTE_LABELS:
            colors[item["palette"]] += 1
            color_channels[item["palette"]].add(channel)
        if seconds := item.get("duration"):
            durations.append(seconds)
    # A sole creator or a tie is not evidence of a common opening.
    supported = [s for s in styles if len(style_channels[s]) >= 2]
    supported.sort(key=lambda s: (styles[s], len(style_channels[s])), reverse=True)
    style = supported[0] if supported and len(sample) >= 3 else None
    if style and len(supported) > 1 and styles[style] == styles[supported[1]]:
        style = None
    common = sorted(((term, len(creators)) for term, creators in term_channels.items() if len(creators) >= 2),
                    key=lambda pair: -pair[1])
    palette, n_color = colors.most_common(1)[0] if colors else (None, 0)
    if len(color_channels[palette]) < 2 or n_color * 2 <= colors.total():
        palette = None
    # Include evidence for the chosen opening even when the top-viewed video has a different style.
    examples = sorted(sample, key=lambda item: bool(style and title_style(item["title"]) == style), reverse=True)
    return {
        "checkedAt": checked_at, "candidateCount": len(sources),
        "popularCount": sum(s["views"] >= MIN_VIEWS for s in sources), "sampleSize": len(sample),
        "channelCount": len(channels), "style": style, "styleLabel": STYLE_LABELS.get(style),
        "styleCount": styles[style], "styleCounts": {STYLE_LABELS[k]: v for k, v in styles.most_common()},
        "medianSeconds": round(median(durations)) if durations else None,
        "terms": [{"term": t, "channels": n} for t, n in common[:4]],
        "palette": palette, "paletteLabel": PALETTE_LABELS.get(palette), "coverCount": colors.total(),
        "examples": [{key: s[key] for key in ("videoId", "title", "channel", "views", "duration") if key in s}
                     for s in examples[:3]],
    }


def production_plan(source, group):
    measured = group["sampleSize"] >= 3 and group["channelCount"] >= 2
    median_seconds = group["medianSeconds"] if measured else None
    style = group["style"] or title_style(source["title"]) or "story"
    own_terms = source.get("terms") or subject_terms(source["title"])
    repeated = next((item["term"] for item in group["terms"] if item["term"] in own_terms), None)
    subject = repeated or " ".join(own_terms[:2]) or {"game": "게임", "meme": "밈", "trend": "편집"}[source["category"]]
    return {"style": style, "styleLabel": STYLE_LABELS[style], "commonStyle": bool(group["style"]),
            "subject": subject[:26], "targetSeconds": max(12, min(60, median_seconds or 25)),
            "medianSeconds": median_seconds, "palette": group["palette"], "paletteLabel": group["paletteLabel"],
            "sampleSize": group["sampleSize"], "channels": group["channelCount"], "checkedAt": group["checkedAt"]}
