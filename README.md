# groovekeys

Your laptop's keyboard backlight, flashing in time with whatever music is playing:
Spotify, YouTube, games, anything. The idea comes from
[QWERTYgroove](https://github.com/zaenae/QWERTYgroove) (macOS only); groovekeys
brings it to Windows.

Unlike an app you open, groovekeys becomes **part of your laptop**: no window, no
buttons, nothing to start. Install it once and the keyboard follows the music from
then on. Press **Ctrl+Alt+G** to switch it off (watching a film?) and again to switch it
back on; the light blinks twice for off, once for on, and off stays off until you press it again.

- **Always there.** It starts with every login and runs invisibly. If something goes
  wrong (say the sound device isn't ready yet), it quietly tries again.
- **Gives the light back.** A few seconds after the music stops, your keyboard light
  goes back to however you had it, Off, Low, High or Auto (Fn+Space works as usual). Music starts, it takes over.
- **Only for music.** Films, videos and talking don't make it flash: it takes the light
  only once it's sure there's a steady beat.
- **Stays out of your way.** Start typing and the flashing pauses; a couple of seconds
  after you stop, it's back on the beat. (It only notices *that* you're typing, never
  *what*: nothing is recorded.)
- **Feels the song.** Quiet parts get soft flashes on every other beat, loud choruses
  and drops get long, hard ones. It compares each part with the rest of the same song,
  so it works at any volume.
- **Follows the beat.** An AI beat tracker ([Beat This!](https://github.com/CPJKU/beat_this))
  finds the song's pulse and predicts the next beats, so flashes land right on
  time instead of chasing every drum hit.
- **Nothing to set up for your sound.** It listens to what your computer plays.
  It never changes your audio devices, so a crash can't break your sound.

## What it works with

| | Status |
|---|---|
| Lenovo IdeaPad / ThinkBook on Windows 10/11 (Lenovo's EnergyDrv driver) | ✅ tested on an IdeaPad Slim 5 (14IPH11) |
| Speakers, wired and Bluetooth headphones | ✅ |

No admin rights are needed.

## Install (Windows)

1. Download or clone this folder.
2. In the folder, run in PowerShell:
   ```powershell
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```
   It installs the official Python 3.12 if you don't have it, sets up a private
   environment in `%LOCALAPPDATA%\groovekeys`, downloads the beat model
   (~83 MB, checked against its SHA-256 fingerprints), adds groovekeys to your
   Startup folder (runs at login, no window) and turns it on.
   - `-NoLaunch` installs without turning it on now; it starts at your next login.

Windows **Smart App Control** blocks unsigned programs, so groovekeys only runs
through the signed python.org Python. You don't need to turn Smart App Control off.

## Use

Just play music. There's nothing to tune: it flashes on every beat. It needs about
9 seconds of a new song to learn the beat, and about a second to re-lock after you
pause and resume; meanwhile it flashes on the kick drum.

To check on it (from the groovekeys folder):

```powershell
& "$env:LOCALAPPDATA\groovekeys\venv\Scripts\python.exe" -m groovekeys --status
```

If something seems off, `%LOCALAPPDATA%\groovekeys\groovekeys.log` says what happened.

### Tips

- If your light was on **Auto**, it goes back to *Auto*.
- If your light is **off**, groovekeys leaves it off. Turn it on (Fn+Space) and it joins in.
- It uses about 10% of the CPU while music plays (the beat tracker looks every second or
  so) and almost nothing when it's quiet or switched off.

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File uninstall.ps1             # keeps your settings
powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Settings   # removes them too
```

## How it works

1. **Ears** (`audio/`): records what's playing (WASAPI loopback) and follows the
   default output device.
2. **Brain**: `analysis.py` (ported from QWERTYgroove) finds drum hits;
   `livebeat.py` runs Beat This! on the last 30 s every few seconds and predicts
   the next beats; live kicks keep the prediction in sync.
3. **Hands** (`lights/`): Lenovo's EnergyDrv driver (~0.5 ms per switch, no
   admin). The in-between "Mid" level is made by flipping Low/High 200 times a
   second.
4. **Timing** (`timing.py`): each flash is timed for when the sound actually comes
   out of your speakers or headphones.
5. **Always on** (`controller.py`, `main.py`, `startup.py`): runs from the Startup
   folder with no window, checks itself every few seconds and restarts what stopped
   working. Only one copy runs; `--status` / `--quit` reach it over a local
   connection (`ipc.py`) that needs a secret key stored in your own user folder.

## Development

Needs [uv](https://docs.astral.sh/uv/) and the python.org Python 3.12.

```powershell
uv sync
uv run python -m groovekeys --preview    # run it here without touching the keyboard (Ctrl+C stops)
uv run python -m groovekeys --status     # what the running copy is doing
uv run python -m groovekeys.cli          # developer version (--beats every|half|accent|off, --log FILE)
uv run python -m pytest                  # tests (not pytest.exe: Smart App Control blocks it)
```

Put the model files in `models/beat_this/` (see `install.ps1` for the URLs and
fingerprints).

The installer installs the exact library versions in `requirements.lock.txt`, each
checked against its SHA-256. After changing dependencies, refresh it with
`uv export --format requirements-txt --no-dev --no-emit-project --no-header -o requirements.lock.txt`.

Tools used while tuning:

- `probe/probe_windows.ps1`: checks the keyboard light and how fast it can switch
- `groovekeys.record`: saves what groovekeys hears to a WAV
- `groovekeys.tap`: tap along to a recording to make an answer key
- [`experiments/`](experiments): things tried along the way and not used by the app
  (home-made beat trackers, snare detection, a kick filter, and the light tests that
  found the in-between brightness). Run them from the project folder, e.g.
  `uv run python -m experiments.staircase`.

## Credits

- [QWERTYgroove](https://github.com/zaenae/QWERTYgroove) by zz (MIT): the idea, and
  the analysis code in `groovekeys/analysis.py`.
- [Beat This!](https://github.com/CPJKU/beat_this) by Foscarin, Schlüter and Widmer,
  Institute of Computational Perception, JKU Linz (MIT); ONNX export by
  [OpenMIRLab](https://huggingface.co/openmirlab/beat-this-onnx) (MIT), mel filterbank from
  [musetric](https://huggingface.co/musetric/beat-this-onnx).
- [SaltwaterC/KeyboardBacklightForLenovo](https://github.com/SaltwaterC/KeyboardBacklightForLenovo)
  (MIT): how to talk to Lenovo's EnergyDrv.

See [LICENSE](LICENSE). groovekeys is MIT licensed.
