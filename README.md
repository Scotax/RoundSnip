# RoundSnip 3.0

Read the [3.0 guide](START-HERE.txt) for the queue, automatic hardware selection, detection options, editing presets and folder watching. See [the upgrade notes](UPGRADE.md) for developer checks and packaging. The source folder excludes personal data and the speech model. The Windows ZIP includes the model.

# RoundSnip

RoundSnip is a Windows desktop editor that turns VALORANT gameplay into vertical clips. It scans the original recording with [Aditor](https://github.com/ShiQu1218/Aditor), groups likely personal kills, and places the facecam above or below the gameplay. Review detections and adjust framing before saving 1080 × 1920 MP4s locally.

## Getting started on Windows

Install Python 3.14 x64, Git and FFmpeg with FFprobe, libx264 and AAC. Make sure these commands are available in PowerShell. For online imports and the downloader tests, add [yt-dlp.exe](https://github.com/yt-dlp/yt-dlp/releases) to PATH. For YouTube also install [Deno](https://deno.com/).

Open PowerShell in the RoundSnip project folder. Aditor is a separate dependency. This repository does not bundle its source, templates or executable. Fetch the matching version for the templates and test data, then install the Python packages.

```powershell
git clone --depth 1 --branch v0.4.11 https://github.com/ShiQu1218/Aditor.git upstream/Aditor
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-studio.txt
```

Choose one way to set up the Aditor engine.

- **Windows release.** Install 7-Zip and download `Aditor-Setup-0.4.11.exe` from [the official release](https://github.com/ShiQu1218/Aditor/releases/tag/v0.4.11) into your Downloads folder. Run `.\setup-engine.ps1` in PowerShell. The script verifies the checksum and extracts only the engine into `.runtime`.
- **Build from source.** With Rust stable and the MSVC build tools installed, run `cargo build --locked --release --manifest-path upstream/Aditor/engine/Cargo.toml`. The app finds the release build automatically.

Double-click **Start RoundSnip.cmd** or run `.\.venv\Scripts\python.exe roundsnip.py`. Start with a local widescreen recording that has a visible kill feed. Review the suggestions before export, especially during spectating or when an overlay covers the HUD.

## Tests

After setting up the engine and yt-dlp, run the tests from PowerShell.

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_studio test_clipper test_links test_review test_rounds test_timing test_replay test_upgrade
```

## Third-party components

- Aditor v0.4.11 by ShiQu1218 and contributors, pinned to [6e559cb](https://github.com/ShiQu1218/Aditor/tree/6e559cb859cf76880feb78d76efc7afa9dc0fc38). See the [engine manifest](https://github.com/ShiQu1218/Aditor/blob/v0.4.11/engine/Cargo.toml), [GPL license](https://github.com/ShiQu1218/Aditor/blob/v0.4.11/LICENSE) and [third-party notices](https://github.com/ShiQu1218/Aditor/blob/v0.4.11/THIRD_PARTY_NOTICES.md).
- The [YuNet face detector](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) is included with its [MIT license](models/LICENSE-YuNet.txt).
- The app uses PySide6, NumPy, OpenCV and FFmpeg. Review the applicable licenses before distributing bundled builds.

## Import a YouTube or Kick link

Use **Ctrl+V** or right-click and choose **Paste** in the link field on Home to start immediately, or type a link and press **Enter** or **Download & scan**. A dropped link also works. Use a public video you're allowed to download and edit. The app never requests account credentials or uploads clips.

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
