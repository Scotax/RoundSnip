"""Media pipeline shared by the desktop editor and the live worker."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
import hashlib
import json
import math
import os
import shutil
import subprocess as sp
import tempfile
import uuid

import clipper
import acceleration

ROOT = clipper.ROOT
SHORTS = ROOT / "Shorts"
FF = os.getenv("ADITOR_FFMPEG") or "ffmpeg"
PROBE = os.getenv("ADITOR_FFPROBE") or "ffprobe"
HIDDEN = getattr(sp, "CREATE_NO_WINDOW", 0)
EXTS = {".mp4", ".mkv", ".webm", ".mov", ".ts", ".m4v"}
# Leave room for four HUD rows without copying the scoreboard into the inset.
FEED = (0.704, 0.078, 0.294, 0.17)
LEAD_IN = 6
REACTION = 3
KEEP_GAP = 10


class Cancelled(Exception):
    pass


def run(args, timeout=30):
    p = sp.run(args, capture_output=True, creationflags=HIDDEN, timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace")[-600:] or "Could not read media")
    return p.stdout


# Cache small probe results only. Never retain frames, file handles or mutable project state.
from copy import deepcopy
from functools import lru_cache

def probe(path):
    try:
        p=Path(path).resolve()
        info=p.stat()
    except OSError:return _probe(path)
    return deepcopy(_probe_cached(str(p),info.st_size,info.st_mtime_ns,info.st_ino,PROBE))

@lru_cache(maxsize=192)
def _probe_cached(path,size,modified,identity,tool):
    return _probe(path)

def _probe(path):
    meta = json.loads(run([PROBE, "-v", "error", "-show_data_hash","sha256","-show_entries",
        "format=duration,format_name:stream=codec_type,width,height,avg_frame_rate,r_frame_rate,codec_name,duration,time_base,profile,level,extradata_hash,pix_fmt,sample_rate,channels,channel_layout,sample_aspect_ratio,color_space,color_range,color_transfer,color_primaries:stream_tags=title:stream_side_data=rotation",
        "-of", "json", str(path)]))
    v = next((s for s in meta["streams"] if s["codec_type"] == "video"), None)
    duration = float(meta.get("format", {}).get("duration", 0))
    if not v or not duration > 0 or not math.isfinite(duration):
        raise ValueError("No playable video or duration. Try a finished recording.")
    rate = v.get("avg_frame_rate", "0/0")
    if rate in ("0/0", "0/1"):
        rate = v.get("r_frame_rate", "0/0")
    if rate in ("0/0", "0/1"):
        rate = "30/1"
    tracks = [s.get("tags", {}).get("title") or s["codec_name"].upper()
              for s in meta["streams"] if s["codec_type"] == "audio"]
    return dict(width=v["width"], height=v["height"], duration=duration, rate=rate,
                fps=float(Fraction(rate)), audio=tracks, codec=v["codec_name"],
                container=meta["format"]["format_name"],
                signature=[{k:v for k,v in stream.items() if k not in ("duration","tags")}
                           for stream in meta["streams"]])


def snapshot(path, at, width=960):
    seek = max(0, at-5)
    return run([FF, "-v", "error", "-nostdin", "-ss", f"{seek:.6f}", "-i", str(path),
                "-ss", f"{max(0, at-seek):.6f}",
                "-frames:v", "1", "-vf", f"scale={width}:-2", "-threads", "1", "-q:v", "2",
                "-c:v", "mjpeg", "-f", "image2pipe", "-"])


def personal(doc):
    """Only positive local-player feed events. Derived multi-kill badges are not kills."""
    return [e for e in doc["events"] if e["type"] == "kill" and not e.get("deleted")
            and (e.get("counted") if e.get("counted_override") is None else e["counted_override"])]


def round_groups(doc):
    """Partition kills once, including unscored stretches between matches."""
    duration = doc["video"]["duration"]
    events = sorted((e for e in personal(doc) if 0 <= e["t"] <= duration),
                    key=lambda e: e["t"])
    groups = []
    cursor = index = match = number = 0
    last_end = None

    def take(end, label=None):
        nonlocal cursor, index
        if end <= cursor:
            return
        first = index
        while index < len(events) and (events[index]["t"] < end or end == duration):
            index += 1
        if index > first:
            groups.append((cursor, end, label, events[first:index]))
        cursor = end

    for r in sorted(doc.get("rounds") or [], key=lambda r: r["start"]):
        start, end = r["start"], r["end"]
        if not (math.isfinite(start) and math.isfinite(end) and start < end and end > cursor):
            continue
        take(min(start, duration))
        # Replays can skip whole rounds. Keep the number visible in the HUD.
        score = r.get("number") or r.get("ally", 0) + r.get("enemy", 0)
        if last_end is None or start > last_end + .01 or (score and score <= number):
            match += 1
            number = 0
        number = score or number + 1
        last_end = end
        # Aditor's VALORANT round_highlights assigns late feed rows to the
        # previous score change for three seconds. Explicit ranges stay exact.
        grace = 3 if doc.get("game") == "valorant" and r.get("winner") else 0
        take(min(end + grace, duration), (match, number))
    take(duration)
    return groups


def highlights(doc, before=LEAD_IN, after=REACTION, gap=KEEP_GAP, minimum=1,
               skip_idle=True, include_extra=False, full_round=True):
    """Use the full scored round by default. Unscored footage uses timed fights."""
    groups = round_groups(doc)
    scored = any(label for _, _, label, _ in groups)
    clips = []
    for lo, hi, label, events in groups:
        if len(events) < minimum:
            continue
        if not label:
            # Deathmatch and recordings with a hidden scoreboard have no round clock.
            if scored and not include_extra:
                continue
            times = {e["id"]: e["t"] for e in events}
            for c in clipper.plan_clips(events, doc["video"]["duration"], n=minimum,
                                        before=before, after=after, gap=gap, max_len=45):
                c.update(start=max(lo, c["start"]), end=min(hi, c["end"]),
                         marks=[times[i] for i in c["event_ids"]], checked=True)
                clips.append(c)
            continue
        marks = [e["t"] for e in events]
        # A late score update can occur after the next shop opens.
        result_end = doc.get("result_ends", {}).get(events[-1]["id"], hi)
        if not marks[-1] < result_end <= hi:
            result_end = hi
        cuts = []
        if not full_round and skip_idle:
            cuts = [(a+after, b-before) for a, b in zip(marks, marks[1:])
                    if b-a > gap and b-a >= before+after+1]
        clips.append(dict(id=f"round-{label[0]}-{label[1]}", origin="ai",
                          match=label[0], round=label[1], start=max(lo, marks[0]-before),
                          end=result_end if full_round else min(hi, marks[-1]+after),
                          full_round=full_round, cuts=cuts, checked=True,
                          event_ids=[e["id"] for e in events], marks=marks))
        if doc.get("replay") and any(r.get("partial") and r["end"]==hi for r in doc["rounds"]):
            clips[-1]["partial"]=True
    return clips


def clip_spans(clip):
    """Kept source intervals. The two trim handles always set the outer edges."""
    start, end = clip["start"], clip["end"]
    spans = []
    for a, b in clip.get("cuts", ()):
        if start < a < b < end:
            spans.append((start, a))
            start = b
    spans.append((start, end))
    return spans


def clip_length(clip):
    return sum(b-a for a, b in clip_spans(clip))


def clip_marks(clip):
    return [t for t in clip["marks"] if clip["start"] <= t <= clip["end"]]


def feed_limit(clip):
    """Clear the inset for the result, keeping a late final kill readable."""
    marks = clip_marks(clip)
    if clip.get("full_round") and marks:
        return max(marks[-1]+.85, clip["end"]-1.75)
    return math.inf


def show_feed(clip, at):
    marks = clip_marks(clip)
    return not marks or (at <= feed_limit(clip) and any(t-.14 <= at <= t+4 for t in marks))


def source_at(clip, elapsed):
    for a, b in clip_spans(clip):
        if elapsed < b-a:
            return a + max(0, elapsed)
        elapsed -= b-a
    return clip["end"]


def elapsed_at(clip, source):
    return sum(max(0, min(source, b)-a) for a, b in clip_spans(clip))


def skip_to(clip, source):
    for a, b in clip_spans(clip):
        if source < a:
            return a
        if source < b:
            break
    return source


def clamp(v, low, high):
    return min(max(v, low), high)


def even(n):
    return round(n/2)*2


def pixels(rect, width, height):
    x, y, w, h = rect
    w = clamp(even(w*width), 4, width//2*2)
    h = clamp(even(h*height), 4, height//2*2)
    return clamp(even(x*width), 0, width-w), clamp(even(y*height), 0, height-h), w, h


@dataclass
class Layout:
    mode: str = "none"
    camera: tuple | None = None
    external: str = ""
    offset: float = 0
    position: str = "top"
    feed: tuple = FEED
    feed_x: int = 162
    feed_y: int = 96
    feed_w: int = 756
    zoom: int = 100
    audio: int = 0
    mic: int = -1
    game_volume: int = 100
    mic_volume: int = 100

    def geometry(self, meta, height=1920):
        """Integer coordinates shared by QPainter preview and FFmpeg."""
        w, h = meta["width"], meta["height"]
        embedded = self.mode == "embedded" and self.camera
        cam = pixels(self.camera, w, h) if embedded else None
        panel = even(608*height/1920) if cam or (self.mode == "separate" and self.external) else 0
        gh = height - panel
        gy = panel if self.position == "top" else 0
        scaled = max(1080/w, gh/h) * self.zoom/100
        # Keep the crosshair at center. Tighten the field only for edge intrusions.
        if cam:
            x, y, cw, ch = cam
            dx = max(x-w/2, w/2-x-cw)
            dy = max(y-h/2, h/2-y-ch)
            needed = min(542/dx if dx > 0 else math.inf,
                         (gh/2+2)/dy if dy > 0 else math.inf)
            scaled = max(scaled, min(needed, scaled*1.5))
        sw, sh = min(even(1080/scaled), w//2*2), min(even(gh/scaled), h//2*2)
        game = (even((w-sw)/2), even((h-sh)/2), sw, sh)
        feed = pixels(self.feed, w, h)
        fw = even(min(self.feed_w, (gh-8)*feed[2]/feed[3]))
        fh = even(fw*feed[3]/feed[2])
        fx = clamp(even(self.feed_x), 0, 1080-fw)
        fy = clamp(even(self.feed_y), 0, gh-fh)
        return dict(cam=cam, panel=panel, cy=0 if gy else gh, game=game, gh=gh, gy=gy,
                    feed=feed, inset=(fx, fy, fw, fh))


def crop(rect):
    x, y, w, h = rect
    return f"crop={w}:{h}:{x}:{y}"


def open_span(args, path, meta, start, duration, rate, frames, decoder):
    """Decode through the cut, including the preceding GOP on unindexed streams."""
    lead = min(start, 6.0 if "mpegts" in meta["container"] else 1.0)
    seek = start-lead
    args.extend(decoder)
    if seek > 0:
        args.extend(["-ss", f"{seek:.6f}"])
    args.extend(["-t", f"{lead+duration+.15:.6f}", "-i", str(path)])
    # Use the same origin for both tracks. Resetting each to STARTPTS would
    # shift a late keyframe or a late audio packet to the beginning of the cut.
    samples = round(frames*48000 / Fraction(rate))
    video = (f"setpts=PTS-{lead:.6f}/TB,fps={rate}:start_time=0:round=near,"
             f"trim=end_frame={frames},setpts=PTS-STARTPTS")
    audio = (f"atrim=start={lead:.6f},asetpts=PTS-{lead:.6f}/TB,"
             f"aresample=48000:async=1:first_pts=0,apad=whole_len={samples},"
             f"atrim=end_sample={samples},asetpts=N/SR/TB")
    return video, audio


def filters(layout, meta, cam_meta, marks, source, clocks, feed_until=math.inf, fx=None, origin=0):
    fx=fx or {}
    g = layout.geometry(meta,fx.get("height",1920))
    if fx.get("focus") and not layout.camera:
        _,y,w,h=g["game"]
        x=even(max(0,min(meta["width"]-w,meta["width"]*float(fx["focus"])-w/2)))
        g["game"]=(x,y,w,h)
    inputs = ["base"]
    stages = [f"[{source}:v:0]{clocks[source][0]}[timed]"]
    if layout.feed_w:
        inputs.append("srcfeed")
    if g["cam"]:
        inputs.append("srccam")
    if len(inputs) > 1:
        stages.append(f"[timed]split={len(inputs)}" + "".join(f"[{i}]" for i in inputs))
    else:
        stages.append("[timed]null[base]")
    game_crop=crop(g["game"])
    if fx.get("follow") and not layout.camera and fx.get("focus"):
        start,pts=fx["follow"]
        # Ease toward motion in the verified window, then return to the anchor.
        step=2.5/len(pts)
        timeline=[(start-.55,x)]
        for i,point in enumerate(pts):
            tx=max(0,min(meta["width"]-w,point*meta["width"]-w/2))
            timeline.append((start+step*(i+.5),round(x+.45*(tx-x))))
        timeline.append((start+3.05,x))
        terms=[str(x)]
        for (a,prev),(b,pos) in zip(timeline,timeline[1:]):
            terms.append(f"({pos-prev})*clip((t-({a-origin:.4f}))/{b-a:.4f},0,1)")
        game_crop=f"crop={w}:{h}:'{'+'.join(terms)}':{y}"
    stages.append(f"[base]{game_crop},scale=1080:{g['gh']},setsar=1[baseaim]")
    if marks and fx.get("zoom") and fx.get("smooth"):
        pulses="+".join(f"max(0,1-abs(t-{t:.4f})/0.54)" for t in marks[:16])
        zoom=f"1+0.09*min(1,{pulses})"
        stages.append(f"[baseaim]scale=w='2*ceil(540*({zoom}))':h='2*ceil({g['gh']//2}*({zoom}))':eval=frame,crop=1080:{g['gh']},setsar=1[aim]")
    elif marks and fx.get("zoom"):
        gate="+".join(f"between(t,{m-.38:.4f},{m+.52:.4f})" for m in marks)
        stages+=["[baseaim]split[still][punch]",
                 f"[punch]crop=980:{even(g['gh']*980/1080)},scale=1080:{g['gh']},setsar=1[pushed]",
                 f"[still][pushed]overlay=shortest=1:enable='{gate}'[aim]"]
    else:stages.append("[baseaim]null[aim]")
    if layout.feed_w:
        x, y, w, h = g["inset"]
        # Only show the overlay near a detected kill. A manual clip has no
        # event times, so keep the user's inset visible throughout that clip.
        times = "+".join(f"between(t,{t-.14:.4f},{min(t+4,feed_until):.4f})" for t in marks)
        gate = f":enable='{times}'" if times else ""
        stages += [f"[srcfeed]{crop(g['feed'])},scale={w}:{h},setsar=1[feed]",
                   f"[aim][feed]overlay={x}:{y}:shortest=1{gate}[play]"]
    else:
        stages.append("[aim]null[play]")
    if g["panel"]:
        face = f"[srccam]{crop(g['cam'])}," if g["cam"] else f"[{source+1}:v:0]{clocks[source+1][0]},"
        if fx.get("tracking"):
            from editing import track_filter
            face+=track_filter(fx["tracking"],origin)
        stages.append(face + f"scale=1080:{g['panel']}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                      f"pad=1080:{g['panel']}:(ow-iw)/2:(oh-ih)/2:color=0x10131d,setsar=1[face]")
        order = "[face][play]" if layout.position == "top" else "[play][face]"
        stages.append(order + "vstack=inputs=2:shortest=1,setsar=1[v]")
    else:
        stages.append("[play]null[v]")
    if fx and fx.get("voice13"):
        __import__("creator13").balance(stages,source,clocks,fx,len(meta["audio"]))
        return ";".join(stages),True
    tracks = [(source, i) for i in range(len(meta["audio"]))]
    if cam_meta:
        tracks += [(source+1, i) for i in range(len(cam_meta["audio"]))]
    used, labels = set(), []
    for ix, level in [(layout.audio, layout.game_volume), (layout.mic, layout.mic_volume)]:
        if ix in used or not 0 <= ix < len(tracks) or not level:
            continue
        used.add(ix)
        src, channel = tracks[ix]
        label = f"[a{len(labels)}]"
        stages.append(f"[{src}:a:{channel}]{clocks[src][1]},volume={level/100:.3f}{label}")
        labels.append(label)
    if len(labels)==2 and fx.get("duck"):
        stages.extend(["[a1]asplit[voice][side]",
                       "[a0][side]sidechaincompress=threshold=0.035:ratio=6:attack=18:release=350[quiet]"])
        labels=["[quiet]","[voice]"]
    if labels:
        mixer = "amix=inputs=2:duration=longest:normalize=0," if len(labels) == 2 else ""
        stages.append("".join(labels) + mixer + "alimiter=limit=0.97:level=false:latency=1[outa]")
    return ";".join(stages), bool(labels)


def encode(args, seconds, progress, stop, cwd=None):
    with tempfile.TemporaryFile() as errors, sp.Popen(
        [FF, "-v", "error", "-nostdin", "-n", "-progress", "pipe:1", "-nostats", *args],
        stdout=sp.PIPE, stderr=errors, creationflags=HIDDEN|acceleration.priority(), cwd=cwd) as p:
        try:
            for line in p.stdout:
                if stop and stop.is_set():
                    raise Cancelled()
                if progress and line.startswith(b"out_time_us="):
                    t = line.partition(b"=")[2].strip()
                    if t.isdigit():
                        progress(min(1, int(t)/1e6/seconds))
            if p.wait():
                errors.seek(0)
                raise RuntimeError(errors.read().decode(errors="replace")[-700:] or "Encoding failed")
        finally:
            if p.poll() is None:
                p.kill()


def indexed_preview(path, meta, folder, progress=None, stop=None):
    """Give Qt a seek index for transport streams, even ones named .mp4."""
    if "mpegts" not in meta["container"]:
        return path
    if shutil.disk_usage(folder).free < path.stat().st_size*1.1 + 1024**3:
        raise OSError("Not enough temporary space for smooth seeking. Previewing the original file.")
    dest = Path(folder)/(uuid.uuid4().hex+".mkv")
    try:
        encode(["-i",str(path),"-map","0:v:0","-map","0:a?","-c","copy",
                "-map_metadata","-1","-map_chapters","-1",str(dest)],
               meta["duration"],progress,stop)
        result = probe(dest)
        if (abs(result["duration"]-meta["duration"])>.35
                or len(result["audio"])!=len(meta["audio"])):
            raise RuntimeError("The seek index does not match the original video.")
        return dest
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def render_clip(path, meta, layout, clip, output, progress=None, stop=None, *, landscape=False, nvenc=False, engine=None, fx=None):
    return render(path, meta, layout, clip["start"], clip["end"], output, progress, stop,
                  landscape=landscape, marks=clip_marks(clip), spans=clip_spans(clip), nvenc=nvenc,
                  feed_until=feed_limit(clip),engine=engine or acceleration.choice,fx=fx)


def render(path, meta, layout, start, end, output, progress=None, stop=None, *,
           landscape=False, marks=(), spans=None, nvenc=False, feed_until=math.inf, engine="CPU",fx=None):
    path, output = Path(path), Path(output)
    if output.exists():
        return False
    hardware=acceleration.pick(FF,"NVIDIA" if nvenc else engine)
    fx=fx or {}
    output.parent.mkdir(exist_ok=True, parents=True)
    spans = spans or [(start, end)]
    duration = sum(b-a for a, b in spans)
    if (not 0 <= start < end <= meta["duration"]+.001 or duration < .1
            or any(not start <= a < b <= end for a, b in spans)):
        raise ValueError("Adjust the clip start and end within the recording.")
    cam_meta = None
    if layout.mode == "separate" and not landscape:
        cam_meta = probe(layout.external)
        if start + layout.offset < 0 or end + layout.offset > cam_meta["duration"]+.05:
            raise ValueError("The webcam doesn't cover this clip. Check the sync offset or trim the clip.")
    # Seek to each fight separately, then join video and mixed audio in one encode.
    joined = len(spans) > 1
    args, stages, parts = [], [], []
    decoder = ["-threads", "3"] if joined else (["-hwaccel","auto"] if hardware!="CPU" else [])
    elapsed = encoded = 0
    for i, (a, b) in enumerate(spans):
        src = i * (2 if cam_meta else 1)
        elapsed += b-a
        frames = max(1, round(elapsed*meta["fps"])-encoded)
        encoded += frames
        clocks = {src:open_span(args,path,meta,a,b-a,meta["rate"],frames,decoder)}
        if cam_meta:
            clocks[src+1] = open_span(args,layout.external,cam_meta,a+layout.offset,
                                      b-a,meta["rate"],frames,decoder)
        if landscape:
            sound = bool(meta["audio"])
            stages.append(f"[{src}:v:0]{clocks[src][0]},pad=ceil(iw/2)*2:ceil(ih/2)*2[v]")
            if fx.get("voice13"):
                __import__("creator13").balance(stages,src,clocks,fx,len(meta["audio"]))
            elif sound:
                stages.append(f"[{src}:a:0]{clocks[src][1]}[outa]")
        else:
            graph, sound = filters(layout, meta, cam_meta, [t-a for t in marks if a <= t <= b],
                                   src, clocks, feed_until-a,fx,a)
            stages.append(graph)
        if joined:
            stages.append(f"[v]null[pv{i}]")
            parts.append(f"[pv{i}]")
            if sound:
                stages.append(f"[outa]anull[pa{i}]")
                parts.append(f"[pa{i}]")
    if joined:
        stages.append("".join(parts) + f"concat=n={len(spans)}:v=1:a={int(sound)}[v]"
                      + ("[outa]" if sound else ""))
    if fx.get("slow") and marks:
        from editing import slow_finish
        final=sum(max(0,min(b,marks[-1])-a) for a,b in spans)
        duration=slow_finish(stages,final,duration,meta["rate"],sound)
    if not landscape:
        from creator import overlays
        overlays(stages,fx,spans,marks,layout,meta)
    from finishing import filters as finish_filters
    sound=finish_filters(stages,args,fx,len(spans)*(2 if cam_meta else 1),duration,sound)
    args += ["-filter_complex", ";".join(stages), "-map", "[v]"]
    if sound:
        args += ["-map", "[outa]"]
    codec = acceleration.profile(hardware)
    if fx.get("eco") and hardware=="CPU":
        codec += ["-threads","2"]
        args[0:0]=["-filter_complex_threads","2"]
    args += ["-t", f"{duration:.6f}", "-map_metadata", "-1", "-map_chapters", "-1",
             *codec, "-pix_fmt", "yuv420p",
             "-r", meta["rate"], "-fps_mode", "cfr", "-c:a", "aac", "-ar", "48000",
             "-ac", "2", "-b:a", "192k", "-movflags", "+faststart"]
    if output.exists():
        return False
    tmp = output.with_name(uuid.uuid4().hex+".part.mp4")
    record=clipper.RUNTIME/"incomplete9"/(tmp.name+".json")
    try:
        record.parent.mkdir(exist_ok=True,parents=True)
        record.write_text(json.dumps([str(tmp.resolve()),os.getpid()]),encoding="utf-8")
    except OSError:pass
    try:
        try:
            encode(args+[str(tmp)], duration, progress, stop)
        except RuntimeError as exc:
            if hardware=="CPU" or (stop and stop.is_set()):
                raise
            acceleration.failed(hardware,exc)
            return render(path,meta,layout,start,end,output,progress,stop,landscape=landscape,
                          marks=marks,spans=spans,feed_until=feed_until,engine="CPU",fx=fx)
        info = probe(tmp)
        if not landscape and (info["width"], info["height"]) != (1080, fx.get("height",1920)):
            raise RuntimeError("Export dimensions do not match the portrait layout.")
        if abs(info["duration"]-duration) > max(.3, 2/meta["fps"]):
            raise RuntimeError("Incomplete video. Check source timestamps and camera sync.")
        if os.name == "nt":
            tmp.rename(output)
        else:
            os.link(tmp, output)
        return True
    finally:
        tmp.unlink(missing_ok=True)
        try:record.unlink(missing_ok=True)
        except OSError:pass


def output_path(folder, source, clip, layout, landscape=False, fx=None):
    path = Path(source)
    key = ["synced-v2", str(path.resolve()), path.stat().st_mtime_ns, clip["start"], clip["end"],
           asdict(layout), landscape, clip_marks(clip)]
    if clip.get("cuts"):
        key.append(clip_spans(clip))
    if fx:key.append(fx)
    marks = clip_marks(clip)
    if not landscape and layout.feed_w and marks and feed_limit(clip) < marks[-1]+4:
        key.append(feed_limit(clip))
    if layout.mode == "separate" and layout.external:
        key.append(Path(layout.external).stat().st_mtime_ns)
    digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:9]
    count = len(clip_marks(clip))
    label = f"{count}K" if count else "cut"
    start = int(clip["start"])
    stamp = f"{start//3600:02d}-{start//60%60:02d}-{start%60:02d}"
    kind = "wide" if landscape else "short"
    if fx and not landscape:kind={1080:"square",1350:"portrait"}.get(fx.get("height"),kind)
    prefix = f"M{clip['match']}_R{clip['round']:02d}_" if clip.get("round") else ""
    return Path(folder) / f"{path.stem[:38]}_{prefix}{stamp}_{label}_{kind}_{digest}.mp4"
