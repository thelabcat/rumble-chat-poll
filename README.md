# Rumble Chat Poll program
Use the Rumble Livestream API to find your current stream, then tally chat votes from the internal chat SSE stream (via [Cocorum](https://github.com/thelabcat/cocorum)). Voters send an exact option name, or a number (`1` is the top option). Each account's first matching message counts.

## Dependencies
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
3. Pick a running livestream from the Livestream dropdown. Each entry shows the stream title, base-36 id, and current viewer count. Click Refresh to reload the list. If only one stream is live, it is selected automatically. If several are live and `livestreamId` is blank, the newest stream is selected and you can choose another. Set `livestreamId` in `config.toml` only when you want that id pre-selected; leave it blank to pick in the GUI.
4. Enter poll options. Delete is unavailable while only two options remain.
5. Click "Start poll". The window switches to option labels and percentage bars as votes arrive. A failed connection leaves you on the setup form so you can try again.
6. Click "Abort poll" to stop early. The tally shown at that moment is the result.
7. When the timer finishes, an alert names the winner. A tie names every option that shares the lead. If nobody voted, it says so.
8. The window stays open with the final ratios until you close it.

Votes are the option text after trimming whitespace, or a plain integer from 1 through the number of options. Matching is case-sensitive. `01` and `+1` are not numeric votes.

S.D.G.
