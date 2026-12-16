import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with mock.patch.object(sys, "argv", ["qa", "check", "x"]), mock.patch("argparse.ArgumentParser.parse_args") as parse:
    parse.return_value = mock.Mock(all=True, go=lambda a: None)
    from qa import __main__ as cli


class ReloadingLink:
    """先停在编辑模式，再进 Play；进 Play 时域重载，Start 的效果被清掉，连接换新。"""
    def __init__(self):
        self.ws, self.polls, self.started, self.starts_in_edit = object(), 0, False, 0

    def playing(self):
        self.polls += 1
        if self.polls == 3:
            self.ws, self.started = object(), False
        return self.polls >= 3

    def call(self, target, function):
        if function == "Start":
            self.started = True
            self.starts_in_edit += self.polls < 3
        return self.started


class WaitReady(unittest.TestCase):
    def test_start_only_after_entering_play(self):
        link = ReloadingLink()
        with mock.patch.object(cli.time, "sleep"):
            cli.wait_ready(link, {"readyTimeout": 2}, lambda: True)
        self.assertTrue(link.started)
        self.assertEqual(link.starts_in_edit, 0)


if __name__ == "__main__":
    unittest.main()
