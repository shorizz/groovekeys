# groovekeys

Your laptop's keyboard backlight, flashing in time with whatever music is playing:
Spotify, YouTube, games, anything. The idea comes from
[QWERTYgroove](https://github.com/zaenae/QWERTYgroove) (macOS only); groovekeys
brings it to Windows (and, untested so far, Linux).

![The groovekeys control page: a keyboard glowing white on the beat, the tempo, and a Start/Stop button](docs/screenshot.png)

- **Follows the beat.** An AI beat tracker ([Beat This!](https://github.com/CPJKU/beat_this))
  finds the song's pulse and predicts the next beats, so flashes land right on
  time instead of chasing every drum hit.
- **Nothing to set up for your sound.** It listens to what your computer plays.
  It never changes your audio devices, so a crash can't break your sound.

## What it works with

| | Status |
|---|---|
| Lenovo IdeaPad / ThinkBook on Windows 10/11 (Lenovo's EnergyDrv driver) | ✅ tested on an IdeaPad Slim 5 (14IPH11) |
| Speakers, wired and Bluetooth headphones | ✅ (Bluetooth delay is accounted for) |
| Linux (`/sys/class/leds/*kbd_backlight`, or UPower) | written, **not tested yet** |
| ThinkPad on Windows, other brands, RGB keyboards | not yet |

No admin rights are needed.

## Install (Windows)

1. Download or clone this folder.
2. In the folder, run in PowerShell:
   ```powershell
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```
   It installs the official Python 3.12 if you don't have it, sets up a private
   environment in `%LOCALAPPDATA%\groovekeys`, downloads the beat model
   (~191 MB, checked against its SHA-256 fingerprints), adds **groovekeys** to
   the Start menu and starts it.
   - `-AlwaysOn` also starts it with Windows.
   - `-NoLaunch` installs without starting.

Windows **Smart App Control** blocks unsigned programs, so groovekeys only runs
through the signed python.org Python. You don't need to turn Smart App Control off.

## Use

Start **groovekeys** from the Start menu. A control page opens in your browser at
**http://groovekeys.localhost:4747** (the same address on every computer; it only
ever reaches your own groovekeys):

- a live picture of your keyboard, the song's tempo and your audio device
- **Start / Stop**
- **Start with Windows**: *always on*. It runs quietly in the background and
  flashes whenever music plays; the Start menu entry then just opens its page.
- **Quit groovekeys**

Without *Start with Windows*, closing the page stops groovekeys.

There's nothing to tune: it flashes on every beat. It needs about 9 seconds of a
new song to learn the beat, and about a second to re-lock after you pause and
resume; meanwhile it flashes on the kick drum.

### Tips

- If your light was on **Auto** before, groovekeys turns it off when it stops
  (Windows can't set *Auto* back). Press **Fn+Space** to get *Auto* again.
- On **Bluetooth** headphones the sound comes out ~170 ms late; groovekeys waits
  for it automatically.
- It uses about 10% of the CPU while music plays (the beat tracker runs every few
  seconds, less once the tempo is steady) and almost nothing when it's quiet.

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File uninstall.ps1             # keeps your settings
powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Settings   # removes them too
```

## How it works

1. **Ears** (`audio/`): records what's playing (WASAPI loopback on Windows,
   PipeWire/PulseAudio monitor on Linux) and follows the default output device.
2. **Brain**: `analysis.py` (ported from QWERTYgroove) finds drum hits;
   `livebeat.py` runs Beat This! on the last 30 s every few seconds and predicts
   the next beats; live kicks keep the prediction in sync.
3. **Hands** (`lights/`): Lenovo EnergyDrv on Windows (~0.5 ms per switch, no
   admin), sysfs/UPower on Linux. The in-between "Mid" level is made by flipping
   Low/High 200 times a second.
4. **Timing** (`timing.py`): each flash is timed for when the sound actually comes
   out of your speakers or headphones.

## Development

Needs [uv](https://docs.astral.sh/uv/) and the python.org Python 3.12.

```powershell
uv sync
uv run python -m groovekeys              # control page
uv run python -m groovekeys.cli          # terminal version (--beats every|half|accent|off, --log FILE)
uv run python -m groovekeys --preview    # without touching the keyboard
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
  [musetric](https://huggingface.co/musetric/beat-this-onnx).
- [SaltwaterC/KeyboardBacklightForLenovo](https://github.com/SaltwaterC/KeyboardBacklightForLenovo)
  (MIT): how to talk to Lenovo's EnergyDrv.

See [LICENSE](LICENSE). groovekeys is MIT licensed.
