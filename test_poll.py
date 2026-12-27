#!/usr/bin/env python3
"""Tests for vote tallying and for unblocking the chat SSE read."""

from __future__ import annotations

import importlib.util
import queue
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from pathlib import Path

import tkinter as tk
from cocorum import static
from cocorum.chatapi import ChatAPI

_MODULE_PATH = str(Path(__file__).with_name("rumble_chat_poll.pyw"))
_LOADER = SourceFileLoader("rumble_chat_poll", _MODULE_PATH)
_SPEC = importlib.util.spec_from_file_location("rumble_chat_poll", _MODULE_PATH, loader = _LOADER)
poll = importlib.util.module_from_spec(_SPEC)
_LOADER.exec_module(poll)


def read_one_message(chat, box):
    try:
        box["message"] = chat.get_message()
    except Exception as exc:
        box["error"] = exc


class BallotTests(unittest.TestCase):
    def test_exact_and_numeric_votes(self):
        ballot = poll.Ballot(["Red", "Blue"])
        self.assertEqual(ballot.cast(1, "Red"), "Red")
        self.assertEqual(ballot.cast(2, " 2 "), "Blue")
        self.assertIsNone(ballot.cast(1, "Blue"))
        snapshot = ballot.snapshot()
        self.assertEqual(snapshot["counts"], {"Red": 1, "Blue": 1})
        self.assertEqual(snapshot["leaders"], ("Red", "Blue"))

    def test_rejects_non_votes(self):
        ballot = poll.Ballot(["Red", "Blue"])
        for text in ("", "  ", "red", "0", "3", "01", "+1", "1.5", "²", "nope"):
            self.assertIsNone(ballot.choice_for(text), text)
        self.assertEqual(ballot.snapshot()["leaders"], ())

    def test_exact_numeric_text_beats_the_index(self):
        ballot = poll.Ballot(["1", "Banana"])
        self.assertEqual(ballot.choice_for("1"), "1")
        self.assertEqual(ballot.choice_for("2"), "Banana")

    def test_numeric_can_be_disabled(self):
        ballot = poll.Ballot(["Red", "Blue"], numeric = False)
        self.assertIsNone(ballot.choice_for("1"))
        self.assertEqual(ballot.choice_for("Red"), "Red")

    def test_winner_and_tie_text(self):
        single = {"counts": {"Red": 2, "Blue": 1}, "total": 3, "leaders": ("Red",)}
        tie = {"counts": {"Red": 1, "Blue": 1}, "total": 2, "leaders": ("Red", "Blue")}
        empty = {"counts": {"Red": 0, "Blue": 0}, "total": 0, "leaders": ()}
        self.assertEqual(poll.result_text(single, "complete"), "The winner was Red.")
        self.assertEqual(poll.result_text(single, "aborted"), "The current lead was Red.")
        self.assertEqual(poll.result_text(tie, "complete"), "Tie between Red and Blue.")
        self.assertEqual(poll.result_text(empty, "complete"), "No votes were cast.")
        self.assertEqual(
            poll.result_text({"leaders": ("A", "B", "C"), "counts": {}, "total": 0}, "complete"),
            "Tie between A, B, and C.",
        )


class LivestreamSelectionTests(unittest.TestCase):
    def test_blank_id_uses_the_newest_stream(self):
        older = FakeStream("aa", 10, created = 1)
        newer = FakeStream("bb", 11, created = 5)
        api = FakeAPI([older, newer])
        self.assertIs(poll.select_livestream(api, ""), newer)
        self.assertIs(poll.select_livestream(api, None), newer)

    def test_id_matches_base_36_or_base_10(self):
        older = FakeStream("aa", 370, created = 1)
        newer = FakeStream("bb", 11, created = 5)
        api = FakeAPI([older, newer])
        self.assertIs(poll.select_livestream(api, "aa"), older)
        self.assertIs(poll.select_livestream(api, "370"), older)
        self.assertIsNone(poll.select_livestream(api, "nope"))


class LivestreamListingTests(unittest.TestCase):
    def test_lists_newest_first_with_selector_fields(self):
        older = FakeStream("aa", 10, created = 1, title = "Morning", watching_now = 3)
        newer = FakeStream("bb", 11, created = 5, title = "Evening", watching_now = 12)
        choices = poll.list_livestream_choices(FakeAPI([older, newer]))
        self.assertEqual([choice.stream_id_b36 for choice in choices], ["bb", "aa"])
        self.assertEqual(choices[0].title, "Evening")
        self.assertEqual(choices[0].watching_now, 12)
        self.assertEqual(choices[0].stream_id_b10, 11)

    def test_formats_title_id_and_viewers(self):
        choice = poll.LivestreamChoice("aa", 10, title = " Town Hall ", watching_now = 4)
        self.assertEqual(poll.format_livestream_label(choice), "Town Hall (aa, 4 watching)")

    def test_blank_title_becomes_untitled(self):
        choice = poll.LivestreamChoice("aa", 10, title = "  ", watching_now = 0)
        self.assertEqual(poll.format_livestream_label(choice), "Untitled (aa, 0 watching)")

    def test_empty_list_has_no_default(self):
        self.assertEqual(poll.default_livestream_id([], configured_id = ""), "")
        self.assertEqual(poll.livestream_status_text([], ""), "No livestreams are running.")

    def test_single_stream_is_selected_without_config(self):
        choice = poll.LivestreamChoice("aa", 10, title = "Solo", watching_now = 2, created_on = 1)
        self.assertEqual(poll.default_livestream_id([choice], configured_id = ""), "aa")
        self.assertEqual(poll.livestream_status_text([choice], "aa"), "1 livestream running.")

    def test_multiple_streams_without_config_use_the_newest(self):
        older = poll.LivestreamChoice("aa", 10, title = "Older", created_on = 1)
        newer = poll.LivestreamChoice("bb", 11, title = "Newer", created_on = 5)
        choices = [newer, older]
        self.assertEqual(poll.default_livestream_id(choices, configured_id = ""), "bb")
        self.assertEqual(poll.livestream_status_text(choices, "bb"), "2 livestreams running.")

    def test_configured_id_preselects_matching_base_36_or_base_10(self):
        older = poll.LivestreamChoice("aa", 370, title = "Older", created_on = 1)
        newer = poll.LivestreamChoice("bb", 11, title = "Newer", created_on = 5)
        choices = [newer, older]
        self.assertEqual(poll.default_livestream_id(choices, configured_id = "aa"), "aa")
        self.assertEqual(poll.default_livestream_id(choices, configured_id = "370"), "aa")

    def test_configured_id_that_is_not_live_requires_a_pick(self):
        newer = poll.LivestreamChoice("bb", 11, title = "Newer", created_on = 5)
        older = poll.LivestreamChoice("aa", 10, title = "Older", created_on = 1)
        choices = [newer, older]
        self.assertEqual(poll.default_livestream_id(choices, configured_id = "zz"), "")
        self.assertEqual(
            poll.livestream_status_text(choices, "", "zz"),
            "Configured livestream is not running. Select a livestream.",
        )

    def test_previous_selection_wins_over_config_when_still_live(self):
        older = poll.LivestreamChoice("aa", 10, title = "Older", created_on = 1)
        newer = poll.LivestreamChoice("bb", 11, title = "Newer", created_on = 5)
        choices = [newer, older]
        self.assertEqual(poll.default_livestream_id(choices, configured_id = "bb", previous_id = "aa"), "aa")

    def test_find_choice_matches_either_id_form(self):
        choice = poll.LivestreamChoice("aa", 370, title = "Older")
        self.assertIs(poll.find_livestream_choice([choice], "aa"), choice)
        self.assertIs(poll.find_livestream_choice([choice], "370"), choice)
        self.assertIsNone(poll.find_livestream_choice([choice], "nope"))

    def test_load_livestream_choices_snapshots_the_api(self):
        older = FakeStream("aa", 10, created = 1, title = "Older", watching_now = 2)
        newer = FakeStream("bb", 11, created = 5, title = "Newer", watching_now = 9)
        original = poll.RumbleAPI
        poll.RumbleAPI = FakeRumbleAPI([older, newer])
        try:
            choices = poll.load_livestream_choices("https://example.invalid/api")
        finally:
            poll.RumbleAPI = original
        self.assertEqual([choice.stream_id_b36 for choice in choices], ["bb", "aa"])
        self.assertEqual(poll.format_livestream_label(choices[0]), "Newer (bb, 9 watching)")

    def test_fetch_thread_posts_choices(self):
        older = FakeStream("aa", 10, created = 1, title = "Older", watching_now = 2)
        original = poll.RumbleAPI
        poll.RumbleAPI = FakeRumbleAPI([older])
        box = queue.Queue()
        try:
            worker = poll.LivestreamFetch("https://example.invalid/api", box, 7)
            worker.start()
            worker.join(timeout = 2)
        finally:
            poll.RumbleAPI = original
        self.assertFalse(worker.is_alive())
        kind, generation, choices = box.get_nowait()
        self.assertEqual(kind, "livestreams")
        self.assertEqual(generation, 7)
        self.assertEqual(choices[0].stream_id_b36, "aa")


class OptionValidationTests(unittest.TestCase):
    def test_blank_and_duplicate(self):
        self.assertEqual(poll.option_problem(["A", ""])[0], "Blank option")
        self.assertEqual(poll.option_problem(["A", "A"])[0], "Duplicate options")
        self.assertIsNone(poll.option_problem(["A", "B"]))


class ChatCloseTests(unittest.TestCase):
    def setUp(self):
        self._old_sse_url = static.URI.ChatAPI.sse_stream
        self.server = None
        self.chat = None

    def tearDown(self):
        if self.chat is not None:
            self.chat.close()
            self.chat = None
        static.URI.ChatAPI.sse_stream = self._old_sse_url
        if self.server is not None:
            self.server.close()
            self.server = None

    def test_close_unblocks_get_message(self):
        self.server = HangSSEServer()
        static.URI.ChatAPI.sse_stream = self.server.url
        self.chat = ChatAPI(1, read_timeout = 30, reconnect_delay = 5)
        box = {}
        worker = threading.Thread(target = read_one_message, args = (self.chat, box), daemon = True)
        worker.start()
        time.sleep(0.3)
        started = time.perf_counter()
        self.chat.close()
        worker.join(timeout = 2)
        self.assertFalse(worker.is_alive(), box)
        self.assertNotIn("error", box)
        self.assertIsNone(box.get("message"))
        self.assertLess(time.perf_counter() - started, 2)
        self.assertFalse(self.chat.chat_running)

    def test_poll_request_stop_closes_chat(self):
        self.server = HangSSEServer()
        static.URI.ChatAPI.sse_stream = self.server.url
        chat = ChatAPI(1, read_timeout = 30, reconnect_delay = 5)
        self.chat = chat
        poll_thread = poll.Poll("https://example.invalid/api", ["Red", "Blue"], duration = 60, ui_queue = queue.Queue())
        poll_thread.chat = chat
        box = {}
        worker = threading.Thread(target = read_one_message, args = (chat, box), daemon = True)
        worker.start()
        time.sleep(0.3)
        started = time.perf_counter()
        poll_thread.request_stop("aborted")
        worker.join(timeout = 2)
        self.assertFalse(worker.is_alive(), box)
        self.assertNotIn("error", box)
        self.assertIsNone(box.get("message"))
        self.assertLess(time.perf_counter() - started, 2)
        self.assertTrue(poll_thread._stop.is_set())
        self.assertEqual(poll_thread._reason(), "aborted")
        self.assertIsNone(poll_thread.chat)


class WindowTests(unittest.TestCase):
    def test_minimum_options_and_snapshot_display(self):
        window = poll.PollWindow(load_api = False)
        window.withdraw()
        try:
            self.assertEqual(len(window.option_wgs), 2)
            self.assertEqual(str(window.option_wgs[0].delete_button["state"]), tk.DISABLED)
            window.add_option()
            self.assertEqual(str(window.option_wgs[0].delete_button["state"]), tk.NORMAL)
            window.delete_option(window.option_wgs[-1])
            self.assertEqual(len(window.option_wgs), 2)
            self.assertEqual(str(window.option_wgs[0].delete_button["state"]), tk.DISABLED)

            window.option_wgs[0].option_name.set("Red")
            window.option_wgs[1].option_name.set("Blue")
            window._enter_running(time.monotonic() + 30)
            window._apply_snapshot({"counts": {"Red": 1, "Blue": 1}, "total": 2, "leaders": ("Red", "Blue")})
            window._refresh_status()
            self.assertIn("Votes: 2", window.status.get())
            self.assertEqual(window.option_wgs[0].option_label_value.get(), "Red: 50%")
            self.assertEqual(window.option_wgs[1].option_label_value.get(), "Blue: 50%")
            window._apply_snapshot({"counts": {"Red": 0, "Blue": 0}, "total": 0, "leaders": ()})
            window._refresh_status()
            self.assertEqual(window.option_wgs[0].option_label_value.get(), "Red: 0%")
            self.assertIn("Votes: 0", window.status.get())
        finally:
            window._on_close()

    def test_selector_lists_running_streams_and_preselects(self):
        window = poll.PollWindow(load_api = False)
        window.withdraw()
        try:
            self.assertIsNotNone(window.stream_box)
            self.assertEqual(str(window.refresh_streams_button["text"]), "Refresh")
            older = poll.LivestreamChoice("aa", 10, title = "Older", watching_now = 1, created_on = 1)
            newer = poll.LivestreamChoice("bb", 11, title = "Newer", watching_now = 8, created_on = 5)
            selected = window.apply_livestream_choices([newer, older], configured_id = "")
            self.assertEqual(selected, "bb")
            self.assertEqual(window._selected_livestream_id(), "bb")
            self.assertEqual(tuple(window.stream_box["values"]), (
                "Newer (bb, 8 watching)",
                "Older (aa, 1 watching)",
            ))
            self.assertEqual(window.status.get(), "2 livestreams running.")

            selected = window.apply_livestream_choices([older], configured_id = "")
            self.assertEqual(selected, "aa")
            self.assertEqual(window.status.get(), "1 livestream running.")

            selected = window.apply_livestream_choices([], configured_id = "")
            self.assertEqual(selected, "")
            self.assertEqual(window._selected_livestream_id(), "")
            self.assertEqual(window.status.get(), "No livestreams are running.")
            self.assertEqual(str(window.stream_box["state"]), tk.DISABLED)
        finally:
            window._on_close()

    def test_configured_id_preselects_in_the_gui(self):
        window = poll.PollWindow(load_api = False)
        window.withdraw()
        try:
            older = poll.LivestreamChoice("aa", 370, title = "Older", watching_now = 1, created_on = 1)
            newer = poll.LivestreamChoice("bb", 11, title = "Newer", watching_now = 8, created_on = 5)
            selected = window.apply_livestream_choices([newer, older], configured_id = "370")
            self.assertEqual(selected, "aa")
            self.assertEqual(window.livestream_label_var.get(), "Older (aa, 1 watching)")
        finally:
            window._on_close()

    def test_start_poll_uses_the_selected_stream_without_config_id(self):
        window = poll.PollWindow(load_api = False)
        window.withdraw()
        original_poll = poll.Poll
        try:
            window.api_url = "https://example.invalid/api"
            window.option_wgs[0].option_name.set("Red")
            window.option_wgs[1].option_name.set("Blue")
            older = poll.LivestreamChoice("aa", 10, title = "Older", watching_now = 1, created_on = 1)
            newer = poll.LivestreamChoice("bb", 11, title = "Newer", watching_now = 8, created_on = 5)
            window.apply_livestream_choices([newer, older], configured_id = "")
            window._set_selected_livestream("aa")
            poll.Poll = RecordingPoll
            started_polls.clear()
            window.start_poll()
            self.assertEqual(len(started_polls), 1)
            self.assertEqual(started_polls[0].livestream_id, "aa")
            self.assertEqual(window._phase, "connecting")

            window._phase = "config"
            window._set_config_locked(False)
            window._set_selected_livestream("bb")
            window.start_poll()
            self.assertEqual(len(started_polls), 2)
            self.assertEqual(started_polls[1].livestream_id, "bb")
        finally:
            poll.Poll = original_poll
            started_polls.clear()
            window.poll = None
            window._on_close()

    def test_refresh_failure_does_not_freeze_the_window(self):
        window = poll.PollWindow(load_api = False)
        window.withdraw()
        try:
            window.api_url = "http://127.0.0.1:1/"
            window.refresh_livestreams()
            self.assertTrue(window._livestream_loading)
            self.assertEqual(str(window.start_button["state"]), tk.DISABLED)
            deadline = time.time() + 15
            while time.time() < deadline and window._livestream_loading:
                window.update()
                time.sleep(0.05)
            self.assertFalse(window._livestream_loading)
            self.assertTrue(window._livestream_error)
            self.assertEqual(window.status.get(), "Could not load livestreams.")
            self.assertEqual(str(window.start_button["state"]), tk.NORMAL)
            window.option_wgs[0].option_name.set("Red")
            self.assertEqual(window.option_wgs[0].option_name.get(), "Red")
        finally:
            window._on_close()


class RecordingPoll:
    def __init__(self, api_url, options, duration, ui_queue, livestream_id = None, numeric = True):
        self.api_url = api_url
        self.options = options
        self.duration = duration
        self.ui_queue = ui_queue
        self.livestream_id = livestream_id
        self.numeric = numeric
        started_polls.append(self)

    def start(self):
        return None


started_polls = []


class FakeStream:
    def __init__(self, stream_id: str, stream_id_b10: int, created: float, title: str = "", watching_now: int = 0):
        self.stream_id = stream_id
        self.stream_id_b36 = stream_id
        self.stream_id_b10 = stream_id_b10
        self.created_on = created
        self.title = title
        self.watching_now = watching_now


class FakeRumbleAPI:
    def __init__(self, streams: list[FakeStream]):
        self.streams = streams

    def __call__(self, api_url, refresh_rate = 30):
        return FakeAPI(self.streams)


class FakeAPI:
    def __init__(self, streams: list[FakeStream]):
        self.livestreams = {stream.stream_id: stream for stream in streams}

    @property
    def latest_livestream(self):
        if not self.livestreams:
            return None
        return max(self.livestreams.values(), key = lambda stream: stream.created_on)


class HangSSEServer:
    """Local SSE server that sends init and then stays open."""

    def __init__(self):
        self.hold = threading.Event()
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), HangSSEHandler)
        self.http.hold = self.hold
        self.thread = threading.Thread(target = self.http.serve_forever, daemon = True)
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.http.server_address
        return f"http://{host}:{port}/stream"

    def close(self):
        self.hold.set()
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout = 5)


class HangSSEHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        payload = (
            b": \n"
            b'data: {"type":"init","data":{"messages":[],"users":[],"channels":[],'
            b'"config":{"rants":{"enable":false},"message_length_max":200,"badges":{}}}}\n\n'
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        chunk = f"{len(payload):X}\r\n".encode() + payload + b"\r\n"
        try:
            self.wfile.write(chunk)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return
        self.server.hold.wait(30)

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    unittest.main()
