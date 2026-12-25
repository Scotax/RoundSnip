"""Local OBS capture. Only finalized segments are read."""
import csv
from datetime import datetime
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import time
import uuid

import clipper
from feed_timing import refine
from studio_media import FF, HIDDEN, Layout, probe, render_clip, run, snapshot, highlights, personal
from facecam import find

OBS = "rtmp://127.0.0.1:19358/live/valorant"
ROUND_TIMEOUT = 210  # Bound storage if the scoreboard is absent, e.g. Deathmatch.


def stream_input(source,stop=None):
    if source == OBS:
        return ["-listen", "1", "-timeout", "3600", "-i", OBS]
    raise ValueError("Only local OBS capture is supported. Paste a recorded video link on Home.")


def capture_args(source, folder, segment_time=15,stop=None):
    return [FF, "-hide_banner", "-loglevel", "error", *stream_input(source,stop), "-map", "0:v:0",
            "-map", "0:a:0?", "-c", "copy", "-f", "segment", "-segment_time", str(segment_time),
            "-segment_list", str(folder/"closed.csv"), "-segment_list_type", "csv",
            "-reset_timestamps", "1", "-segment_format", "matroska", str(folder/"s%06d.mkv")]


def closed(folder):
    csvfile = folder/"closed.csv"
    if not csvfile.exists():
        return []
    data = csvfile.read_bytes()
    rows = csv.reader(data[:data.rfind(b"\n")+1].decode("utf8").splitlines())
    return [(folder/Path(name).name, float(start), float(end)) for name, start, end in rows]


class Rolling:
    """Watch the score in recent segments and retain footage of the open round."""
    def __init__(self, folder, destination, layout, notify, settings, auto=True):
        self.folder = folder
        self.destination = destination
        self.notify = notify
        self.layout = layout
        self.settings = {k:v for k,v in settings.items() if k!="game12"}
        self.game12=settings.get("game12","VALORANT")
        self.auto = auto
        self.consumed = 0.
        self.in_match = False
        self.count = 0
        self.buffer = []
        self.bookmarks=None
        self.session = datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:4]

    def join(self, entries):
        listing = self.folder/"join.txt"
        listing.write_text("".join(f"file '{p.name}'\n" for p, _, _ in entries), encoding="ascii")
        window = self.folder/"window.mkv"
        run([FF, "-v", "error", "-nostdin", "-y", "-f", "concat", "-i", str(listing),
             "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", str(window)], 90)
        return window,probe(window)

    def scan(self, entries):
        window,meta=self.join(entries)
        doc = clipper.analyze(window, "valorant", hwaccel=True, force=True, cache_dir=self.folder/"cache")
        return window, meta, doc

    def closed_rounds(self, doc, offset, final):
        # Aditor allows feed rows up to three seconds after a score change.
        # Keep a little more footage so the reaction is available too.
        limit = doc["video"]["duration"] - (0 if final else 3+self.settings["after"])
        return [r for r in doc.get("rounds", []) if r["end"] <= limit
                and offset+r["end"] > self.consumed+.5]

    def ready(self, doc, offset, final, media=None):
        length = doc["video"]["duration"]
        lo = max(0, self.consumed-offset)
        rounds = self.closed_rounds(doc, offset, final)
        events = [e for e in personal(doc) if e["t"] >= lo]
        if rounds:
            self.in_match = True
            self.consumed = offset + min(length, rounds[-1]["end"]+3)
        if final and self.in_match and self.consumed-offset < length:
            # Stop can land in the middle of the next round.
            rounds.append(dict(start=max(lo,self.consumed-offset), end=length))
        if rounds:
            # Keep the open round pending, including when the just-closed
            # round had zero kills. On Stop, include the partial final round.
            if not final:
                events = [e for e in events if e["t"] < self.consumed-offset]
            plan = dict(doc, events=events, rounds=rounds)
            if media and events:
                plan = refine(*media,plan)
            return [c for c in highlights(plan, **self.settings) if c.get("round")]
        if not final and length-lo < ROUND_TIMEOUT:
            return []
        self.in_match = False
        # With no score changes, release only the oldest complete groups.
        # Keep the latest footage in case a new match has just started.
        cutoff = length if final else lo+45
        clips = [c for c in highlights(dict(doc, events=events, rounds=[]), **self.settings)
                 if c["marks"][0] < cutoff or final]
        self.consumed = offset + max([cutoff] + [c["marks"][-1]+.45 for c in clips])
        return clips

    def highlights12(self,end,final,game):
        import threading,games,scout,topics10
        from types import SimpleNamespace
        # Use a bounded window with enough context on both sides. Keep older
        # segments solely for explicit bookmarks, never feed them through twice.
        entries=self.buffer[-3:]
        video,meta=self.join(entries)
        origin=entries[0][1]
        length=meta["duration"]
        self.notify("live_frame",(snapshot(video,length*.72),meta,self.layout))
        if self.auto:
            rect=find(video,length)
            if rect:self.layout.camera,self.layout.mode,self.auto=rect,"embedded",False
        if game!="Bookmarks only":
            stop=threading.Event()
            pack=games.current(game)
            hits,levels=games.scan(video,meta,pack,stop,self.notify,True,"Fast")
            opt=dict(game=game,reaction=True,verify10=True,speed="Performance",adapt=True)
            r=SimpleNamespace(path=video,meta=meta,profile=opt,levels=levels,detected_camera=self.layout.camera)
            scout.apply(r,hits,stop,self.notify)
            until=end if final else end-min(6,length*.3)
            for c in hits:
                at=origin+c["peak"]
                if at<self.consumed or at>until or not c.get("checked") or c.get("excluded"):continue
                if at-getattr(self,"last12",-100)<7:continue
                if not c.get("template") and (c.get("detection",0)<45 or c.get("quiet_screen")):continue
                name=self.destination/f"Live_{self.session}_{self.count+1:03d}.mp4"
                render_clip(video,meta,self.layout,c,name)
                topics10.finish(name,c,dict(game=game))
                self.count+=1;self.last12=at
                self.notify("saved",name)
            self.consumed=max(self.consumed,until)
        while len(self.buffer)>3 and self.buffer[0][2]<end-120:
            old,_,_=self.buffer.pop(0);old.unlink(missing_ok=True)
        self.notify("status",f"{game}  ·  {round(end)} s  ·  {self.count} saved")

    def process(self, entry, final=False):
        if entry:
            self.buffer.append(entry)
        if not self.buffer:
            return
        end = self.buffer[-1][2]
        if self.bookmarks:
            while not self.bookmarks.empty():
                seconds=self.bookmarks.get()
                chosen=[row for row in self.buffer if row[2]>end-seconds]
                window,meta=self.join(chosen)
                clip=dict(start=max(0,meta["duration"]-seconds),end=meta["duration"],marks=[])
                name=self.destination/f"Replay_{self.session}_{self.count+1:03d}.mp4"
                render_clip(window,meta,self.layout,clip,name)
                __import__("topics10").finish(name,clip,dict(game=getattr(self,"game12","Gameplay")))
                self.count+=1
                self.notify("saved",name)
        game=getattr(self,"game12","VALORANT")
        if game!="VALORANT":return self.highlights12(end,final,game)
        self.notify("status", f"Watching for round end   ·   {round(end)} s   ·   {self.count} saved")
        # Most scans only need recent footage. Re-read the complete round
        # when it closes, so overlapping scans never duplicate a kill.
        entries = self.buffer if final or end-self.consumed>=ROUND_TIMEOUT else self.buffer[-3:]
        window, meta, doc = self.scan(entries)
        length = meta["duration"]
        if self.auto:
            rect = find(window, length)
            if rect:
                self.layout.camera, self.layout.mode, self.auto = rect, "embedded", False
        self.notify("live_frame", (snapshot(window, length*.7), meta, self.layout))
        if len(entries) < len(self.buffer):
            if not self.closed_rounds(doc, entries[0][1], False):
                return
            window, meta, doc = self.scan(self.buffer)
        for clip in self.ready(doc, self.buffer[0][1], final, (window,meta)):
            if not clip["marks"]:
                continue
            stamp = f"{self.session}_{self.count+1:03d}_{len(clip['marks'])}K"
            name = self.destination / f"Live_{stamp}.mp4"
            render_clip(window, meta, self.layout, clip, name)
            self.count += 1
            __import__("topics10").finish(name,clip,dict(game="VALORANT"))
            self.notify("saved", name)
        # Leave pre-roll for the score glyph and any lingering feed rows.
        while len(self.buffer) > 1 and self.buffer[0][2] <= min(self.consumed-10,end-120 if self.bookmarks is not None else end):
            old, _, _ = self.buffer.pop(0)
            old.unlink(missing_ok=True)


def capture(source, destination, layout, notify, settings, stop, auto=True, segment_time=15, bookmarks=None):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    clipper.RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=clipper.RUNTIME) as tmp:
        folder = Path(tmp)
        rolling = Rolling(folder, destination, layout, notify, settings, auto)
        rolling.bookmarks=bookmarks
        rolling.game12=settings.get("game12","VALORANT")
        notify("status", "Waiting for OBS…" if source == OBS else "Connecting to stream…")
        cmd = capture_args(source, folder, segment_time,stop)
        with sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL, creationflags=HIDDEN) as p:
            next_index = 0
            try:
                while True:
                    if stop.is_set() and p.poll() is None:
                        try:
                            p.stdin.write(b"q\n")
                            p.stdin.flush()
                            p.wait(timeout=3)
                        except (OSError, sp.TimeoutExpired):
                            p.kill()
                            p.wait()
                    finished = p.poll() is not None
                    rows = closed(folder)
                    if next_index < len(rows):
                        if shutil.disk_usage(folder).free < 1024**3:
                            raise RuntimeError("Live capture stopped. Less than 1 GB of free space.")
                        # Catch up after slow renders without dropping a segment.
                        entry = rows[next_index]
                        next_index += 1
                        rolling.process(entry, finished and next_index == len(rows))
                        if finished and next_index == len(rows):
                            break
                    elif finished:
                        if not rows and not stop.is_set():
                            raise RuntimeError("No video received. Check the stream address, OBS port and network.")
                        if rows:
                            rolling.process(None, True)
                        break
                    else:
                        if next_index == 0 and (folder/"s000000.mkv").exists():
                            notify("status", "Receiving video   ·   Buffering the first segment…")
                        time.sleep(.5)
                if p.returncode and not stop.is_set():
                    raise RuntimeError(f"Stream interrupted. {rolling.count} clips saved. Reconnect to continue.")
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        return rolling.count
