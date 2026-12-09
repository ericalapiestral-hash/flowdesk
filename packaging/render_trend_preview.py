"""Build a reproducible release preview from a dated public chart snapshot."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shorts import make_short
from shorts_research import production_plan, profile
from studio import render_video


# Public cumulative counts in the December 8, 2026 Playboard Korean gaming Shorts chart.
# https://playboard.co/chart/short/most-viewed-gaming-videos-in-south-korea-daily
# The chart snapshot does not provide durations or cover colours. The preview uses the defaults.
REFERENCES = [
    ("z4L-yTj9Pik", "페이커 역사상 가장 리액션이 컸던 순간 ?", "티모준위", 2191496),
    ("mavJ6oAfgfI", "천상계 제드 장인 상대로 강의 찍는 페이커", "롤 GOAT", 1414780),
    ("vAKbQbZzOC4", "요리보다 동료들이 맛잇는 게임", "연상어 게임", 696050),
]


def main():
    if sys.platform == "win32":
        tools = ROOT / "build" / "backend" / "tools"
        os.environ.update(FLOWDESK_FFMPEG=str(tools / "ffmpeg.exe"),
                          FLOWDESK_VIDEO_FONT=str(tools / "NotoSansCJKkr-Regular.otf"),
                          FLOWDESK_VIDEO_FONT_BOLD=str(tools / "NotoSansCJKkr-Bold.otf"),
                          FLOWDESK_NARRATION_MODEL=str(tools / "voice"))
    sources = [dict(videoId=video_id, title=title, channel=channel, views=views, category="game")
               for video_id, title, channel, views in REFERENCES]
    study = profile(sources, "2026-12-09T21:30:00+09:00")
    plan = production_plan(sources[0], study)
    if plan["subject"] != "페이커" or plan["style"] != "question" or plan["commonStyle"]:
        raise RuntimeError("The chart's shared subject or its source-specific opening was not applied")
    video = make_short(sources[0], plan)
    destination = ROOT / "dist" / "FlowDesk-Shorts-Preview.mp4"
    destination.parent.mkdir(exist_ok=True)
    result = render_video(video, destination)
    if not result["narration"] or result["width"] != 1080 or result["height"] != 1920:
        raise RuntimeError("The trend preview must contain the narrated vertical edit")
    subprocess.run([os.getenv("FLOWDESK_FFMPEG") or "ffmpeg", "-nostdin", "-v", "error", "-xerror",
                    "-i", str(destination), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"], check=True)
    print(f"Decoded trend preview with Korean narration ({result['seconds']}s)")


if __name__ == "__main__":
    main()
