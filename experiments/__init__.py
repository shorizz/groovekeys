"""Experiments from tuning groovekeys on real music. Not used by the app.

Run from the project folder, e.g. `uv run python -m experiments.dither`.

- beat.py, rhythm.py: early home-made beat trackers (replaced by Beat This!, livebeat.py)
- kick.py: per-hit kick filter for busy drum beats (too strict on normal songs)
- snare.py, snare_eval.py: snare detection that tries not to fire on singing, and
  its scoring against user taps (groovekeys.tap); ~60% found / ~50% real on song3
- dither.py, pickmid.py, staircase.py: keyboard light tests that found the fake
  "Mid" level (Low/High flipped 200x/s, 80% High) and the High->Mid->Low staircase
- dither_probe.py: same as dither.py
"""
