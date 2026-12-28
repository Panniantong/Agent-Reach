from unittest import TestCase
from unittest.mock import patch

from agent_reach.channels.twitter import TwitterChannel
from agent_reach.runtime.result import BAD_INPUT, ReachError


class TestTwitterThread(TestCase):
    def test_thread_uses_status_id(self):
        tid = "1234567890123456789"
        url = f"https://x.com/example/status/{tid}"
        targets = [
            tid, url, url + "?s=20", url + "/photo/1", url + "/video/1",
            url + "/?s=20", url + "#foo", url + "?s=20&src=a/b",
            f"https://mobile.twitter.com/example/status/{tid}/photo/2",
            f"https://x.com/i/web/status/{tid}",
        ]
        for target in targets:
            with self.subTest(target=target), patch("agent_reach.channels.twitter._x") as call:
                TwitterChannel()._opencli_thread(target=target, timeout=5)
                call.assert_called_once_with(["thread", tid], 5)

    def test_invalid_targets_do_not_call_opencli(self):
        for target in ["https://x.com/example/photo/1", "https://example.org/status/12345", "abc"]:
            with self.subTest(target=target), patch("agent_reach.channels.twitter._x") as call:
                with self.assertRaises(ReachError) as error:
                    TwitterChannel()._opencli_thread(target=target, timeout=5)
                self.assertEqual(error.exception.code, BAD_INPUT)
                call.assert_not_called()
