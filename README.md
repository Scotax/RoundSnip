# RoundSnip 13.0

A Windows x64 editor for finding, reviewing and exporting gameplay highlights locally. Process a single recording, queue several matches or build a two-camera edit.

**Just want to edit?** Get **RoundSnip-13.0.0-Windows-x64.7z** from the project's Releases page, extract everything and run **RoundSnip.exe**. The source download requires separate dependencies. See the [release guide](RELEASE.md), [privacy guide](PRIVACY.md) and [developer setup](CONTRIBUTING.md).

### First highlight

1. Open **AI Studio → Index videos** and choose local recordings.
2. Use **Highlights** to inspect the evidence, flag mistakes and mark favorites. Under **Accuracy**, compare your expected moments with the selected clips.
3. Open **Create**. Try “Top 3 vertical clips with slow motion”, choose your canvas, set **Captions** and export locally. For microphone recordings select a voice track in Studio → Editing.
4. Review the video and its post draft. YouTube is optional and uses your own OAuth client.

### Editing and analysis

Start the editable Windows app with **Start RoundSnip.cmd**. Use **Ctrl+K** to search commands. Read the [guide](START-HERE.txt) for scanning, troubleshooting and the Google desktop client setup.

Open **Home → AI Studio** to index local files, review missed moments, train personal rankings, plan clips and create two-camera exports. Try **Library and models → GTA VI** and add HUD examples for specific game events. The 518 entries are profiles. Most share activity detection and user-trained examples. Studio works without an account, API key or a running model server. Its local exports bypass automatic YouTube rules. Dialogue indexing is optional.

Use **Home → Plan a batch** for one selection across multiple files or links. Open **Studio → Post details** to customize locally generated topics, titles, descriptions and thumbnail choices. See **Game library** for counter regions, player attribution and context examples.

Use **YouTube → Connect channel** to authorize a channel with your own desktop OAuth client. **After export → Enable for this session** sends newly completed exports. Private review uploads privately. Leave it disabled for local-only editing. The API is optional. Keep authorization data, client files, projects and recording folders out of release archives.

Use Dashboard to search open clips, recent projects and jobs. See the [13.0 release changes](UPGRADE.md) for selective download, optional local vision review and upload controls. Open Highlights to compare scored clips, review similar moments and teach a named local ranking profile. Ctrl+J opens AI Director. The montage timeline supports one video sequence, a continuous music track and a voiceover.

Batch public recording links and playlists, scan mixed gameplay with 518 profiles or a custom HUD example, and build a local highlight edit. Start with **Add multiple links**, **Game library** or **Auto edit**. Choose **Studio > System > Gaming mode** for a lighter queue while playing.

Use [Start RoundSnip.cmd](Start%20RoundSnip.cmd) for the editable development copy. See [START-HERE.txt](START-HERE.txt) for current controls and [UPGRADE.md](UPGRADE.md) for packaging and testing. Windows builds now use a portable core and optional Links, Captions and CaptionsLite ZIPs.

## Earlier technical reference

The following 3.0 notes describe the older full bundle. For current shortcuts, saved projects, packaging, available games, preview and editing effects use the 13.0 guide above.

# RoundSnip for Windows

Double-click the **RoundSnip** shortcut in this folder or [Start RoundSnip.cmd](Start%20RoundSnip.cmd). The desktop app is set up here. It uses local source files, records no screen or camera on its own and sends videos only when you authorize YouTube uploads. Leave the project folder, hidden `.venv`, `.runtime`, models, and upstream source together. The shortcut points to this PC's current project path.

The prepared Downloads copy includes the code, tests, model, Aditor, local media tools and a Python environment for this PC. Keep Python 3.14 installed. The folder can run independently of the previous project folder. Share the source-only copy in `outputs/RoundSnip-GitHub` if needed. Keep your video files and local cache private.

## Import a YouTube or Kick link

Use **Ctrl+V** or right-click and choose **Paste** in the link field on Home to start immediately, or type a link and press **Enter** or **Download & scan**. A dropped link also works. Use a public video you're allowed to download and edit. Public imports do not require your YouTube upload authorization.

- For a single YouTube video, replay, Short, or Kick replay or clip, RoundSnip downloads the video and audio into **Recordings**, verifies the media, and runs the normal facecam and VALORANT scan. It prefers up to 1080p60 and keeps the source on disk. The **Recordings** button opens this folder.
- Paste links to completed videos, Shorts, clips or replays. A YouTube replay shared with a `/live/` URL works once it has finished processing. Channel pages and active broadcasts cannot start a live capture from the link box.
- Use **Stop** to cancel. Partial downloads in `Recordings/.incoming` can resume when the service supports it. Pasting the same link again reuses a verified completed download with the same ID and title. The progress percentage can restart for a separate audio track.
- Use single public video links. Private, restricted, unavailable, and unsupported links can fail. Source availability and format options vary by platform. Keep yt-dlp up to date and leave space for both downloading and merging.

## Where your exports go

Choose **Export folder…** in the bottom bar to save MP4s directly in a folder of your choice. RoundSnip remembers it for future sessions in `.runtime/roundsnip.ini`. The default folder is **Shorts → Full rounds**. An export folder you previously chose still takes priority. Earlier clips remain in **Shorts → RoundSnip**. **Open folder** and **Review exports** use the current location. Changing the destination leaves existing files in place. Downloaded originals stay in **Recordings**.

## Playback

**Review clips** or double-click a suggestion to watch the vertical cut inside RoundSnip before export. Move through the list and use **Include in export** to change checkmarks. **Review exports** opens previously saved videos. **Play export**, **Test mix**, and double-clicking a live result use this player too. A preview uses the editor audio monitor. For the exact mixed audio, play a rendered file or use **Test mix**.

The player supports dragging the timeline, playback speed, volume, looping and automatic advance. **Space** plays or pauses, **Left/Right** moves one second, **P/N** switches clips, **L** toggles looping, **F** switches full screen and **Esc** closes the player.

For transport streams, even those named `.mp4`, RoundSnip builds a temporary, indexed copy for smooth seeking. This can take a little time and needs roughly the size of the source in temporary disk space. RoundSnip removes the copy when opening another batch or closing the app. If space is low, it plays the original. Exports always read the original, decode before each cut and trim audio and video together.

## Turn recordings into Shorts

1. Pick a recording from **On this computer**, browse for multiple files, or drop files on the window. The list shows up to three suggestions from Videos, Captures and Downloads, prioritizing names containing “valo”. **Use trimmed clips** skips the kill scan and treats each video as one cut.
2. Keep the original HUD visible. Aditor reads the highlighted local attacker and tracks the score. RoundSnip groups all personal kills from each detected round into one clip. For example, **M1 R07 · 4K** is match 1, round 7 with four kills. Deaths and extra multikill badges are excluded. Check the attacker name if a HUD overlay or spectator view could affect detection.
3. Click a clip to see its opening frame. Double-click or use **Play cut** to watch from the lead-in. Space toggles playback. Use **Set in**, **Set out**, the time fields in seconds, or **+ Manual clip** for missed plays. Check only the clips you want. Each loaded recording has its own checklist in the top file menu.
4. Check the green box. [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) estimates one fixed camera position from multiple frames. **Find face** checks near the current frame. Drag a new box over the camera to override it. If no camera is found, the initial layout uses gameplay only. For moving cameras use separate trimmed clips.
5. Choose **Layout → Default** to restore the original detected camera, top placement, zoom and kill feed for this recording. If no face was detected, this restores gameplay only. The reset leaves your trims and selections in place. In **Layout**, place the camera above or below the action. For a separate webcam file, set the sync offset to the webcam timestamp minus the matching game timestamp. For a clap at game second 5 and webcam second 7 enter **+2.00**. The file must cover the whole selected cut. Check both ends. The 1080 × 608 panel fits the reaction without stretching. The 1080 × 1312 gameplay panel keeps the crosshair centered. Adjust zoom to hide any duplicated camera edge.
6. Drag the inset in the vertical preview. To change its content select **Draw kill feed** under the original and drag over the HUD. It appears around kills, or throughout manual cuts. Set its width to zero to hide it. **Audio** lets you select the game and mic tracks, adjust gain, or mute either. **Test mix** renders up to six seconds for review in RoundSnip.
7. **Export selected** renders checked clips across loaded files to your chosen folder as 1080 × 1920 H.264 MP4 at the source frame rate with optional stereo 48 kHz AAC. An extra landscape export uses the first game audio track. Identical exports are skipped. Changing the trim or layout creates a different filename. The scan is cached in `.runtime/cache`. Trims and layout selections are session-only. Export before opening a different batch.

### Recorded VALORANT replays

Open the original landscape recording with the regular scan option. RoundSnip checks for the replay control in the lower right and the player card in the lower left. In replay mode it matches the main player's portrait and name on the attacker side of the kill feed, follows each victim as the rows scroll and reads the score to separate rounds. If the recording skips ahead, the clip ends at the last available gameplay. Hover over a clip to check its kill times and whether the replay skipped the result.

Keep the original HUD visible and stay on one player's perspective. Cropping, hidden controls, very small names and repeated camera switches can cause misses. The normal gameplay scanner still uses Aditor. Replay scan results are cached separately in `.runtime/replay`. The source-only package excludes both caches and recordings.

### Clip timing

- Keep the default **Minimum kills** of 1 for every round with a personal kill. Set it to 2 for multikill rounds only. The count applies to the whole round, even when the kills are far apart.
- **Play through the round result** is on by default. RoundSnip starts 6 seconds before the first personal kill and plays continuously through the end of that round. It keeps the time between kills and the rest of the round, including defuses and spectating. Each later round with a personal kill gets a separate clip. The lead-in and ending are limited by the recording and the round boundaries.
- RoundSnip checks the result banner against Aditor's score change. It aims to keep 3 seconds of the result and clears the kill-feed inset so you can read it. If the banner is hidden, the score change sets the ending. **Review exports** lists the newest recording first and plays its rounds in chronological order.
- Use **Clip timing → Before each fight (s)** to adjust the lead-in. For shorter highlights, turn off **Play through the round result**. You can then adjust the reaction time or skip long gaps between fights. **Play cut**, **Review clips**, and both export formats follow the same timing.
- RoundSnip checks the highlighted kill-feed row in the original video. When the same row is visible well before its marker, the app moves the timing earlier. Ambiguous rows keep the original timestamp. The first check takes extra time. Results are cached in `.runtime/timing`.
- Aditor allows late kill-feed rows up to 3 seconds after a score change. If the recording also contains unscored sections, enable **Include kills outside detected rounds** to see them. When no personal kills have round markers, RoundSnip groups nearby kills by time automatically. Reopening an older recording uses its cached detections. Existing exports stay in place.

## Local OBS capture

- **OBS on this PC** — Use a scene containing gameplay, an embedded facecam and mixed audio. In RoundSnip choose **OBS capture**, start the local receiver, then send the OBS Custom output to `rtmp://127.0.0.1:19358/live` with stream key `valorant`. This destination feeds RoundSnip locally. If OBS is already broadcasting elsewhere, keep that destination and use a second output or point RoundSnip at the existing live URL.
- OBS capture keeps the approach, all action, and the result of each qualifying round with the stream’s first audio track. RoundSnip watches overlapping 15-second segments and waits for the score to change before encoding. If no score change is detected for 210 seconds, it starts releasing older kills grouped by time. **Stop** finishes received footage, including a partial round in a detected match. Slow machines or long keyframe intervals can increase the delay. Interrupted connections may lose the unfinished tail. Use **Review exports** for playback.

## Studio setup on a fresh Windows PC

Use Python 3.14 x64 and FFmpeg/FFprobe with libx264 and AAC on PATH. For link imports, put the official [yt-dlp.exe](https://github.com/yt-dlp/yt-dlp/releases) on PATH. For YouTube, install [Deno](https://deno.com/) on PATH or place `deno.exe` in `.runtime` as on this PC. See [yt-dlp runtime setup](https://github.com/yt-dlp/yt-dlp/wiki/ejs). Follow the Aditor setup below, retain `models/yunet.onnx` with its [MIT notice](models/LICENSE-YuNet.txt), then run from PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-studio.txt
.\.venv\Scripts\python.exe -m unittest -v test_studio test_clipper test_links test_review test_rounds test_timing test_replay test_upgrade
.\.venv\Scripts\python.exe roundsnip.py
```

The studio uses PySide6, OpenCV, NumPy and the Aditor engine. Review their redistribution terms and those of your chosen FFmpeg build before shipping an installer. For a direct source walkthrough start with [roundsnip.py](roundsnip.py), [studio_media.py](studio_media.py), [facecam.py](facecam.py) and [live_capture.py](live_capture.py).

## Original landscape CLI and integration API

Double-click **Clip Video.cmd** on Windows or drop one recording onto it. Choose a game and the minimum number of events that make a highlight. Enter clip numbers to export, press Enter for all, or type `q` to keep only the plan. Each run creates its own folder in [outputs](outputs/). The original video stays in place.

For a first test, choose [knocks.mp4](upstream/Aditor/engine/tests/parity/media/knocks.mp4), Apex, and a minimum of **2**. This 12-second detector test contains two knockdowns, at 1 and 6 seconds. Aditor's default of 3 would produce no clips. The commands below run from this project folder in PowerShell.

```powershell
$sample = 'upstream/Aditor/engine/tests/parity/media/knocks.mp4'
python clipper.py $sample --game apex --min-events 2 --before 0.5 --after 1 --export
```

That exports **0.5–7.0 seconds**. For your own match, replace the path below. Omit `--export` to review suggestions without encoding.

```powershell
python clipper.py "C:\Videos\match.mp4" --game valorant --min-events 2 --export
```

Scored VALORANT rounds in the landscape command-line tool also run continuously from 6 seconds before the first personal kill through the round result. Use `--short-highlights --before 6 --after 3 --gap 10` for the shorter editing style. Apex, custom timestamp files and the standalone AutoClip API keep their original timing rules.

## What makes a highlight

The bridge calls Aditor's native Rust code. The recorder, Electron editor and live game integration are outside this starter. Analysis works on local files and needs no API key. Aditor calls the suggestions “AI” but uses image matching, tracking and timing rules. It does not understand dialogue or rank funny moments by itself.

1. [Analysis](upstream/Aditor/engine/src/analyze.rs) probes the recording and loads the matching profiles in [templates](upstream/Aditor/templates/). Set `--game apex` or `--game valorant` if auto detection fails. Use `--aspect 4:3` for a game rendered at 4:3.
2. [Apex](upstream/Aditor/engine/src/derive.rs) uses banner icons, name signatures and spectating intervals to separate real events from duplicates and spectated action. Some assists count. [VALORANT](upstream/Aditor/engine/src/valorant.rs) tracks the kill feed and scoreboard. Kills count toward ordinary clips. Deaths and derived round highlights are separate markers. Covered or moved HUD elements can cause missed events.
3. [AutoClip](upstream/Aditor/engine/src/autoclip.rs) drops deleted markers, applies counting overrides, sorts by time and groups consecutive events. By default at least 3 must occur with each gap at most 20 seconds. It adds 8 seconds before the first and 4 after the last, bounded by the recording. It splits overly long groups at large gaps, favoring splits that keep enough events on both sides. Overlaps merge if they fit within 90 seconds, otherwise the overlap is divided at its midpoint. Use `--min-events`, `--gap`, `--before`, `--after` and `--max-len` to tune these settings.
4. [The bridge](clipper.py) saves `plan.json` with source, settings, markers and ranges. It renders selected ranges with local FFmpeg as separate H.264 MP4s with the first audio track encoded as AAC when present. This uses CPU encoding and keeps the original framing. Aditor's desktop editor also has [keyframe copy and compilation modes](upstream/Aditor/app/src/main/export/plan.ts), which this starter omits.

## Use in another app

Python can import the three stages independently. Run them in a worker for a responsive UI. Keep clip IDs paired with the source video since two videos may have the same start times.

```python
from pathlib import Path
from clipper import analyze, plan_clips, export_clips

video = Path("upstream/Aditor/engine/tests/parity/media/knocks.mp4")
doc = analyze(video, game="apex", progress=lambda t, total: print(t, total))
suggestions = plan_clips(doc["events"], doc["video"]["duration"], n=2)
# Pass only clips accepted in your UI, with any start/end edits in seconds.
files = export_clips(video, suggestions[:1], "outputs/my-first-selection")
```

For Electron, Node or another backend, launch `python clipper.py VIDEO [options]` with an argument array. Read the single JSON object on stdout. It contains `plan` (the manifest path), `clips` and `files`. Progress and errors go to stderr. A successful empty list means no qualifying group. A nonzero exit indicates failure. The [native IPC protocol](upstream/Aditor/engine/src/ipc.rs) is another option if you later remove Python.

### Connect another GitHub project

Have its adapter output a JSON array like [examples/moments.json](examples/moments.json). Each object needs `t` in seconds from the start of the same recording. Optional fields include a unique string `id`, `type`, `source`, `score` and `counted` (default true for external markers). Choose the moments worth counting in the adapter. Scores alone have no effect on grouping. Deduplicate the same moment reported by multiple tools before combining their markers.

```powershell
# Use only another detector's markers. This also works with non-game video.
python clipper.py $sample --events examples/moments.json --min-events 2 --before 1 --after 1 --export

# Combine them with game detections. Repeat --add-events for more tools.
python clipper.py $sample --game apex --add-events examples/moments.json --min-events 3
```

A prior `plan.json` also works with `--events` for regrouping. To render hand-edited ranges directly, pass the saved `clips` list to `export_clips`. Choose a fresh folder to avoid collisions. Plans contain local paths and event data. Native caches under `.runtime/cache` can include HUD signatures. Keep them private. Use `--force` to rerun detection.

## Setup and source

This workspace already has the release engine and source tree. To recreate it on Windows use Python 3.11+, FFmpeg with libx264 and AAC, and FFprobe on PATH. The picker uses Tkinter. No pip packages are required.

- Keep [ShiQu1218/Aditor v0.4.11](https://github.com/ShiQu1218/Aditor/releases/tag/v0.4.11) in `upstream/Aditor`, including templates. For a fresh folder use `git clone --depth 1 --branch v0.4.11 https://github.com/ShiQu1218/Aditor.git upstream/Aditor`.
- To build from source with Rust stable, run `cargo build --locked --release --manifest-path upstream/Aditor/engine/Cargo.toml`. The bridge prefers this build over the extracted binary.
- Alternatively place the official `Aditor-Setup-0.4.11.exe` in Downloads and run `.\setup-engine.ps1` with 7-Zip installed. It checks the [release asset digest](https://api.github.com/repos/ShiQu1218/Aditor/releases/tags/v0.4.11) and extracts only the verified engine to `.runtime/aditor.exe` without launching the installer.
- Explicit executable paths can be supplied through `ADITOR_ENGINE`, `ADITOR_FFMPEG` and `ADITOR_FFPROBE`. Aditor's minimal bundled FFmpeg lacks libx264, so use a build with that encoder for export.
- Run `python -m unittest -v test_clipper`. Tests cover all 16 upstream AutoClip cases, the Apex test video, a VALORANT HUD strip placed in a synthetic recording with audio, JSON markers and output protection. These fixtures do not establish accuracy on a full match.

**Distribution.** Aditor is by ShiQu1218 and contributors. Its [engine manifest](upstream/Aditor/engine/Cargo.toml) specifies GPL-3.0-or-later. Retain the [license](upstream/Aditor/LICENSE) and [third-party notices](upstream/Aditor/THIRD_PARTY_NOTICES.md). Before distributing the engine, plan for corresponding source under GPL section 6. Review sections 4–6 and the licenses of other integrations before shipping a combined product. Running a subprocess alone does not settle which parts constitute a combined work. The original RoundSnip code has no separate public license declaration in this snapshot.
