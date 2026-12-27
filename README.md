# Rumble Chat Poll program
Use the Rumble Livestream API to find your current stream, then tally chat votes from the internal chat SSE stream (via [Cocorum](https://github.com/thelabcat/cocorum)). Voters send an exact option name, or a number (`1` is the top option). Each account's first matching message counts.

## Installation
### Windows portable EXE
[Download EXE](https://github.com/thelabcat/rumble-chat-poll/releases/latest/download/rumble-chat-poll-win-x86_64.exe) (Windows only). It is one file and needs no installation. Older versions are on the [releases page](https://github.com/thelabcat/rumble-chat-poll/releases).

### Linux portable executable
[Download for Linux](https://github.com/thelabcat/rumble-chat-poll/releases/latest/download/rumble-chat-poll-linux-x86_64) (x86_64 only). Like the Windows EXE, it is one file and needs no installation. You may first have to mark it as executable (`chmod +x rumble-chat-poll-linux-x86_64`). It was built on Ubuntu 22.04, so it needs a system with a C library at least as new as that one (Ubuntu 22.04 or newer, Debian 12 or newer, a current Fedora or Arch, and so on). It also needs Tk (`libtk8.6` or the equivalent) and OpenSSL 3 (`libssl.so.3`). If you are on something older, or on ARM, run from source instead.

### From source
Python >= 3.12 and:

- [Cocorum](https://pypi.org/project/cocorum/) 3.4.0 or newer

PyPI may still list 3.3.0. Until 3.4.0 is published there, install from GitHub:

```
pip install git+https://github.com/thelabcat/cocorum.git@master
```

## Usage
To run from source, install the listed dependency, then run `rumble_chat_poll.pyw`. Don't edit `config_template.toml`. The program copies it to `config.toml` beside the script (or beside the frozen executable) the first time it runs.

1. On first launch the program reads your Rumble Livestream API URL from `api_url.txt` in that same directory. If the file is missing, it asks for the URL and saves it. You can get the URL [here](https://rumble.com/account/livestream-api).
2. Select the poll duration from the Duration menu.
3. Pick a running livestream from the Livestream dropdown. Each entry shows the stream title, base-36 id, and current viewer count. Click Refresh to reload the list. If only one stream is live, it is selected automatically. If several are live, the newest stream is selected and you can choose another.
4. Enter poll options. Delete is unavailable while only two options remain.
5. Click "Start poll". The window switches to option labels and percentage bars as votes arrive. A failed connection leaves you on the setup form so you can try again.
6. Click "Abort poll" to stop early. The tally shown at that moment is the result.
7. When the timer finishes, an alert names the winner. A tie names every option that shares the lead. If nobody voted, it says so.
8. The window stays open with the final ratios until you close it.

Votes are the option text after trimming whitespace, or a plain integer from 1 through the number of options. Matching is case-sensitive. `01` and `+1` are not numeric votes.

## Bundling yourself
The Windows EXE and the Linux executable are built by the `Release` GitHub workflow (`.github/workflows/release.yml`) whenever a release is published. To build one yourself, on the system it is for, from the repository root: install the dependencies and PyInstaller (`pip install -r requirements.txt pyinstaller`), then run `python .github/scripts/build_exe.py rumble-chat-poll-win-x86_64` (or `rumble-chat-poll-linux-x86_64`). The result appears in `dist-exe`. `python .github/scripts/smoke_test_exe.py dist-exe/rumble-chat-poll-win-x86_64.exe` checks that it starts (on Linux, run it under `xvfb-run` if you have no display). A Linux build only runs on systems with a C library at least as new as the one it was built on, so for other people to use it, build it on an old system, like the release workflow does with Ubuntu 22.04.

## License
Copyright 2026 Wilbur Jaywright d.b.a. Marswide BGL.

Licensed under the [Apache License, Version 2.0](LICENSE) (`http://www.apache.org/licenses/LICENSE-2.0`).

S.D.G.
