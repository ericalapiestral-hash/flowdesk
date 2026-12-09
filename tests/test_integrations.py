import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from urllib import error, parse, request

from app import SEOUL, Workspace
from kis import KisClient, KisUnavailable, minute

CHANNEL = {"id": "UC" + "a" * 22, "title": "테스트 채널", "handle": "@flowdesk"}
NOW = datetime(2026, 12, 9, 10, 21, 8, tzinfo=SEOUL)


class WorkspaceCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.workspace = Workspace(Path(self.directory.name))
        self.addCleanup(self.workspace.workers.shutdown)

    def connect_youtube(self):
        self.workspace.secrets.set("youtube", {
            "client_id": "desktop-test.apps.googleusercontent.com", "client_secret": "local_secret",
            "refresh_token": "local_refresh", "channel": CHANNEL,
        })


class KisAutomationTests(WorkspaceCase):
    def setUp(self):
        super().setUp()
        self.broker = self.workspace.broker
        self.broker.now = lambda: NOW
        self.broker.save_profile("real", {
            "id": "local-real", "appKey": "not-a-live-key", "appSecret": "not-a-live-secret",
            "account": "12345678", "product": "01",
        })
        self.broker.update({"mode": "real", "symbol": "005930", "maxOrderKrw": 120_000,
                            "shortWindow": 2, "longWindow": 3})
        self.confirmation = {"mode": "real", "symbol": "005930", "maxOrderKrw": 120_000, "profile": "local-real"}
        self.client = Mock(spec=KisClient)
        self.client.profile = {"id": "local-real"}
        self.client.mode = "real"
        self.client.market_open.return_value = True
        self.client.quote.return_value = (50_000, NOW)
        self.client.close_bars.return_value = [
            (minute(NOW) - timedelta(minutes=3), 48_000),
            (minute(NOW) - timedelta(minutes=2), 49_000),
            (minute(NOW) - timedelta(minutes=1), 50_000),
        ]
        self.client.reconcile.return_value = None
        self.client.submit_order.return_value = {"orderNumber": "0000001234", "branch": "12345"}

    def test_orders_require_confirmation_and_respect_cap_and_pending_order(self):
        with patch.object(self.broker, "client", return_value=self.client):
            self.broker.tick()
            self.client.submit_order.assert_not_called()
            with self.assertRaises(ValueError):
                self.broker.set_enabled({"enabled": True, "confirmed": {**self.confirmation, "profile": "another"}})
            self.broker.set_enabled({"enabled": True, "confirmed": self.confirmation})
            self.broker.tick()
            self.broker.tick()
        self.client.submit_order.assert_called_once()
        order = self.broker.state["orders"][0]
        self.assertEqual((order["mode"], order["price"], order["quantity"], order["status"]), ("real", 50_000, 2, "pending"))
        self.assertLessEqual(order["price"] * order["quantity"], 120_000)
        self.assertNotIn(b"not-a-live-", self.workspace.snapshot())

    def test_unknown_order_outcome_persists_and_cannot_be_retransmitted(self):
        self.client.submit_order.side_effect = KisUnavailable("timeout")
        with patch.object(self.broker, "client", return_value=self.client):
            self.broker.set_enabled({"enabled": True, "confirmed": self.confirmation})
            self.broker.tick()
            self.broker.tick()
        self.client.submit_order.assert_called_once()
        reopened = Workspace(Path(self.directory.name))
        self.addCleanup(reopened.workers.shutdown)
        self.assertFalse(reopened.broker.state["enabled"])
        self.assertEqual(reopened.broker.state["orders"][0]["status"], "uncertain")
        with self.assertRaises(ValueError):
            reopened.broker.set_enabled({"enabled": True, "confirmed": self.confirmation})

    def test_stale_trade_or_noncontiguous_bars_cannot_trigger_submission(self):
        self.broker.set_enabled({"enabled": True, "confirmed": self.confirmation})
        with patch.object(self.broker, "client", return_value=self.client):
            self.client.quote.return_value = (50_000, NOW - timedelta(seconds=25))
            self.broker.tick()
            self.assertEqual(self.broker.market["status"], "stale")
            self.client.quote.return_value = (50_000, NOW)
            self.client.close_bars.return_value = self.client.close_bars.return_value[:-1]
            self.broker.tick()
        self.client.submit_order.assert_not_called()

    def test_reconciliation_does_not_count_another_order(self):
        order = {"orderNumber": "1234", "symbol": "005930", "side": "buy", "quantity": 2,
                 "price": 50_000, "filled": 1, "created": NOW.isoformat()}
        row = {"odno": "0000001234", "pdno": "005930", "sll_buy_dvsn_cd": "02", "ord_qty": "2",
               "ord_unpr": "50000", "tot_ccld_qty": "2", "rmn_qty": "0", "cncl_yn": "N"}
        client = KisClient("real", {"account": "12345678", "product": "01"}, lambda *_: None)
        with patch.object(client, "call", return_value={"output1": [{**row, "ord_unpr": "49000"}, row]}):
            self.assertEqual(client.reconcile(order, NOW.date()), {"status": "filled", "filled": 2})


class YoutubeTests(WorkspaceCase):
    def test_oauth_checks_state_and_stores_verified_channel(self):
        auth = self.workspace.youtube.begin({"clientId": "desktop-test.apps.googleusercontent.com", "clientSecret": "local_secret"})
        query = parse.parse_qs(parse.urlsplit(auth).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        callback = query["redirect_uri"][0]
        with patch("youtube.request_json", return_value={"access_token": "local_access", "refresh_token": "local_refresh"}) as token:
            with self.assertRaises(error.HTTPError) as response:
                request.urlopen(callback + "?state=wrong&code=unused", timeout=5)
            response.exception.close()
            token.assert_not_called()
            valid = parse.urlencode({"state": query["state"][0], "code": "fake-code"})
            with patch("youtube.channel_for", return_value=CHANNEL):
                with request.urlopen(callback + "?" + valid, timeout=5) as response:
                    self.assertEqual(response.status, 200)
            token.assert_called_once()
        snapshot = self.workspace.snapshot()
        self.assertIn(b"@flowdesk", snapshot)
        self.assertNotIn(b"local_refresh", snapshot)
        self.assertNotIn(b"local_secret", snapshot)

    def test_render_queue_consumes_one_topic_and_confirms_youtube_publish_time(self):
        self.connect_youtube()
        workspace = self.workspace
        with patch("app.seoul_now", return_value=NOW):
            workspace.update_settings({"autoUpload": True, "youtubeEnabled": True, "youtubeTime": "09:00",
                                       "publishTime": "20:00", "youtubeKids": False,
                                       "youtubeQueue": ["첫 시험 주제", "다음 시험 주제"]})
            workspace.state["lastScheduled"].pop("youtube", None)
            expected = NOW.replace(hour=20, minute=0, second=0)
            with patch("app.render_video"), patch("app.start_upload", return_value="session") as start, patch(
                "app.finish_upload", return_value={"id": "test1234567", "status": {"publishAt": expected.isoformat()}}
            ):
                workspace.run("youtube", scheduled=True)
                workspace.run("youtube", scheduled=True)
                workspace.workers.shutdown(wait=True)
            video = workspace.state["videos"][0]
        self.assertEqual(video["title"], "첫 시험 주제")
        self.assertEqual(video["status"], "scheduled")
        self.assertEqual(video["publishAt"], expected.isoformat())
        self.assertEqual(workspace.state["settings"]["youtubeQueue"], ["다음 시험 주제"])
        self.assertEqual(start.call_args.args[2]["channel"]["id"], CHANNEL["id"])
        start.assert_called_once()

    def test_upload_without_confirmed_publish_time_is_not_reported_as_scheduled(self):
        self.connect_youtube()
        workspace = self.workspace
        video = workspace.add_draft("예약 확인", "short")
        video["status"] = "ready"
        requested = (datetime.now(SEOUL) + timedelta(hours=1)).isoformat(timespec="seconds")
        with patch("app.start_upload", return_value="session"), patch(
            "app.finish_upload", return_value={"id": "test1234567", "status": {"privacyStatus": "private"}}
        ):
            workspace.queue_upload(video["id"], False, requested)
            workspace.workers.shutdown(wait=True)
        self.assertEqual(video["status"], "uploaded")
        self.assertIn("공개 예약을 확인하지 못했습니다", video["error"])

    def test_upload_request_sends_private_status_with_utc_schedule(self):
        from youtube import start_upload
        self.connect_youtube()
        path = Path(self.directory.name) / "video.mp4"
        path.write_bytes(b"video")
        stamp = (datetime.now(SEOUL) + timedelta(hours=2)).isoformat(timespec="seconds")
        mock_response = Mock()
        mock_response.__enter__ = Mock(return_value=mock_response)
        mock_response.__exit__ = Mock(return_value=False)
        mock_response.headers = {"Location": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test"}
        with patch("youtube.request_json", return_value={"access_token": "local_access"}), patch(
            "youtube.channel_for", return_value=CHANNEL
        ), patch("youtube.request.urlopen", return_value=mock_response) as urlopen:
            start_upload({"title": "예약", "description": "테스트", "madeForKids": False, "publishAt": stamp},
                         path, self.workspace.secrets.get("youtube"))
        status = json.loads(urlopen.call_args.args[0].data)["status"]
        self.assertEqual(status["privacyStatus"], "private")
        self.assertTrue(status["publishAt"].endswith("Z"))
        self.assertEqual(datetime.fromisoformat(status["publishAt"].replace("Z", "+00:00")), datetime.fromisoformat(stamp))


if __name__ == "__main__":
    unittest.main()
