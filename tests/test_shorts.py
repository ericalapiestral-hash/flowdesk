import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import SEOUL, Workspace
from shorts import blocked, discover, make_short, parse_command, pick_sources, upcoming

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=SEOUL)
CHANNEL = {"id": "UC" + "s" * 22, "title": "쇼츠 시험 채널", "handle": "@flowtest"}
GAME = {"videoId": "g" * 11, "category": "game", "title": "협동 게임 업데이트 탐험",
        "channel": "게임 자료실", "views": 8300, "publishedAt": NOW.isoformat(), "score": 500}
MEME = {"videoId": "m" * 11, "category": "meme", "title": "요즘 밈 리믹스 챌린지",
        "channel": "밈 편집실", "views": 6800, "publishedAt": NOW.isoformat(), "score": 410}
TREND = {"videoId": "t" * 11, "category": "trend", "title": "착시 챌린지 모아보기",
         "channel": "편집 채널", "views": 5400, "publishedAt": NOW.isoformat(), "score": 330}


class SearchTests(unittest.TestCase):
    def test_provider_is_scoped_before_fetch_and_filtered_again_after_fetch(self):
        queries = []
        detailed_ids = []

        def search_item(video_id, title):
            return {"id": {"videoId": video_id}, "snippet": {"title": title}}

        disabled = "x" * 11
        hidden = "h" * 11
        long = "l" * 11
        old = "o" * 11

        def detail(video_id, title, category, description="", duration="PT56S", published=NOW):
            return {"id": video_id, "snippet": {"title": title, "categoryId": category, "description": description,
                     "channelTitle": "자료", "publishedAt": published.isoformat()}, "statistics": {"viewCount": "3400"},
                    "contentDetails": {"duration": duration}}

        def lookup(resource, params, token):
            if resource == "videos":
                detailed_ids.extend(params["id"].split(","))
                return {"items": [
                    detail(GAME["videoId"], GAME["title"], "20"),
                    detail(hidden, "협동 게임 챌린지", "20", "교​회 예 배 라이브"),
                    detail(long, "길이가 긴 게임 영화", "20", duration="PT4M"),
                    detail(old, "지난 달 게임 공략", "20", published=NOW - timedelta(days=10)),
                ]}
            queries.append(params)
            if params["videoCategoryId"] != "20":
                return {"items": []}
            return {"items": [
                search_item(disabled, "선 거 정치 뉴스 게임"),
                search_item(hidden, "협동 게임 챌린지"),
                search_item(long, "길이가 긴 게임 영화"),
                search_item(old, "지난 달 게임 공략"),
                search_item(GAME["videoId"], GAME["title"]),
            ]}

        with patch("shorts.access_token", return_value="test"), patch("shorts.api_get", side_effect=lookup):
            sources = discover({}, NOW)
        self.assertEqual({query["videoCategoryId"] for query in queries}, {"20", "23", "24"})
        for query in queries:
            self.assertEqual(query["safeSearch"], "strict")
            self.assertIn("-정치", query["q"])
            self.assertIn("-종교", query["q"])
            self.assertEqual(query["videoDuration"], "short")
        self.assertNotIn(disabled, detailed_ids)
        self.assertEqual([source["videoId"] for source in sources], [GAME["videoId"]])

    def test_commands_and_repeated_source_are_filtered(self):
        self.assertTrue(blocked("정​치 이야기와 갈 래 선 교"))
        self.assertEqual(parse_command("쇼츠 2개 만들어줘!"), ("make", None, 2))
        with self.assertRaises(ValueError):
            parse_command("종교 밈 쇼츠 만들기")
        with self.assertRaises(ValueError):
            parse_command("아무 검색어 + 명령 실행")
        self.assertEqual(pick_sources([GAME, MEME, TREND], [{"shortSource": GAME}], 2), [MEME, TREND])
        draft = make_short(GAME)
        self.assertEqual(draft["format"], "short")
        self.assertIn("https://youtu.be/" + GAME["videoId"], draft["description"])
        self.assertEqual(draft["scenes"][2]["label"], "비교 포인트")

    def test_missed_times_use_remaining_time_without_spilling_into_tomorrow(self):
        evening = NOW.replace(hour=20)
        slots = list(upcoming(evening, ["12:00", "19:00"], today=True))
        self.assertEqual(slots, [(0, evening.replace(minute=10)), (1, evening.replace(minute=25))])
        near_midnight = NOW.replace(hour=23, minute=55)
        self.assertEqual(list(upcoming(near_midnight, ["12:00", "19:00"], today=True)), [])


class ShortsSchedulerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Workspace(Path(directory.name))
        self.addCleanup(self.workspace.workers.shutdown)
        self.shorts = self.workspace.shorts
        self.addCleanup(self.shorts.worker.shutdown)
        self.shorts.now = lambda: NOW
        self.workspace.secrets.set("youtube", {
            "client_id": "desktop-test.apps.googleusercontent.com", "client_secret": "local_secret",
            "refresh_token": "local_refresh", "channel": CHANNEL,
        })

    def configure(self, times=("12:00", "19:00")):
        self.shorts.configure({"enabled": True, "times": list(times), "madeForKids": False, "channelId": CHANNEL["id"]})

    def test_two_slots_publish_and_cannot_duplicate_after_restart_or_time_change(self):
        self.configure()
        self.assertFalse(self.workspace.state["settings"]["youtubeEnabled"])
        uploads = {}

        def start(video, path, credentials):
            self.assertEqual(credentials["channel"]["id"], CHANNEL["id"])
            uploads[video["publishAt"]] = "v" * 10 + str(len(uploads))
            return video["publishAt"]

        with patch("shorts.discover", return_value=[GAME, MEME, TREND]) as discover, patch("app.seoul_now", return_value=NOW), patch(
            "app.render_video"
        ), patch("app.start_upload", side_effect=start), patch(
            "app.finish_upload", side_effect=lambda stamp, *_: {"id": uploads[stamp], "status": {"publishAt": stamp}}
        ):
            self.shorts.run("auto", None, 0, CHANNEL["id"])
            self.workspace.workers.shutdown()
            self.shorts.run("today", None, 0, CHANNEL["id"])
        videos = [video for video in self.workspace.state["videos"] if "shortDay" in video]
        self.assertEqual(len(videos), 2)
        self.assertEqual([video["status"] for video in videos], ["scheduled", "scheduled"])
        self.assertEqual({video["publishAt"][11:16] for video in videos}, {"12:00", "19:00"})
        self.assertEqual(self.shorts.snapshot()["scheduledToday"], 2)
        discover.assert_called_once()
        reopened = Workspace(self.workspace.data_dir)
        self.addCleanup(reopened.workers.shutdown)
        self.addCleanup(reopened.shorts.worker.shutdown)
        reopened.shorts.now = lambda: NOW
        reopened.shorts.configure({"enabled": True, "times": ["13:00", "20:00"], "madeForKids": False,
                                  "channelId": CHANNEL["id"]})
        self.assertEqual(reopened.shorts.available(NOW, today=True), [])

    def test_make_command_rejects_disallowed_topic_and_only_prepares_mp4(self):
        with patch("shorts.discover", return_value=[GAME, MEME, TREND]) as discover, patch(
            "app.render_video"
        ), patch("app.start_upload") as upload:
            with self.assertRaises(ValueError):
                self.shorts.command("정치 게임 쇼츠 만들기")
            discover.assert_not_called()
            self.shorts.command("쇼츠 두 편 만들기")
            self.shorts.worker.shutdown()
            self.workspace.workers.shutdown()
        prepared = [video for video in self.workspace.state["videos"] if video.get("shortSource")]
        self.assertEqual(len(prepared), 2)
        self.assertTrue(all(video["status"] == "ready" and "publishAt" not in video for video in prepared))
        upload.assert_not_called()

    def test_pause_prevents_queued_automatic_upload(self):
        self.configure()
        video = self.workspace.add_video(make_short(GAME))
        video.update(status="uploading", uploadChannel=CHANNEL["id"], shortAutoDispatch=True,
                     madeForKids=False, publishAt=(NOW + timedelta(hours=2)).isoformat())
        self.shorts.command("자동화 일시정지")
        with patch("app.start_upload") as upload:
            self.workspace.upload(video["id"])
            upload.assert_not_called()
        self.assertEqual(video["status"], "ready")
        self.assertFalse(json.loads(self.workspace.snapshot())["shorts"]["enabled"])

    def test_remake_failure_preserves_existing_mp4_for_review(self):
        video = self.workspace.add_video(make_short(GAME))
        video.update(status="ready", title="이전 영상", autoUpload=True, shortAutoDispatch=True)
        previous = self.workspace.media_dir / f"{video['id']}.mp4"
        previous.write_bytes(b"original")
        with patch("app.render_video", side_effect=RuntimeError("렌더링 실패")), self.assertLogs("flowdesk", level="ERROR"):
            self.workspace.queue_render(video["id"], remake=True)
            self.workspace.workers.submit(lambda: None).result()
            self.workspace.workers.shutdown()
        self.assertEqual(video["status"], "ready")
        self.assertEqual(video["title"], "이전 영상")
        self.assertEqual(previous.read_bytes(), b"original")
        self.assertFalse(video["autoUpload"])
        self.assertFalse(video["shortAutoDispatch"])


if __name__ == "__main__":
    unittest.main()
