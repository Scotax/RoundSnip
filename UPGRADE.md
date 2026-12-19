# RoundSnip 3.0

This is the development copy. Keep personal folders out of source control.
The Windows deliverable is in `outputs/Windows/RoundSnip-3.0.0-Windows-x64.zip`.
See [START-HERE.txt](START-HERE.txt) for controls, privacy, and limitations.

## Changes

| Stage | Delivered |
| --- | --- |
| 2.0 | Automatic encoder probing, GPU decode where available, software retry, persistent two-stage queue, priority, ETA, notifications and resource indicators |
| 2.1 | Optional HUD and audio pass, name template matching, medal, headshot and clutch cues, ranking, confidence review, Apex events and audio-peak mode |
| 2.2 | Optional approach timing, silence trims, waveform, camera tracking, punch-ins, multikill slow motion, local SRT captions, thumbnails, canvas sizes and presets |
| 2.3 | Folder monitoring, automatic exports, montage assembly, trained checklist ranking and optional shutdown confirmation |
| 3.0 | Standalone x64 Windows runtime, portable launcher, per-user installer and opt-in GitHub release downloads |

## Developer checks

Run these commands from PowerShell in the development folder.

```powershell
.\.venv\Scripts\python.exe -m unittest test_upgrade test_review test_studio test_links test_timing test_rounds test_replay test_clipper
.\.venv\Scripts\python.exe -B build_release.py
```

The packaging script expects the local Python 3.14 installation, the .venv, the 64-bit .NET Framework compiler, the Aditor checkout, models, notices and the tools in this development copy. It always builds a fresh directory. It runs the executable checks with --check and verifies the ZIP. Publish only a clean build after reviewing dependency licenses, corresponding sources and signing. The installer creates versioned directories in the current user's LocalAppData. Older installations and their media are separate.

Captioning requires a build of FFmpeg with the whisper filter and [Whisper Tiny](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-tiny.bin) in `models/ggml-tiny.bin`. Its SHA-256 is `be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21`. This model is included in the Windows ZIP and excluded from the GitHub source folder.

## Release channel

Updates are off by default. For a future public GitHub Release, use a stable tag such as `v3.0.1`, set the version in updater.py and launcher.cs, and attach a file named `RoundSnip-3.0.1-Windows-x64.zip`. Use the matching version in the installer destination. Enter the trusted repository in Studio → Updates. The client compares the version and verifies the digest on the GitHub asset. It never executes downloaded code. Distribution and code signing are separate steps.

## Scan behavior

The default pipeline keeps the existing one-clip-per-round rule. Detailed HUD signals and audio levels are cached separately by source identity. The optional name detector compares rendered letter shapes with the attacker side of the original feed. It works best with clear Latin-script names. It does not read arbitrary cropped or redesigned HUDs. The evidence scores are simple heuristics. The trained ranking model uses checklist decisions to order clips. It does not replace the game detector. Bright overlays, spectators, music and commentary can still produce false signals. Look at the original footage before sharing.
