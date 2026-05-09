# Comfort Sounds

Drop short audio files here (.mp3, .wav, .ogg, .flac, .m4a) and reference them
by filename (with or without extension) when calling `play_comfort_sound`.

Suggested starter set:
- `calm_voice.mp3` — your own voice saying "it's okay, I'll be home soon"
- `white_noise.mp3` — 30–60s of pink/white noise
- `heartbeat.mp3` — slow heartbeat loop (puppies orient to it)

Played by `scripts/comfort_player_host.py` on the host machine via `paplay` /
`mpg123` / `ffplay`, routed to whatever sink PulseAudio/PipeWire has set as
default (pair a Bluetooth speaker first — see the script docstring).

This folder is git-ignored for your actual audio files; only this README is
tracked.
