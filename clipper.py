"""Local Aditor bridge. Import the functions or run python clipper.py --help."""

import argparse
import acceleration
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
UPSTREAM = ROOT / "upstream" / "Aditor"
RUNTIME = ROOT / ".runtime"
TOOLS = ROOT / "tools"
# The Downloads build carries its own FFmpeg, FFprobe and yt-dlp. The
# Aditor engine and downloader also start FFmpeg as a child process.
if TOOLS.is_dir():
    os.environ["PATH"] = str(TOOLS) + os.pathsep + os.environ.get("PATH", "")
if (TOOLS / "ffmpeg.exe").is_file():
    os.environ.setdefault("ADITOR_FFMPEG",str(TOOLS/"ffmpeg.exe"))
    os.environ.setdefault("ADITOR_FFPROBE",str(TOOLS/"ffprobe.exe"))
DEFAULTS = dict(n=3, gap=20, before=8, after=4, max_len=90)


def _engine():
    if os.getenv("ADITOR_ENGINE"):
        return Path(os.environ["ADITOR_ENGINE"]).resolve(strict=True)
    name = "aditor.exe" if os.name == "nt" else "aditor"
    for directory in (UPSTREAM / "engine/target/release", RUNTIME):
        if (directory / name).is_file():
            return directory / name
    raise FileNotFoundError("Build upstream/Aditor/engine or run .\\setup-engine.ps1")


def _request(cmd, args, progress=None):
    """One isolated request. Aditor cancels analysis if stdin closes before result."""
    wire = json.dumps({"id": "1", "cmd": cmd, "args": args}, allow_nan=False)
    with tempfile.TemporaryFile() as log, subprocess.Popen(
        [_engine(), "ipc"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=log, text=True, encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)|acceleration.priority(),
    ) as proc:
        try:
            proc.stdin.write(wire + "\n")
            proc.stdin.flush()
            for line in proc.stdout:
                msg = json.loads(line)
                if msg.get("id") != "1":
                    continue
                if msg["type"] == "progress" and progress:
                    progress(msg["t"], msg["duration"])
                elif msg["type"] == "result":
                    return msg["data"]
                elif msg["type"] == "error":
                    detail = msg.get("stderr_tail", "")
                    raise RuntimeError(f"Aditor {msg['code']}: {msg['message']} {detail}".strip())
            log.seek(0)
            raise RuntimeError("Aditor stopped before replying. " + log.read().decode(errors="replace")[-1200:])
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def _source(video):
    path = Path(video).resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Expected a local video file, got {path}")
    return str(path)


def analyze(video, game="auto", *, aspect=None, force=False, progress=None,
            hwaccel=False, cache_dir=None):
    """Read the HUD. Returns the native cache document, including events and rounds."""
    if game not in ("auto", "apex", "valorant"):
        raise ValueError("Game must be auto, apex or valorant")
    args = dict(path=_source(video), profile_dir=str(UPSTREAM / "templates/icons"),
                cache_dir=str(cache_dir or RUNTIME / "cache"), beside=False, force=force,
                aspect=aspect, hwaccel=hwaccel)
    if game != "auto":
        args["game"] = game
    doc = _request("analyze", args, progress)
    if doc["analysis"]["status"] != "done":
        raise RuntimeError("Aditor returned incomplete analysis")
    return doc


def _number(value, field, *, positive=False):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < 0 or (positive and value == 0)):
        raise ValueError(f"Invalid {field}: {value!r}")
    return value


def _events(records, duration):
    if not isinstance(records, list):
        raise ValueError("Expected an array of event objects")
    seen = set()
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"Event {index} must be an object with t in seconds")
        event = dict(id=f"external-{index}", type="moment", score=1.0,
                     damage_line=False, counted=True, source="external")
        event.update(record)
        key = event["id"]
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError(f"Missing or duplicate event id: {key!r}")
        seen.add(key)
        if _number(event.get("t"), f"{key}.t") > duration:
            raise ValueError(f"Event {key} is past the end of the video")
        yield event


def plan_clips(events, duration, **options):
    """Turn Aditor events or external timestamp markers into native clip ranges."""
    _number(duration, "duration", positive=True)
    unknown = options.keys() - DEFAULTS.keys()
    if unknown:
        raise ValueError(f"Unknown settings: {sorted(unknown)}")
    params = DEFAULTS | options
    for key, value in params.items():
        _number(value, key, positive=key in ("n", "max_len"))
    if type(params["n"]) is not int or params["n"] > 2147483647:
        raise ValueError("n must be a positive 32-bit integer")
    return _request("autoclip", dict(events=list(_events(events, duration)),
                                     duration=duration, params=params))["clips"]


def _probe(video):
    return _request("probe", {"path": _source(video)})


def export_clips(video, clips, output):
    """Render only the supplied selections to new MP4 files. Never overwrite a file."""
    video = _source(video)
    folder = Path(output).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    duration = _probe(video)["duration"]
    jobs = []
    for index, clip in enumerate(clips, 1):
        start = _number(clip.get("start"), "start")
        end = _number(clip.get("end"), "end")
        if not start < end <= duration:
            raise ValueError(f"Invalid clip {index} for duration {duration}")
        target = folder / f"clip-{index:03d}.mp4"
        if target.exists():
            raise FileExistsError(target)
        jobs.append((start, end, target, clip))

    from studio_media import Layout, probe, render_clip
    meta = probe(video)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for start, end, target, clip in jobs:
            partial = Path(tmp) / target.name
            render_clip(video, meta, Layout(), {"marks":[], **clip}, partial, landscape=True)
            _number(_probe(partial)["duration"], "rendered duration", positive=True)
        for _, _, target, _ in jobs:
            # Windows rename refuses to replace an existing destination.
            if os.name == "nt":
                (Path(tmp) / target.name).rename(target)
            else:
                os.link(Path(tmp) / target.name, target)
    return [str(target) for _, _, target, _ in jobs]


def _read_events(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(data, dict):
        data = data.get("events")
    if not isinstance(data, list):
        raise ValueError(f"{path} needs an event list or an object containing events")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", help="local video file")
    parser.add_argument("--game", choices=["auto", "apex", "valorant"], default="auto")
    parser.add_argument("--aspect", help="game render aspect, e.g. 4:3")
    parser.add_argument("--force", action="store_true", help="reanalyze even if cached")
    parser.add_argument("--events", help="use JSON markers instead of game detection")
    parser.add_argument("--add-events", action="append", default=[], help="append another marker file")
    parser.add_argument("--min-events", dest="n", type=int, help="Default 1 for VALORANT rounds, 3 otherwise")
    parser.add_argument("--short-highlights",action="store_true",
                        help="End after the last fight and skip long waits in scored VALORANT rounds")
    parser.add_argument("--before", type=float, help="Lead-in seconds (6 for VALORANT rounds, 8 otherwise)")
    for name in ("gap", "after", "max_len"):
        parser.add_argument("--" + name.replace("_", "-"), type=float, default=DEFAULTS[name],
                            help=f"seconds (default {DEFAULTS[name]})")
    parser.add_argument("--export", action="store_true", help="render all suggestions")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs", help="parent for a new run folder")
    args = parser.parse_args(argv)
    video = _source(args.video)
    params = {key: getattr(args, key) for key in DEFAULTS}
    if args.events:
        info = _probe(video)
        events = _read_events(args.events)
        game = "external"
    else:
        def report(t, duration):
            print(f"\rAnalyzing {t:.1f} / {duration:.1f} s", end="", file=sys.stderr, flush=True)

        doc = None
        if args.game in ("auto","valorant") and not args.add_events:
            try:
                import replay_hud
                from studio_media import probe
            except ImportError:
                pass
            else:
                try:
                    doc = replay_hud.analyze(video,probe(video),RUNTIME/"replay",report,force=args.force)
                except (OSError,RuntimeError,ValueError) as exc:
                    print(f"Replay check failed. Trying the standard HUD. {exc}",file=sys.stderr)
        if doc is None:
            doc = analyze(video, args.game, aspect=args.aspect, force=args.force, progress=report)
        print(file=sys.stderr)
        game, info, events = doc.get("game", "apex"), doc["video"], doc["events"]
    for file in args.add_events:
        events.extend(_read_events(file))
    use_rounds = game == "valorant" and not args.add_events and bool(doc.get("rounds"))
    if params["n"] is None:
        params["n"] = 1 if use_rounds else DEFAULTS["n"]
    if params["before"] is None:
        from studio_media import LEAD_IN
        params["before"] = LEAD_IN if use_rounds else DEFAULTS["before"]
    if use_rounds:
        from studio_media import highlights, probe
        if params["n"] < 1:
            raise ValueError("--min-events must be at least 1")
        for key in ("before", "after", "gap", "max_len"):
            _number(params[key], key, positive=key=="max_len")
        if any(r.get("winner") for r in doc["rounds"]):
            try:
                from feed_timing import refine
            except ImportError:
                print("Using Aditor timestamps. Install the studio packages to verify the HUD.",file=sys.stderr)
            else:
                doc = refine(video, probe(video), doc, RUNTIME/"timing")
                events = doc["events"]
        clips = highlights(doc, minimum=params["n"], before=params["before"], after=args.after,
                           gap=args.gap, full_round=not args.short_highlights)
        params["full_round"] = not args.short_highlights
    else:
        clips = plan_clips(events, info["duration"], **params)
    args.out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=args.out.resolve()))
    markers = [{k: v for k, v in event.items() if k != "name_sig"}
               for event in _events(events, info["duration"])]
    plan = dict(video=video, game=game, duration=info["duration"], params=params,
                events=markers, clips=clips)
    manifest = folder / "plan.json"
    manifest.write_text(json.dumps(plan, indent=2, allow_nan=False), encoding="utf-8")
    print(f"Saved {manifest}", file=sys.stderr)
    files = export_clips(video, clips, folder) if args.export and clips else []
    if not clips:
        print("No qualifying clips. Review the markers and --min-events.", file=sys.stderr)
    return dict(plan=str(manifest), clips=clips, files=files)


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"Clipping failed: {exc}")
