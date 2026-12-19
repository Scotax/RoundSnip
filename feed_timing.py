"""Check personal kill onsets and round results on the VALORANT HUD."""
from pathlib import Path
import hashlib
import json
from subprocess import TimeoutExpired
import tempfile

import cv2
import numpy as np

from studio_media import FF, Cancelled, round_groups, run

FPS = 8
WIDTH, HEIGHT = 600, 256
CENTERS = [28+round(i*39.2) for i in range(6)]


def highlighted_rows(frame):
    """Look only at the highlighted attacker side of a green-on-red row."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    for i, cy in enumerate(CENTERS):
        band = hsv[cy-14:cy+14, 60:580]
        teal = cv2.inRange(band, (62,45,95), (103,255,255))
        right = band[:,320:]
        red = cv2.inRange(right, (0,45,110), (11,255,255)) | cv2.inRange(right, (170,45,110), (179,255,255))
        if cv2.countNonZero(teal)<450 or cv2.countNonZero(red)<300:
            continue
        gold = cv2.inRange(band[:,:330], (19,85,150), (40,255,255))
        if cv2.countNonZero(gold)<150:
            continue
        border = cv2.inRange(hsv[cy-19:cy+19,60:410], (19,40,146), (44,255,255))
        if max(np.any(edge,axis=0).sum() for edge in (border[:5],border[-5:])) >= 40:
            yield i


def earlier_by(frames, mark):
    """Trace the victim name and icon backwards as the feed scrolls up.

    Never add a kill. Only move a late marker if the same highlighted row
    persists across the marker and has a visible onset in this window.
    """
    anchor = mark+2
    if mark < 5 or anchor >= len(frames):
        return 0
    rows = list(highlighted_rows(frames[anchor]))
    if not rows:
        return 0
    gray = [cv2.cvtColor(f,cv2.COLOR_BGR2GRAY) for f in frames[:anchor+1]]
    corrections = []
    for row in rows:
        cy = CENTERS[row]
        template = gray[anchor][cy-12:cy+12,382:582]
        if template.std()<20:
            continue
        first = anchor
        for j in range(anchor-1,-1,-1):
            # A row can only have occupied the same slot or a lower one earlier.
            candidates = []
            for slot in range(row,len(CENTERS)):
                y = CENTERS[slot]
                patch = gray[j][y-15:y+15,380:584]
                score = cv2.matchTemplate(patch,template,cv2.TM_CCOEFF_NORMED).max()
                candidates.append((float(score),slot))
            score,slot = max(candidates)
            if score < .68:
                break
            row,first = slot,j
        if first <= 1 or first > mark+1:
            continue
        corrections.append(max(0,mark-first)/FPS)
    # Prefer a newer kill over an older row still visible in the feed.
    shift = min(corrections,default=0)
    return shift if .5 <= shift <= 3.75 else 0


def read_feed(path, meta, t):
    start = max(0,t-4.5)
    lead = min(start, 5 if "mpegts" in meta["container"] else 1)
    count = round((t-start)*FPS)+3
    scale = "" if (meta["width"],meta["height"])==(1920,1080) else "scale=1920:1080,"
    graph = (f"fps={FPS}:start_time={lead:.6f},setpts=PTS-STARTPTS,"
             f"{scale}crop={WIDTH}:{HEIGHT}:1316:84")
    buf = run([FF,"-nostdin","-v","error","-ss",f"{start-lead:.6f}","-i",str(path),
               "-an","-vf",graph,"-frames:v",str(count),"-fps_mode","passthrough",
               "-pix_fmt","bgr24","-f","rawvideo","pipe:1"])
    frames = np.frombuffer(buf,np.uint8).reshape(-1,HEIGHT,WIDTH,3)
    return earlier_by(frames,count-3)


def result_visible(frame):
    """Recognize the result panel at the top center of the normalized HUD.

    Check its four corner marks and the aligned headline. A buy-phase
    panel has different corners, even though its text is also large.
    """
    for x, bottom, top, base, width in ((192,165,52,124,114),
                                       (64,172,78,134,180),
                                       (64,172,72,142,180)):
        corners = [frame[y:y+5,u:u+15] for y in (27,bottom) for u in (x,640-x-15)]
        if any(np.count_nonzero(c>210)<28 for c in corners):
            continue
        mask = cv2.inRange(frame[top-6:base+6,158:482],205,255)
        stats = cv2.connectedComponentsWithStats(mask)[2][1:]
        letters = [(a,w) for a,b,w,h,area in stats if 1<=b<=10 and
                   base-top-7<=h<=base-top+4 and 9<w<88 and area>250]
        if len(letters)>=3 and max(a+w for a,w in letters)-min(a for a,w in letters)>=width:
            return True
    return False


def result_cut(frames, start, end, last_kill):
    """A scoreboard appearing late must not pull in the next buy phase."""
    visible = [result_visible(f) for f in frames]
    for i,shown in enumerate(visible):
        if shown and sum(visible[i:i+4])>=3:
            # Allow a readable result, even if the player quickly opens the shop.
            stop = min(end, start+i/4+3)
            return min(end, max(last_kill+1.5, stop))
    return end


def read_result(path, meta, end, last_kill):
    start = max(0,end-20,last_kill-1.5)
    lead = min(start,5 if "mpegts" in meta["container"] else 1)
    scale = "" if (meta["width"],meta["height"])==(1920,1080) else "scale=1920:1080,"
    graph = f"fps=4:start_time={lead:.6f},setpts=PTS-STARTPTS,{scale}crop=640:212:640:108"
    buf = run([FF,"-nostdin","-v","error","-ss",f"{start-lead:.6f}","-i",str(path),
               "-an","-vf",graph,"-frames:v",str(round((end-start)*4)),
               "-fps_mode","passthrough","-pix_fmt","gray","-f","rawvideo","pipe:1"],45)
    return result_cut(np.frombuffer(buf,np.uint8).reshape(-1,212,640),start,end,last_kill)


def refine(path, meta, doc, cache=None, progress=None, stop=None):
    """Preserve Aditor IDs and round membership. Leave ambiguous times unchanged."""
    if doc.get("game")!="valorant":
        return doc
    groups = round_groups(doc)
    scored = any(label for _,_,label,_ in groups)
    checks = [(lo,hi,label,items) for lo,hi,label,items in groups if label or not scored]
    total = sum(len(items) for _,_,_,items in checks)
    if not total:
        return doc
    changes = {}
    results = {}
    scored_ends = {r["end"]+3 for r in doc.get("rounds") or [] if r.get("winner")}
    memo = {}
    if cache:
        stat = Path(path).stat()
        key = [str(Path(path).resolve()),stat.st_size,stat.st_mtime_ns,"feed-onset-1"]
        dest = Path(cache)/(hashlib.sha256(json.dumps(key).encode()).hexdigest()+".json")
        if dest.is_file():
            try:
                saved = json.loads(dest.read_text(encoding="utf8"))
                if isinstance(saved,dict):
                    memo = saved
            except (ValueError,OSError):
                pass
    checked = 0
    dirty = False
    for lo,hi,label,items in checks:
        previous = None
        for e in items:
            if stop and stop.is_set():
                raise Cancelled()
            at = e["t"]
            checked += 1
            if progress:
                progress(checked,total)
            if e.get("source")=="auto" and at-lo>=.5:
                name = str(at)
                if name not in memo:
                    try:
                        memo[name] = read_feed(path,meta,at)
                        dirty = True
                    except (RuntimeError,OSError,ValueError,cv2.error,TimeoutExpired):
                        # The original marker is still usable if the HUD cannot be read.
                        pass
                shift = memo.get(name,0)
                if isinstance(shift,(float,int)) and .5<=shift<=3.75 and at-shift>=lo:
                    if previous is None or at-shift>previous+.35:
                        changes[e["id"]] = at-shift
            previous = at
        if label and hi in scored_ends and hi-previous>3:
            if stop and stop.is_set():
                raise Cancelled()
            name = f"result-1:{hi}:{previous}"
            if name not in memo:
                try:
                    memo[name] = read_result(path,meta,hi,previous)
                    dirty = True
                except (RuntimeError,OSError,ValueError,cv2.error,TimeoutExpired):
                    pass
            end = memo.get(name,hi)
            if isinstance(end,(int,float)) and previous<end<=hi-1:
                results[items[-1]["id"]] = end
    if cache and dirty:
        try:
            dest.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent,mode="w",delete=False,encoding="utf8") as fp:
                json.dump(memo,fp)
            Path(fp.name).replace(dest)
        except OSError:
            pass
    if not changes and not results:
        return doc
    return dict(doc, result_ends=results,events=[dict(e,t=changes[e["id"]],detected_t=e["t"])
                             if e.get("id") in changes else e for e in doc["events"]])
