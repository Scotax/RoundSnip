# RoundSnip 13.0.0 · Windows x64

## Getting started

1. For a new PC, download **RoundSnip-13.0.0-Windows-x64.7z**. Check its SHA-256 against the publisher's checksum list and extract the entire archive to a writable local directory.
2. Run **RoundSnip.exe**. **Setup.exe** is optional for a per-user installation. This build is unsigned.
3. Pick a game or use Auto detect. For offline highlights open **AI Studio → Index videos**. Review questionable results before exporting. In **Create**, choose **Captions → Off** for a video without subtitles. For offline speech recognition install a Captions pack in **Studio → System**.
4. Start with a short recording and verify the result in your media player. Keep your originals.

## Changes since 12.0

- Compare checked clips against manual event timestamps in **AI Studio → Accuracy**. See precision, recall, F1, extras and misses. Save references locally, export a report or apply a game-specific evidence threshold to subsequent scans. The suggestion is fitted to the current sample. Validate on other recordings.
- Auto detection compares trained HUDs at multiple timestamps. Category-specific scoring considers action before and after a peak. Quiet frames, conflicting player cues and weak sound-only events can be held for review.
- New editing presets include GTA Cinematic, Minimal Plus, Funny Moments Pro and Esports Elite. Optional second- or third-track voice mixing can reduce game volume during speech. Subtitle grouping uses the existing cue timing.
- New Gaming Shield and Quiet modes, compressed scan checkpoints, repeated-frame reuse and shared native clip comparisons reduce unnecessary work.
- YouTube review checks for incomplete templates, contact details and questionable title claims. Transfers recheck file changes, original approval settings and scheduling. Compare existing thumbnail designs and review uploaded video status.

## Which archive do I need?

| Package | Use |
| --- | --- |
| Full | Includes the runtime and media tools. Recommended for a new computer. |
| Lite | Requires a matching local FFmpeg and FFprobe tools directory. |
| Minimal | Requires both an existing compatible 10.0, 12.0 or 13.0 runtime and matching media tools. Keep both in place. |
| 12.0.0 to 13.0.0 patch | Extract over a duplicate of a clean **Full 12.0.0** portable release only. Keep the original. Never patch the development folder. |
| CaptionsLite or Captions ZIP | Optional local Whisper speech models. Choose one. |
| Links ZIP | Optional downloader and JavaScript runtime. Use with content you are authorized to download. |
| Source ZIP | For developers. Follow CONTRIBUTING.md for dependencies and tests. |

## Known limitations

The catalog has 518 game profiles. VALORANT and Apex Legends have dedicated detectors. Most games, including GTA VI, use shared signals with local examples and feedback. Specific event names require supporting signals or trained examples. Accuracy depends on recording quality and layout. The release does not claim 90% precision across games.

Command parsing uses a limited vocabulary. Microphone mixing requires distinct recorded tracks. It cannot extract a clean voice from a single mixed track. Speech quality depends on the model. Odia source captions require a matching subtitle file. A quality check cannot certify rights or detect every private detail in a frame. Live YouTube functionality depends on authorization, network access and the channel. Verify the selected account with a private test before public scheduling.

See START-HERE.txt for the full guide, PRIVACY.md for local data and THIRD-PARTY.txt in the Windows package for component notices.
