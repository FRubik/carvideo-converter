<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logos/logo-escuro.png">
    <img src="logos/logo-claro.png" alt="CarVideo Converter" width="420">
  </picture>
</p>

*Leia em [português](README.pt-BR.md).*

A video converter with a graphical interface for car head units. You drop the
videos in, it gives back files the unit actually plays — without figuring out by
trial and error which combination of parameters it accepts.

Built for personal use, tested on a **KX3 KC3200**. Not affiliated with KX3
Acessórios Automotivos: this is an independent project, and the model is
mentioned only to say which unit the recipe was validated on.

<p align="center"><img src="assets/prints/janela.png" alt="Main window converting a queue" width="620"></p>

## The problem

These units accept H.264 in MP4, but not every H.264 in MP4 plays. A file can
have the right codec, container and resolution and still not show up in the
list. Finding out why in the parking lot, one USB stick at a time, is slow.

The recipe here was isolated with 40-second clips cut from a video that did
**not** play, changing one parameter at a time:

| clip | what changed | result |
|------|--------------|--------|
| A | 1080p, Main profile | played |
| B | 720p, High profile | played |
| C | 720p, Main profile (control) | played |
| D | 1080p, High profile | played |
| E | original bitstream, no re-encode | **did not play** |
| F | original bitstream, audio re-encoded only | **did not play** |

The conclusion was counter-intuitive: **resolution, profile and audio have
nothing to do with it**. 1080p plays, High plays, 300 kbps audio plays. What
breaks it is in the source video bitstream — the failing file had `b-frames=2`
and `refs=4`, while every passing file has `b-frames<=1` and `refs<=3`. The two
go together in the re-encode and could not be separated, so the converter blocks
both.

That is why the output is always re-encoded, and `esta_conforme` (which decides
when the re-encode can be skipped) is deliberately strict.

## Requirements

- Python 3.10+
- `ffmpeg` and `ffprobe`
- `PyQt6` — on Arch: `pacman -S python-pyqt6`
- `mediainfo` (optional) — reads the number of reference frames. Without it,
  files that would already be ready are re-encoded as a precaution, which only
  costs time.

GPU acceleration through VAAPI is used when available; without it, it falls back
to `libx264` on the CPU automatically.

## Installation

```bash
./instalar.sh
```

Creates three things under `~/.local`, no sudo and nothing touched system-wide:

| path | what it is |
|------|------------|
| `~/.local/bin/carvideo-converter` | link to the `.py` in this directory |
| `~/.local/share/applications/carvideo-converter.desktop` | menu entry |
| `~/.local/share/icons/.../carvideo-converter.svg` | icon |

Since the executable is a **link**, editing the `.py` here takes effect
immediately, no reinstall. To remove everything: `./desinstalar.sh`.

Without cloning, the command alone can be installed with
[uv](https://docs.astral.sh/uv/) (PyQt6 comes from pip; `ffmpeg` still has to
be on the system):

```bash
uv tool install git+https://github.com/FRubik/carvideo-converter
```

This gives the `carvideo-converter` command, but no menu entry or "Open with"
— those come from `./instalar.sh`.

## Usage

From the application menu, or:

```bash
carvideo-converter                                # GUI
carvideo-converter video.mkv                      # GUI with the queue ready
carvideo-converter --cli video.mkv                # converts in the terminal
carvideo-converter --cli --preset 1080p video.mkv
carvideo-converter --cli ~/Videos/folder/         # the whole folder
```

A folder goes in whole, first level only (subfolders are left out). In the GUI,
use **Adicionar pasta...** (add folder) or drag the folder onto the list.

**Analysis first, then the work.** Before converting anything, the program
reads every video and shows the plan: each line says whether the video is
already in the car's format (remux only, seconds) or why it will be converted
(`converter: codec hevc, refs 4`), and below the list comes the summary — how
many are remuxes, how many are conversions and how many hours of video go to
the re-encode. When converting, the remuxes go first. The plan follows the
preset: change the quality and it is redone at once, without analysing again.

Video types are registered in the `.desktop` file, so **Open with → CarVideo
Converter** works from the file manager.

## Quality

| preset | resolution | bitrate ceiling |
|--------|------------|-----------------|
| `720p` (default) | 1280x720 | 2500 kbps |
| `1080p` | 1920x1080 | 4000 kbps |
| `480p` | 854x480 | 1000 kbps |

The default is 720p because the unit's screen is 1280x800: a 1080p file would be
scaled down on display anyway, costing a bigger file and more decoder work for no
visible gain.

The ceilings are low on purpose. The screen is a cheap 9" panel, seen from almost
a metre away, in a moving car — 2500 kbps at 720p is already more than it can
show. The old values (4000/5500) only made the file twice as heavy.

Bitrate is a **ceiling, not a target**. The real target is the source bitrate
reduced in the same proportion as the pixels drop, and never above the source —
re-encoding does not invent detail the file does not already have, and treating
the ceiling as a target turned an 800 MB 1080p into a 1.1 GB 720p.

The ceiling is the one for the **resolution the video will end up at**, not the
chosen preset's. Since the converter never upscales, a 480p under the 720p
preset stays 480p — and gets the 480p ceiling (1000 kbps), not the 720p's 2500.
Without this, a 3000 kbps 480p passed as "already ready" and went bloated onto
the stick.

## What it handles by itself

- **FAT32 limit.** Car USB sticks are usually FAT32, which does not accept files
  of 4 GB or more. If the conversion would exceed it, the bitrate is reduced and
  the reason shows up in the list. This also applies to the remux: a long film
  that passes every check but does not fit the stick is re-encoded instead of
  copied.
- **File names.** Strips accents and the characters FAT32 rejects, which is where
  the unit usually gets lost.
- **Needless re-encodes.** A file that is already in the right format is only
  remuxed (the streams copied to the output folder under a FAT32-safe name; the
  original stays where it is), in seconds instead of half an hour. "Right format" includes the
  bitrate: a 720p at 5500 kbps plays, but is re-encoded anyway, because copying
  it would deliver a file 2x bigger than the converter would make. Up to 25%
  above the resolution's ceiling is still just a remux, because there the gain
  does not pay for the loss of recoding.
- **Smaller videos.** Never upscales: a 480p stays 480p.
- **Failures.** Partial files are removed, so nothing is left in the folder that
  looks ready and only fails in the car.

## Tests

```bash
python -m unittest -v
```

Plain `unittest`, so it runs on the same system Python that already has PyQt6,
with nothing else to install. Unit tests cover the rules (scaling, bitrate
ceilings, FAT32, when to skip the re-encode); end-to-end tests generate
synthetic videos with `ffmpeg`, convert them and check what the unit would see
in the output (resolution, profile, b-frames, refs, audio). The GUI is tested
offscreen. Tests that need `ffmpeg` or PyQt6 are skipped when those are missing.

## Caveat

The recipe was validated on a single unit. On another model it is a good
starting point, not a guarantee — the short-clip method described above is more
useful than the values themselves.
