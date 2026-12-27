#!/usr/bin/env python3
#Rumble Chat Poll
#S.D.G.

from __future__ import annotations

import queue
import sys
import threading
import time
import tomllib
from pathlib import Path

import tkinter as tk
from cocorum import RumbleAPI, chatapi
from tkinter import messagebox, simpledialog, ttk

MINIMUM_OPTIONS = 2 #Should never be less than two poll options, right?
STATUS_ROW = 0
STREAM_ROW = 1
OPT_FRAME_ROW = 2
ADD_BTTN_ROW = 3
ABORT_BTTN_ROW = 3
START_BTTN_ROW = 4
UI_POLL_MS = 100

RESULT_TITLES = {
    "complete": "Poll complete",
    "aborted": "Poll aborted",
    "chat_closed": "Chat closed",
    "error": "Poll failed",
}


def bundle_dir() -> Path:
    """Directory of read-only bundled files (source tree, or the PyInstaller extract dir)."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def config_dir() -> Path:
    """Directory of config.toml and the saved API URL."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resolve_config_path(name: str) -> Path:
    path = Path(name)
    if path.is_absolute():
        return path
    return config_dir() / path


def load_config() -> dict:
    """Load config.toml, copying the template on first run."""
    config_path = config_dir() / "config.toml"
    if not config_path.exists():
        template_path = bundle_dir() / "config_template.toml"
        config_path.write_text(template_path.read_text(encoding = "utf-8"), encoding = "utf-8")
    with config_path.open("rb") as f:
        return tomllib.load(f)


CONFIG = load_config()


def join_names(names: tuple[str, ...]) -> str:
    """Join option names as an English list with an Oxford comma."""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def result_text(snapshot: dict, reason: str) -> str:
    """Sentence describing the current tally."""
    leaders = snapshot["leaders"]
    if not leaders:
        return "No votes were cast."
    if len(leaders) > 1:
        return f"Tie between {join_names(leaders)}."
    if reason == "complete":
        return f"The winner was {leaders[0]}."
    return f"The current lead was {leaders[0]}."


def option_problem(names: list[str]) -> tuple[str, str] | None:
    """Return a dialog title and message when the option list cannot start a poll."""
    if any(name == "" for name in names):
        return "Blank option", "Options cannot be blank."
    if len(set(names)) != len(names):
        return "Duplicate options", "Options must all be unique."
    return None


def select_livestream(api, livestream_id):
    """Pick a livestream by base-36 id, base-10 id, or the newest one."""
    if not livestream_id:
        return api.latest_livestream
    wanted = str(livestream_id).strip()
    for stream in api.livestreams.values():
        if wanted in (stream.stream_id_b36, str(stream.stream_id_b10)):
            return stream
    return None


def configured_livestream_id() -> str:
    """Return the optional livestreamId from config.toml, stripped."""
    value = CONFIG.get("livestreamId")
    if value is None:
        return ""
    return str(value).strip()


def livestream_created_on(stream) -> float:
    """Sort key for newest-first livestream lists."""
    return float(getattr(stream, "created_on", 0) or 0)


class LivestreamChoice:
    """Plain snapshot of one running livestream for the selector and tests."""

    def __init__(
        self,
        stream_id_b36: str,
        stream_id_b10: int,
        title: str = "",
        watching_now: int = 0,
        created_on: float = 0.0,
    ):
        self.stream_id_b36 = str(stream_id_b36)
        self.stream_id_b10 = int(stream_id_b10)
        self.title = "" if title is None else str(title)
        self.watching_now = int(watching_now or 0)
        self.created_on = float(created_on or 0)

    @classmethod
    def from_stream(cls, stream) -> LivestreamChoice:
        """Copy the selector fields off a Cocorum livestream or a test double."""
        return cls(
            stream.stream_id_b36,
            stream.stream_id_b10,
            getattr(stream, "title", "") or "",
            getattr(stream, "watching_now", 0) or 0,
            getattr(stream, "created_on", 0) or 0,
        )


def format_livestream_label(choice: LivestreamChoice) -> str:
    """Human-readable selector label: title, base-36 id, and viewer count."""
    title = choice.title.strip()
    if not title:
        title = "Untitled"
    return title + " (" + choice.stream_id_b36 + ", " + str(choice.watching_now) + " watching)"


def livestream_matches(choice: LivestreamChoice, livestream_id) -> bool:
    """True when livestream_id is this choice's base-36 id or base-10 digits."""
    wanted = str(livestream_id or "").strip()
    if not wanted:
        return False
    return wanted in (choice.stream_id_b36, str(choice.stream_id_b10))


def find_livestream_choice(choices: list[LivestreamChoice], livestream_id) -> LivestreamChoice | None:
    """Return the matching choice, or None."""
    for choice in choices:
        if livestream_matches(choice, livestream_id):
            return choice
    return None


def list_livestream_choices(api) -> list[LivestreamChoice]:
    """Snapshot running livestreams, newest first."""
    streams = list(api.livestreams.values())
    streams.sort(key = livestream_created_on, reverse = True)
    return [LivestreamChoice.from_stream(stream) for stream in streams]


def default_livestream_id(choices: list[LivestreamChoice], configured_id = "", previous_id = "") -> str:
    """Pick a stream id for the selector.

    Keep the previous selection when it is still live. Otherwise use a matching
    configured livestreamId. When config is blank, use the only live stream, or
    the newest one when several are live. Return empty when nothing is live, or
    when a configured id does not match any running stream.
    """
    previous = str(previous_id or "").strip()
    if previous:
        match = find_livestream_choice(choices, previous)
        if match is not None:
            return match.stream_id_b36

    configured = str(configured_id or "").strip()
    if configured:
        match = find_livestream_choice(choices, configured)
        if match is not None:
            return match.stream_id_b36
        return ""

    if not choices:
        return ""
    return choices[0].stream_id_b36


def livestream_status_text(choices: list[LivestreamChoice], selected_id: str, configured_id: str = "") -> str:
    """Status line for the current selector contents."""
    if not choices:
        return "No livestreams are running."
    configured = str(configured_id or "").strip()
    if configured and find_livestream_choice(choices, configured) is None:
        return "Configured livestream is not running. Select a livestream."
    if not selected_id:
        return "Select a livestream."
    if len(choices) == 1:
        return "1 livestream running."
    return str(len(choices)) + " livestreams running."


def load_livestream_choices(api_url: str) -> list[LivestreamChoice]:
    """Fetch running livestreams. Call this off the Tk main thread."""
    try:
        api = RumbleAPI(api_url, refresh_rate = 30)
    except AssertionError as exc:
        raise RuntimeError("The livestream API request failed (" + str(exc) + ").") from exc
    return list_livestream_choices(api)


class LivestreamFetch(threading.Thread):
    """Load running livestreams without blocking the Tk main thread."""

    def __init__(self, api_url: str, ui_queue: queue.Queue, generation: int):
        super().__init__(daemon = True, name = "rumble-livestream-fetch")
        self.api_url = api_url
        self.ui_queue = ui_queue
        self.generation = generation

    def run(self) -> None:
        try:
            choices = load_livestream_choices(self.api_url)
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            self.ui_queue.put(("livestreams_failed", self.generation, message))
            return
        self.ui_queue.put(("livestreams", self.generation, choices))


class Ballot:
    """One vote per account. A vote is the option text, or its 1-based index."""

    def __init__(self, options: list[str], numeric: bool = True):
        self.options = list(options)
        self.numeric = numeric
        self.counts = {option: 0 for option in self.options}
        self.voters: set[int] = set()

    def choice_for(self, text: str) -> str | None:
        """Parse if a message was a vote, return None if it was not, return the option if it was"""
        text = text.strip()
        if text in self.counts: #Exact option match
            return text
        if not self.numeric:
            return None
        try:
            number = int(text)
        except ValueError:
            return None
        # Reject "01", "+1", and other spellings int() would otherwise accept.
        if str(number) != text or not 1 <= number <= len(self.options):
            return None
        return self.options[number - 1]

    def cast(self, user_id: int, text: str) -> str | None:
        if user_id in self.voters:
            return None
        choice = self.choice_for(text)
        if choice is None:
            return None
        self.voters.add(user_id)
        self.counts[choice] += 1
        return choice

    def snapshot(self) -> dict:
        counts = dict(self.counts)
        total = sum(counts.values())
        if total == 0:
            leaders: tuple[str, ...] = ()
        else:
            top = max(counts.values())
            leaders = tuple(option for option, count in counts.items() if count == top)
        return {"counts": counts, "total": total, "leaders": leaders}


class Poll(threading.Thread):
    """Read chat votes until the timer, Abort, or the chat stream ends."""

    def __init__(
        self,
        api_url: str,
        options: list[str],
        duration: float,
        ui_queue: queue.Queue,
        livestream_id = None,
        numeric: bool = True,
    ):
        """Poll chat using Cocorum's SSE chat client. If numeric, accept number votes as well as exact matches. Runtime is in seconds"""
        super().__init__(daemon = True, name = "rumble-chat-poll")
        self.api_url = api_url
        self.ballot = Ballot(options, numeric = numeric)
        self.duration = duration
        self.ui_queue = ui_queue
        self.livestream_id = livestream_id
        self._stop = threading.Event()
        # Guards _stop and _stop_reason so the first thread to end the poll
        # (the timer, Abort, window close, or chat close) records the winning reason atomically.
        self._state_lock = threading.Lock()
        # Guards self.chat so _close_chat() can swap it to None under the lock and call
        # chat.close() outside the lock. That way close() runs at most once, and closing
        # chat does not block threads that only need to check or change the stop state.
        self._chat_lock = threading.Lock()
        self._stop_reason: str | None = None
        self._listening = False
        self.chat = None
        self.start_wall = 0.0
        self.end_wall = 0.0
        self.deadline = 0.0

    def request_stop(self, reason: str) -> None:
        """Ask the reader to finish, and close chat so a waiting get_message() returns."""
        with self._state_lock:
            if self._stop.is_set():
                return
            self._stop_reason = reason
            self._stop.set()
        self._close_chat()

    def _set_reason(self, reason: str) -> None:
        with self._state_lock:
            if not self._stop.is_set():
                self._stop_reason = reason
                self._stop.set()

    def _reason(self) -> str:
        with self._state_lock:
            return self._stop_reason or "complete"

    def _close_chat(self) -> None:
        with self._chat_lock:
            chat = self.chat
            self.chat = None
        if chat is None:
            return
        try:
            chat.close()
        except Exception:
            pass

    def run(self) -> None:
        """Run the poll until the time runs out or it is aborted"""
        try:
            self._run()
        except Exception as exc:
            self._fail(exc)
        finally:
            self._close_chat()

    def _fail(self, exc: Exception) -> None:
        message = str(exc) or exc.__class__.__name__
        if self._listening:
            self.ui_queue.put(("finished", self.ballot.snapshot(), "error", message))
        else:
            self.ui_queue.put(("connect_failed", "Could not run the poll", message))

    def _run(self) -> None:
        if self._stop.is_set():
            return
        try:
            api = RumbleAPI(self.api_url, refresh_rate = 30)
        except AssertionError as exc:
            raise RuntimeError(f"The livestream API request failed ({exc}).") from exc
        if self._stop.is_set():
            return

        livestream = select_livestream(api, self.livestream_id)
        if livestream is None:
            if self.livestream_id:
                self.ui_queue.put((
                    "connect_failed",
                    "Livestream not found",
                    "No livestream matches the specified ID.",
                ))
            else:
                self.ui_queue.put((
                    "connect_failed",
                    "You are not live",
                    "Could not find any livestreams at the configured API URL.",
                ))
            return

        # stream_id is base 36. ChatAPI treats a str as base 36.
        try:
            chat = chatapi.ChatAPI(livestream.stream_id)
        except chatapi.ChatClosed as exc:
            self.ui_queue.put(("connect_failed", "Chat closed", str(exc) or "The livestream chat is not open."))
            return
        with self._chat_lock:
            self.chat = chat
        if self._stop.is_set():
            self._close_chat()
            return

        chat.clear_mailbox()
        self.start_wall = time.time()
        self.end_wall = self.start_wall + self.duration
        self.deadline = time.monotonic() + self.duration
        self._listening = True
        self.ui_queue.put(("started", self.deadline))
        self._listen()
        self.ui_queue.put(("finished", self.ballot.snapshot(), self._reason(), None))

    def _listen(self) -> None:
        assert self.chat is not None
        while not self._stop.is_set():
            if time.monotonic() >= self.deadline:
                self._set_reason("complete")
                break
            try:
                message = self.chat.get_message()
            except Exception:
                if self._stop.is_set():
                    break
                raise
            if self._stop.is_set():
                break
            if message is None:
                self._set_reason("chat_closed")
                break
            self._consider(message)

    def _consider(self, message) -> None:
        """Count one chat message as a vote when it qualifies.

        Skips deleted messages, raid notifications, and gift-purchase notifications,
        and skips messages whose timestamp is outside the poll window [start_wall, end_wall).
        A remaining message is passed to self.ballot.cast(), which records at most one
        vote per account and ignores text that is not a vote. When a vote is recorded,
        a snapshot of the tally is posted to self.ui_queue so the main thread can update
        the Tk widgets.
        """
        try:
            if message.deleted or message.raid_notification or message.gift_purchase_notification:
                return
            if message.time < self.start_wall or message.time >= self.end_wall:
                return
            username = message.user.username if message.user is not None else str(message.user_id)
            choice = self.ballot.cast(message.user_id, message.text)
        except Exception as exc:
            print("Skipping unreadable chat message:", exc)
            return
        if choice is None:
            return
        print(username, "voted for", choice)
        self.ui_queue.put(("update", self.ballot.snapshot()))


class OptionWidgetGroup(object):
    def __init__(self, master, option_name: str = "", enable_delete: bool = True):
        """Poll option frame"""
        self.master = master
        self.row = 0
        self.option_name = tk.StringVar(self.master.option_frame, option_name) #Default option name
        self.__enable_delete = enable_delete
        self.option_field = None
        self.delete_button = None
        self.option_label_value = None
        self.option_label = None
        self.option_amount_pb = None
        self.configstate_build()

    def place_on_row(self, row: int = 0) -> None:
        """Grid our widgets onto a row of the master"""
        self.row = row
        self.option_field.grid(row = row, column = 0, sticky = tk.NSEW)
        self.delete_button.grid(row = row, column = 1, sticky = tk.NSEW)

    def configstate_destroy(self) -> None:
        """Destroy our widgets"""
        self.option_field.destroy()
        self.delete_button.destroy()

    @property
    def enable_delete(self) -> bool:
        """Is delete enabled"""
        return self.__enable_delete

    @enable_delete.setter
    def enable_delete(self, value: bool) -> None:
        """Enable or disable delete"""
        self.__enable_delete = value
        self.delete_button["state"] = tk.NORMAL if value else tk.DISABLED

    def configstate_build(self) -> None:
        """Build the widgets for the configuration state"""
        self.option_field = tk.Entry(self.master.option_frame, textvariable = self.option_name)
        self.delete_button = tk.Button(self.master.option_frame, text = "Delete", command = lambda: self.master.delete_option(self))
        self.enable_delete = self.__enable_delete #Set the button's state

    def switch_to_viewstate(self) -> None:
        """Switch to poll option viewing state"""
        self.configstate_destroy()

        self.option_label_value = tk.StringVar(self.master.option_frame)
        self.option_label = tk.Label(self.master.option_frame, textvariable = self.option_label_value)
        self.option_label.grid(row = self.row, column = 0, sticky = tk.E + tk.W)

        self.option_amount_pb = ttk.Progressbar(self.master.option_frame, orient = tk.HORIZONTAL, length = 100, mode = "determinate")
        self.option_amount_pb.grid(row = self.row, column = 1, sticky = tk.NSEW)
        self.percentage = 0

    @property
    def percentage(self):
        return self.option_amount_pb["value"]

    @percentage.setter
    def percentage(self, new_percentage):
        shown = int(new_percentage)
        if 0 <= shown <= 100:
            self.option_amount_pb["value"] = shown
            self.option_label_value.set(self.option_name.get() + ": " + str(shown) + "%")


class PollWindow(tk.Tk):
    def __init__(self, *, load_api: bool = True):
        """Window to make and run a poll"""
        super().__init__()
        self.title("Rumble Chat Poll")
        self.option_wgs: list[OptionWidgetGroup] = []
        self.api_url: str | None = None
        self.poll: Poll | None = None
        self.ui_queue: queue.Queue = queue.Queue()
        self._phase = "config"
        self._closing = False
        self._deadline: float | None = None
        self._snapshot: dict | None = None
        self.abort_button: tk.Button | None = None
        self.livestream_choices: list[LivestreamChoice] = []
        self._livestream_generation = 0
        self._livestream_loading = False
        self._livestream_loaded = False
        self._livestream_error: str | None = None
        self.stream_frame: tk.Frame | None = None
        self.stream_box: ttk.Combobox | None = None
        self.refresh_streams_button: tk.Button | None = None
        self.livestream_label_var: tk.StringVar | None = None
        self._pump_job = None
        self.configstate_build(firstrun = True)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._pump_job = self.after(UI_POLL_MS, self._pump)
        if load_api:
            self.get_api_url()
            if not self.api_url:
                self.destroy()
                return
            self.refresh_livestreams()

    def get_api_url(self, from_file: bool = True) -> None:
        """Get the API URL, requesting it from the user if necessary"""
        url_path = resolve_config_path(CONFIG.get("apiURLFile", "api_url.txt"))
        if from_file:
            try: #Load the API URL from memory
                self.api_url = url_path.read_text(encoding = "utf-8").strip() or None
            except FileNotFoundError:
                self.api_url = None
            if not self.api_url:
                self.get_api_url(from_file = False)
            return

        input_url = simpledialog.askstring(
            "Enter Your API URL",
            "Paste your Rumble API URL from https://rumble.com/account/livestream-api",
            parent = self,
        )
        if not input_url and not self.api_url: #No URL was input and we don't yet have one
            messagebox.showerror("Need API URL", "The program needs your Rumble API URL to access chat messages.", parent = self)
        elif input_url: #Set and save the new API URL
            self.api_url = input_url.strip()
            url_path.write_text(self.api_url + "\n", encoding = "utf-8")
            if self._phase == "config":
                self.refresh_livestreams()

    def reset_config(self) -> None:
        """Reset the configuration file to the default"""
        config_path = config_dir() / "config.toml"
        if config_path.exists():
            config_path.unlink()
        messagebox.showinfo("Configuration reset", "The configuration file was deleted and will be regenerated on the next launch.", parent = self)
        self.destroy()

    def configstate_build(self, firstrun: bool = False) -> None:
        """Build the GUI's initial configuration state view"""
        if firstrun:
            self.geometry("440x280")
            #Set up menu bar
            self.menubar = tk.Menu(self)
            self["menu"] = self.menubar
            self.menunames: list[str] = [] #The names of all the menus, for disabling later

            #File menu
            self.file_menu = tk.Menu(self.menubar)
            self.file_menu.add_command(label = "Change API URL", command = lambda: self.get_api_url(from_file = False))
            self.file_menu.add_command(label = "Reset config", command = self.reset_config)
            self.menubar.add_cascade(label = "File", menu = self.file_menu)
            self.menunames.append("File")

            #Poll duration menu
            self.duration_menu = tk.Menu(self.menubar)
            self.duration = tk.IntVar(self)
            self.duration.set(int(CONFIG.get("durationDefault", 60)))
            for label, seconds in CONFIG.get("durationOptions", {"1 minute": 60}).items():
                self.duration_menu.add_radiobutton(label = label, variable = self.duration, value = int(seconds))
            self.menubar.add_cascade(label = "Duration", menu = self.duration_menu)
            self.menunames.append("Duration")

            #Set up option frame
            self.option_frame = tk.Frame(self)
            self.option_frame.grid(row = OPT_FRAME_ROW, column = 0, sticky = tk.NSEW)
            self.rowconfigure(OPT_FRAME_ROW, weight = 1)

            self.status = tk.StringVar(self)
            self.status_display = tk.Label(self, textvariable = self.status)
            self.status_display.grid(row = STATUS_ROW, column = 0, sticky = tk.NSEW)

            self.stream_frame = tk.Frame(self)
            self.stream_frame.grid(row = STREAM_ROW, column = 0, sticky = tk.NSEW)
            tk.Label(self.stream_frame, text = "Livestream").grid(row = 0, column = 0, sticky = tk.W, padx = (0, 6))
            self.livestream_label_var = tk.StringVar(self)
            self.stream_box = ttk.Combobox(
                self.stream_frame,
                textvariable = self.livestream_label_var,
                state = "readonly",
            )
            self.stream_box.grid(row = 0, column = 1, sticky = tk.NSEW)
            self.stream_box.bind("<<ComboboxSelected>>", self._on_livestream_selected)
            self.refresh_streams_button = tk.Button(self.stream_frame, text = "Refresh", command = self.refresh_livestreams)
            self.refresh_streams_button.grid(row = 0, column = 2, sticky = tk.NSEW, padx = (6, 0))
            self.stream_frame.columnconfigure(1, weight = 1)

        while len(self.option_wgs) < MINIMUM_OPTIONS: #Make sure we have minimum options
            self.add_option(build = False)

        for i, option_wg in enumerate(self.option_wgs): #Pack all the option frames
            option_wg.place_on_row(i)
            self.option_frame.rowconfigure(i, weight = 1) #Let option frames expand vertically
        self.option_frame.columnconfigure(0, weight = 1) #Let option fields expand horizontally
        self._sync_delete_buttons()

        if firstrun: #Create add option and start buttons
            self.add_option_button = tk.Button(self, text = "+", command = self.add_option)
            self.add_option_button.grid(row = ADD_BTTN_ROW, sticky = tk.NSEW)
            self.rowconfigure(ADD_BTTN_ROW, weight = 1)

            self.start_button = tk.Button(self, text = "Start poll", command = self.start_poll)
            self.start_button.grid(row = START_BTTN_ROW, sticky = tk.NSEW)
            self.rowconfigure(START_BTTN_ROW, weight = 1)

            self.columnconfigure(0, weight = 1)

    def _sync_delete_buttons(self) -> None:
        allow = len(self.option_wgs) > MINIMUM_OPTIONS
        for option_wg in self.option_wgs:
            option_wg.enable_delete = allow

    def _stream_widgets_alive(self) -> bool:
        try:
            return self.stream_box is not None and self.stream_box.winfo_exists()
        except tk.TclError:
            return False

    def _set_stream_controls_locked(self, locked: bool) -> None:
        if not self._stream_widgets_alive():
            return
        if locked or self._livestream_loading or not self.livestream_choices:
            self.stream_box["state"] = tk.DISABLED
        else:
            self.stream_box["state"] = "readonly"
        if self.refresh_streams_button is not None:
            refresh_state = tk.DISABLED if locked or self._livestream_loading else tk.NORMAL
            self.refresh_streams_button["state"] = refresh_state

    def _sync_start_button(self) -> None:
        if self._phase != "config":
            return
        try:
            if not self.start_button.winfo_exists():
                return
        except tk.TclError:
            return
        if self._livestream_loading:
            self.start_button["state"] = tk.DISABLED
        else:
            self.start_button["state"] = tk.NORMAL

    def _selected_livestream_id(self) -> str:
        if self.livestream_label_var is None:
            return ""
        label = self.livestream_label_var.get().strip()
        if not label:
            return ""
        for choice in self.livestream_choices:
            if format_livestream_label(choice) == label:
                return choice.stream_id_b36
        return ""

    def _set_selected_livestream(self, stream_id: str) -> None:
        if self.livestream_label_var is None:
            return
        choice = find_livestream_choice(self.livestream_choices, stream_id)
        if choice is None:
            self.livestream_label_var.set("")
            return
        self.livestream_label_var.set(format_livestream_label(choice))

    def apply_livestream_choices(self, choices: list[LivestreamChoice], configured_id = None, previous_id = "") -> str:
        """Fill the selector from a snapshot list and return the pre-selected id."""
        self.livestream_choices = list(choices)
        self._livestream_loaded = True
        self._livestream_error = None
        if configured_id is None:
            configured_id = configured_livestream_id()
        selected_id = default_livestream_id(self.livestream_choices, configured_id, previous_id)
        if self._stream_widgets_alive():
            labels = [format_livestream_label(choice) for choice in self.livestream_choices]
            self.stream_box["values"] = labels
            self._set_selected_livestream(selected_id)
            self._set_stream_controls_locked(self._phase != "config")
        if self._phase == "config":
            self.status.set(livestream_status_text(self.livestream_choices, selected_id, configured_id))
            self._sync_start_button()
        return selected_id

    def refresh_livestreams(self) -> None:
        """Reload running livestreams on a worker thread."""
        if self._phase != "config" or not self.api_url:
            return
        self._livestream_generation += 1
        self._livestream_loading = True
        self.status.set("Loading livestreams...")
        self._set_stream_controls_locked(False)
        self._sync_start_button()
        LivestreamFetch(self.api_url, self.ui_queue, self._livestream_generation).start()

    def _on_livestreams(self, generation: int, choices: list[LivestreamChoice]) -> None:
        if generation != self._livestream_generation:
            return
        self._livestream_loading = False
        previous_id = self._selected_livestream_id()
        self.apply_livestream_choices(choices, previous_id = previous_id)

    def _on_livestreams_failed(self, generation: int, message: str) -> None:
        if generation != self._livestream_generation:
            return
        self._livestream_loading = False
        self._livestream_loaded = True
        self._livestream_error = message
        self.livestream_choices = []
        if self._stream_widgets_alive():
            self.stream_box["values"] = ()
            if self.livestream_label_var is not None:
                self.livestream_label_var.set("")
            self._set_stream_controls_locked(self._phase != "config")
        if self._phase == "config":
            self.status.set("Could not load livestreams.")
            self._sync_start_button()

    def _on_livestream_selected(self, _event = None) -> None:
        if self._phase != "config":
            return
        selected_id = self._selected_livestream_id()
        self.status.set(livestream_status_text(self.livestream_choices, selected_id, configured_livestream_id()))

    def _livestream_id_for_start(self) -> tuple[bool, str | None]:
        """Return whether start can proceed, and the livestream id to poll.

        When the selector has not loaded yet, fall back to the optional config id
        so a blank id still means the newest livestream.
        """
        if self._livestream_loading:
            messagebox.showerror("Livestreams loading", "Wait for the livestream list to finish loading.", parent = self)
            return False, None
        selected_id = self._selected_livestream_id()
        if selected_id:
            return True, selected_id
        if not self._livestream_loaded:
            return True, configured_livestream_id() or None
        if self._livestream_error:
            messagebox.showerror("Could not load livestreams", self._livestream_error, parent = self)
            return False, None
        if not self.livestream_choices:
            messagebox.showerror("You are not live", "Could not find any livestreams at the configured API URL.", parent = self)
            return False, None
        messagebox.showerror("Select a livestream", "Pick which running livestream to poll.", parent = self)
        return False, None

    def _set_config_locked(self, locked: bool) -> None:
        state = tk.DISABLED if locked else tk.NORMAL
        self.start_button["state"] = state
        self.add_option_button["state"] = state
        for name in self.menunames:
            self.menubar.entryconfig(name, state = state)
        for option_wg in self.option_wgs:
            option_wg.option_field["state"] = state
        self._set_stream_controls_locked(locked)
        if locked:
            for option_wg in self.option_wgs:
                option_wg.delete_button["state"] = tk.DISABLED
        else:
            self._sync_delete_buttons()
            self._sync_start_button()

    def add_option(self, build: bool = True) -> None:
        """Add an option to our list and possibly rebuild GUI"""
        self.option_wgs.append(OptionWidgetGroup(self))
        if build:
            self.configstate_build()

    def delete_option(self, option_wg: OptionWidgetGroup) -> None:
        """Delete an option"""
        if len(self.option_wgs) <= MINIMUM_OPTIONS:
            return
        option_wg.configstate_destroy()
        self.option_wgs.remove(option_wg)
        self.option_frame.rowconfigure(len(self.option_wgs), weight = 0) #Retighten the bottom row now that it is empty
        self.configstate_build()

    def start_poll(self) -> None:
        """Start the poll, and show results"""
        if self._phase != "config":
            return
        names = [option_wg.option_name.get().strip() for option_wg in self.option_wgs]
        problem = option_problem(names)
        if problem:
            messagebox.showerror(problem[0], problem[1], parent = self)
            return
        for option_wg, name in zip(self.option_wgs, names):
            option_wg.option_name.set(name)
        if not self.api_url:
            messagebox.showerror("Need API URL", "The program needs your Rumble API URL to access chat messages.", parent = self)
            return
        can_start, livestream_id = self._livestream_id_for_start()
        if not can_start:
            return

        self._phase = "connecting"
        self._snapshot = None
        self._deadline = None
        self.status.set("Connecting to chat...")
        self._set_config_locked(True)
        self.poll = Poll(
            self.api_url,
            names,
            duration = self.duration.get(),
            ui_queue = self.ui_queue,
            livestream_id = livestream_id,
        )
        self.poll.start()

    def _enter_running(self, deadline: float) -> None:
        self._phase = "running"
        self._deadline = deadline
        for option_wg in self.option_wgs:
            option_wg.switch_to_viewstate()
        self.add_option_button.destroy()
        self.start_button.destroy()
        for row in (ADD_BTTN_ROW, START_BTTN_ROW):
            self.rowconfigure(row, weight = 0)

        #Let the progress bars expand now
        self.option_frame.columnconfigure(0, weight = 0)
        self.option_frame.columnconfigure(1, weight = 1)

        if self.stream_frame is not None:
            self.stream_frame.destroy()
            self.stream_frame = None
            self.stream_box = None
            self.refresh_streams_button = None
            self.rowconfigure(STREAM_ROW, weight = 0)

        self.abort_button = tk.Button(self, text = "Abort poll", command = self.abort_poll)
        self.abort_button.grid(row = ABORT_BTTN_ROW, columnspan = 2, sticky = tk.NSEW)
        self._refresh_status()

    def abort_poll(self) -> None:
        """End the poll prematurely"""
        if self.poll is None or self._phase != "running":
            return
        self.poll.request_stop("aborted")
        if self.abort_button is not None:
            self.abort_button["state"] = "disabled"
            self.abort_button["text"] = "Aborting..."

    def _apply_snapshot(self, snapshot: dict) -> None:
        """Update the displayed percentages"""
        self._snapshot = snapshot
        total = snapshot["total"]
        for option_wg in self.option_wgs:
            count = snapshot["counts"].get(option_wg.option_name.get(), 0)
            option_wg.percentage = 0 if total == 0 else 100 * count / total

    def _refresh_status(self) -> None:
        votes = 0 if self._snapshot is None else self._snapshot["total"]
        if self._deadline is None:
            self.status.set("Votes: " + str(votes))
            return
        remaining = max(0, int(self._deadline - time.monotonic() + 0.5))
        self.status.set("Votes: " + str(votes) + "\nApprox " + str(remaining) + " seconds remaining.")

    def _on_connect_failed(self, title: str, message: str) -> None:
        self._phase = "config"
        self.poll = None
        self.status.set("")
        if self.winfo_exists() and self._phase_widgets_alive():
            self._set_config_locked(False)
            self.refresh_livestreams()
        if self._closing:
            return
        messagebox.showerror(title, message, parent = self)

    def _phase_widgets_alive(self) -> bool:
        try:
            return self.start_button.winfo_exists()
        except tk.TclError:
            return False

    def _on_finished(self, snapshot: dict, reason: str, error_message: str | None) -> None:
        """Show the poll winner"""
        self._phase = "done"
        self._apply_snapshot(snapshot)
        self._refresh_status()
        if self.abort_button is not None:
            self.abort_button["state"] = "disabled"
            self.abort_button["text"] = "Ended"
        if self._closing:
            return
        if reason == "error":
            messagebox.showerror("Poll failed", error_message or "The poll failed.", parent = self)
            return
        messagebox.showinfo(RESULT_TITLES.get(reason, "Poll complete"), result_text(snapshot, reason), parent = self)

    def _on_close(self) -> None:
        self._closing = True
        if self._pump_job is not None:
            try:
                self.after_cancel(self._pump_job)
            except tk.TclError:
                pass
            self._pump_job = None
        if self.poll is not None:
            self.poll.request_stop("aborted")
        self.destroy()

    def _pump(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        try:
            while True:
                event = self.ui_queue.get_nowait()
                kind = event[0]
                if kind == "started" and self._phase == "connecting":
                    self._enter_running(event[1])
                elif kind == "update" and self._phase == "running":
                    self._apply_snapshot(event[1])
                    self._refresh_status()
                elif kind == "connect_failed":
                    self._on_connect_failed(event[1], event[2])
                elif kind == "livestreams":
                    self._on_livestreams(event[1], event[2])
                elif kind == "livestreams_failed":
                    self._on_livestreams_failed(event[1], event[2])
                elif kind == "finished" and self._phase in ("connecting", "running"):
                    if self._phase == "connecting":
                        self._enter_running(time.monotonic())
                    self._on_finished(event[1], event[2], event[3])
        except queue.Empty:
            pass
        except tk.TclError:
            return

        if self._phase == "running" and self.poll is not None and self._deadline is not None:
            if time.monotonic() >= self._deadline:
                self.poll.request_stop("complete")
            else:
                self._refresh_status()

        try:
            self._pump_job = self.after(UI_POLL_MS, self._pump)
        except tk.TclError:
            return


def main() -> None:
    window = PollWindow()
    try:
        alive = window.winfo_exists()
    except tk.TclError:
        return
    if alive:
        window.mainloop()


if __name__ == "__main__":
    main()
