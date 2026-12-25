"""Find an embedded camera panel by repeated face positions and stable edges."""
import cv2
import numpy as np

from studio_media import ROOT, clamp, snapshot


def _panel(images, cx, cy, size):
    height, width = images[0].shape[:2]
    gray = [cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) for im in images]
    # Static webcam borders survive changes in the game behind the overlay.
    edge = np.median([cv2.Canny(im, 48, 116).astype(float)/255 for im in gray], axis=0)
    def boundaries(arr, u, v, inner, outer):
        strip = arr[max(0, int(v-size*.5)):int(v+size*.5)].mean(axis=0)
        answers = []
        for direction in (-1, 1):
            a, b = sorted((int(u+direction*size*inner), int(u+direction*size*outer)))
            lo, hi = max(a, 0), min(len(strip), b)
            if hi <= lo or strip[lo:hi].max() < .46:
                return None
            answers.append(lo+int(strip[lo:hi].argmax()))
        return answers

    xs = boundaries(edge, cx, cy, .58, 2.7)
    ys = boundaries(edge.T, cy, cx, .52, 1.95)
    if xs and ys:
        x, right = xs
        y, bottom = ys
        w, h = right-x, bottom-y
        if 0.85 < w/h < 2.4 and w < width*.43 and h < height*.56:
            return ((x+2)/width, (y+2)/height, (w-4)/width, (h-4)/height)
    # No reliable frame detected. Suggest a conservative crop around the face.
    h = min(height*.4, size*1.64)
    w = min(width*.32, h*1.38)
    return (clamp(cx-w*.5, 0, width-w)/width, clamp(cy-h*.54, 0, height-h)/height,
            w/width, h/height)


def locate(frames):
    images = [cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR)
              for frame in frames if frame]
    images = [im for im in images if im is not None]
    if not images:
        return None
    h, w = images[0].shape[:2]
    import acceleration
    def make(gpu):
        if gpu:return cv2.FaceDetectorYN.create(str(ROOT/"models/yunet.onnx"), "", (w,h),.62,.3,5000,cv2.dnn.DNN_BACKEND_OPENCV,cv2.dnn.DNN_TARGET_OPENCL)
        return cv2.FaceDetectorYN.create(str(ROOT/"models/yunet.onnx"), "", (w,h),.62)
    try:detector=make(getattr(acceleration,"opencl",False) and cv2.ocl.haveOpenCL() and cv2.ocl.useOpenCL())
    except cv2.error:detector=make(False)
    candidates = []
    for idx, im in enumerate(images):
        try:rows=detector.detect(im)[1]
        except cv2.error:
            detector=make(False)
            rows=detector.detect(im)[1]
        if rows is None:
            continue
        for row in rows:
            x, y, fw, fh = map(float, row[:4])
            cx, cy = x+fw/2, y+fh/2
            if (.32 < cx/w < .68 or fh < .066*h or fh > .38*h or cy/h < .08):
                continue
            candidates.append((cx, cy, fh, idx, float(row[-1])))
    if not candidates:
        return None
    groups = [[b for b in candidates if np.hypot(a[0]-b[0], a[1]-b[1]) < .10*w]
              for a in candidates]
    group = max(groups, key=lambda g: (len({r[3] for r in g}), sum(r[4]*r[2] for r in g)))
    if len(images) >= 3 and len({r[3] for r in group}) < 2:
        return None
    center = np.median([row[:3] for row in group], axis=0)
    return tuple(map(float, _panel(images, *center)))


def find(path, duration, at=None, stop=None):
    times = ([at, at-1.5, at+1.5] if at is not None
             else [duration*f for f in (.18, .41, .69, .85)])
    frames = []
    for t in times:
        if stop and stop.is_set():
            return None
        frames.append(snapshot(path, min(max(t, 0), max(0, duration-.15))))
    return locate(frames)
