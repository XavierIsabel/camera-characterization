"""Live alignment view: point the illumination at the sensor and see it land.

A raw live image is close to useless for this job. The eye is excellent at
spotting *edges* and hopeless at judging a smooth 3% gradient, which is exactly
the tolerance that matters -- a field that looks perfectly even by eye can be
40% down at the corners. So this view does not show the image as a photograph.
It shows:

* the illumination profile as contour bands at 99 / 97 / 95 / 90 / 75 / 50% of
  peak, so the flat region is *visible* as a shape rather than inferred;
* the analysis region (the central half, where photon-transfer statistics are
  computed) drawn as a box, so aiming becomes "get the flat band to cover the
  box";
* a crosshair on the frame centre and a marker on the brightness peak, so the
  aiming error has a direction;
* live numbers for the two thresholds that actually gate the measurement.

Exposure is adjusted automatically to keep the peak near 60% of full scale, so
the view stays usable while the rig is being moved.

Served over plain HTTP with a hand-rolled PNG encoder -- no image library, no
external assets, so it runs wherever the driver does and can be opened on a
phone next to the bench.
"""

from __future__ import annotations

import http.server
import json
import socketserver
import struct
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from camchar.metrics.common import field_uniformity
from camchar.metrics.gain import UNIFORMITY_LIMIT

#: Contour levels drawn on the profile, as fractions of the peak.
LEVELS = (0.99, 0.97, 0.95, 0.90, 0.75, 0.50)
#: Colour per band, dark (near peak) to light (far from it). A single-hue
#: sequential ramp: this is a magnitude, so a categorical palette would be wrong.
BAND_COLORS = (
    (13, 54, 107),
    (24, 79, 149),
    (37, 106, 191),
    (57, 135, 229),
    (109, 167, 236),
    (158, 197, 244),
    (205, 226, 251),
)
#: Aim to keep the brightest part here, so the view neither clips nor crawls.
TARGET_PEAK_FRACTION = 0.60
#: Rate the stream is armed at. Deliberately below the grab rate so the ring
#: buffer stays drained; the view's latency is then one frame, not a queue.
STREAM_FPS = 6.0
#: Seconds between grabs. This must be *shorter* than the stream's frame
#: interval, not longer. Consuming slower than the camera produces lets the
#: driver's ring buffer back up, and every frame read is then several frames
#: old -- which is exactly how a live view acquires seconds of lag while
#: appearing to run fine. Consuming faster keeps the buffer empty and the
#: newest frame is always the one returned.
GRAB_INTERVAL_S = 0.10
#: Minimum seconds between exposure writes. Every write calls the driver's
#: stop-if-acquiring path, so frequent writes fight the acquisition itself.
EXPOSURE_SETTLE_S = 1.5
#: Only correct exposure once the peak is outside this band around the target.
#: A tight band makes the loop chase noise and write constantly.
EXPOSURE_DEADBAND = (0.45, 1.8)
#: Clipped fraction above which exposure is cut regardless of the deadband.
#: Saturation is never "close enough": clipped pixels all read the same value,
#: so a clipped field reports flattering uniformity. Left to the deadband alone
#: a peak at 1.67x target counted as acceptable while 43% of the frame was
#: pinned at the ceiling.
CLIPPING_LIMIT = 0.001
#: Longest exposure the live view will ever request. Beyond a few hundred
#: milliseconds a frame can outlast the stream's own timeout, and the view then
#: reports an acquisition failure it created itself by chasing a dark field.
MAX_VIEW_EXPOSURE_US = 200_000
#: Minimum seconds between stream rebuilds after failures. Rebuilding re-reads
#: control registers, so frequent recovery attempts press harder on a struggling
#: control channel than the failures themselves do.
RECOVERY_INTERVAL_S = 30.0


@dataclass
class AimState:
    """Latest frame summary, shared between the grab thread and the server."""

    png: bytes = b""
    stats: dict[str, Any] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    running: bool = True


def analyze_frame(frame: np.ndarray, dn_max: int, black_level: float) -> dict[str, Any]:
    """Reduce a frame to the numbers that decide whether aiming is done."""
    image = frame.astype(np.float64) - black_level
    coarse = _blocks(image, 24)
    peak = float(np.max(coarse))

    # "Lit" has to mean clearly above the dark pedestal, not merely positive.
    # Block-averaging a dark frame still leaves a small positive maximum from
    # noise alone, so a bare `peak > 0` reports an unlit sensor as lit.
    block_pixels = max(image.size // coarse.size, 1)
    noise_floor = 10.0 * float(np.std(image)) / np.sqrt(block_pixels)
    if peak <= max(noise_floor, 2.0):
        return {"lit": False}

    rows, cols = coarse.shape
    py, px = np.unravel_index(int(np.argmax(coarse)), coarse.shape)

    # The same estimator the run gates on, deliberately. Aiming to a number
    # that the sweep then computes differently is how a field gets aimed to
    # "2.5%" and gated at something else: this view is only useful if its
    # target means what the measurement means.
    #
    # `image` already has the black level removed above, which is why no dark
    # is passed -- the pedestal, not a dark frame, is what has to come off.
    uniformity = field_uniformity(image[None, :, :], dark=None)
    saturated = float((frame >= 0.99 * dn_max).mean())

    # How much of the frame is within the tolerance band of the peak -- the
    # single number that says "is the flat part big enough yet".
    flat_area = float((coarse >= (1.0 - UNIFORMITY_LIMIT) * peak).mean())

    return {
        "lit": True,
        # Uniformity measured on a clipped field is wrong in a specific and
        # dangerous direction: it reads *better* than the truth, because every
        # clipped pixel reports the same value. Reporting the number anyway
        # would have the operator aiming at a target already met on paper.
        "uniformity_valid": bool(saturated <= CLIPPING_LIMIT),
        "peak_dn": peak,
        "peak_offset_x": (px - (cols - 1) / 2) / ((cols - 1) / 2),
        "peak_offset_y": (py - (rows - 1) / 2) / ((rows - 1) / 2),
        "uniformity_pct": 100.0 * uniformity,
        "flat_area_pct": 100.0 * flat_area,
        "saturated_pct": 100.0 * saturated,
        "mean_dn": float(np.mean(image)),
        "ready": uniformity <= UNIFORMITY_LIMIT and saturated < 0.001,
        "limit_pct": 100.0 * UNIFORMITY_LIMIT,
    }


def render(frame: np.ndarray, black_level: float, width: int = 480) -> bytes:
    """Draw the illumination profile as contour bands, with aiming guides."""
    image = frame.astype(np.float64) - black_level
    rows, cols = image.shape
    height = max(int(width * rows / cols), 1)
    small = _resize(image, height, width)
    smooth = _blur(small, 5)

    peak = float(np.max(smooth))
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    if peak <= 0:
        return _png(canvas)

    ratio = smooth / peak
    canvas[...] = BAND_COLORS[-1]
    # Paint from the lowest threshold upward. Each level's mask *contains* every
    # higher level's, so painting in descending order lets the widest band
    # overwrite all the narrow ones and the whole field collapses to a single
    # flat colour -- which is exactly what it did.
    for index, level in reversed(list(enumerate(LEVELS))):
        canvas[ratio >= level] = BAND_COLORS[index]

    white = (255, 255, 255)
    amber = (250, 178, 25)
    # The analysis region: aiming is "cover this box with the darkest band".
    _box(canvas, height // 4, width // 4, height - height // 4, width - width // 4, white)
    _cross(canvas, height // 2, width // 2, 9, white)

    py, px = np.unravel_index(int(np.argmax(smooth)), smooth.shape)
    _cross(canvas, int(py), int(px), 13, amber)
    return _png(canvas)


# ---------------------------------------------------------------------------
# Acquisition thread
# ---------------------------------------------------------------------------


class _Streamer:
    """Pull frames from a running stream rather than re-arming per frame.

    ``get_frame()`` on aravis starts an acquisition, waits for one buffer and
    stops again. That is correct for a measurement, where each frame is taken at
    a deliberate setting, and ruinous for a live view: three stream setups and
    teardowns per second saturated the acA1920's USB3Vision control channel
    until it answered ``read_memory timeout`` and stayed wedged.

    Streaming arms once and reads from the ring buffer, which is what the
    interface is for. Exposure writes have to bracket the stream because the
    driver stops acquisition before any setter -- so they are done explicitly
    here rather than left to happen underneath a running stream.
    """

    #: Longest exposure the view will start from. A previous session can leave
    #: the camera at seconds-long exposures, and since each frame then takes
    #: that long, the auto-exposure loop needs minutes to climb back down --
    #: the view appears frozen while it is in fact working correctly.
    MAX_STARTUP_EXPOSURE_US = MAX_VIEW_EXPOSURE_US

    def __init__(self, camera: Any) -> None:
        self.camera = camera
        self.streaming = False
        self._clamp_startup_exposure()
        self.start()

    def _clamp_startup_exposure(self) -> None:
        try:
            low, _ = self.camera.get_exposure_limits()
            if int(self.camera.get_exposure_us()) > self.MAX_STARTUP_EXPOSURE_US:
                self.camera.set_exposure_us(max(low, 10_000))
        except Exception:
            pass

    def start(self) -> None:
        if self.streaming:
            return
        starter = getattr(self.camera, "start_streaming", None)
        if starter is None:
            return
        # Pin the streaming format to the measurement format. Drivers default
        # streaming to Mono8 for preview throughput, and an 8-bit frame from a
        # 12-bit camera saturates at 255 while the saturation test compares
        # against 4095 -- so a completely clipped field reported 0.5%
        # uniformity and "ready". A false ready is the worst answer this view
        # can give, so the format is stated rather than inherited.
        try:
            wanted = self.camera.get_pixel_format()
        except Exception:
            wanted = None
        for attempt in ({"pixel_format": wanted} if wanted else {}, {}):
            try:
                starter(target_fps=STREAM_FPS, **attempt)
                self.streaming = True
                return
            except Exception:
                continue
        self.streaming = False

    def stop(self) -> None:
        if not self.streaming:
            return
        try:
            self.camera.stop_streaming()
        except Exception:
            pass
        self.streaming = False

    def frame(self) -> np.ndarray:
        if self.streaming:
            return np.asarray(self.camera.get_streaming_frame())
        return np.asarray(self.camera.get_frame())

    def set_exposure(self, value: int) -> None:
        """Stop, write, restart -- a setter under a live stream races the buffers."""
        was_streaming = self.streaming
        self.stop()
        self.camera.set_exposure_us(value)
        if was_streaming:
            self.start()

    def reset_exposure(self) -> None:
        """Return to a short exposure that a stream can certainly deliver."""
        try:
            low, _ = self.camera.get_exposure_limits()
            self.set_exposure(max(low, 5_000))
        except Exception:
            pass

    def recover(self) -> None:
        """Tear the stream down and rebuild it after repeated failures."""
        self.stop()
        time.sleep(1.0)
        self.start()


def frame_dn_max(frame: np.ndarray, declared: int) -> int:
    """Full scale implied by the frame itself, not by the camera's setting.

    A streamed frame can arrive in a different pixel format than the one
    configured, so trusting the declared bit depth makes a clipped 8-bit frame
    look like a comfortably unclipped 12-bit one.
    """
    if frame.dtype == np.uint8:
        return 255
    return declared


def _grab_loop(camera: Any, state: AimState, dn_max: int, black_level: float) -> None:
    """Grab, analyze and render at a deliberately modest rate.

    The pacing here is the whole difference between a working view and a camera
    that stops answering. Running get_frame() flat out drove the acA1920 into
    ``USB3Vision read_memory timeout`` within a minute, because each call starts
    and stops an acquisition and each exposure write goes through the driver's
    stop-if-acquiring path. Grabbing three times a second and writing exposure
    at most every second and a half is plenty for a view that refreshes at 0.7 s.
    """
    last_exposure_write = 0.0
    last_recovery = 0.0
    consecutive_failures = 0
    streamer = _Streamer(camera)

    while state.running:
        started = time.monotonic()
        try:
            frame = streamer.frame()
            actual_max = frame_dn_max(frame, dn_max)
            stats = analyze_frame(frame, actual_max, black_level)
            if actual_max != dn_max:
                stats["format_mismatch"] = (
                    f"the stream is delivering {actual_max + 1}-level data while "
                    f"the camera is set to {dn_max + 1} levels; the readings "
                    "below describe the streamed format"
                )
            stats["exposure_us"] = int(camera.get_exposure_us())
            stats["streaming"] = streamer.streaming
            stats["stale"] = False

            # Clipping is corrected promptly rather than waiting out the settle
            # timer, because until it clears every other number on the page is
            # optimistic.
            clipping = stats.get("saturated_pct", 0.0) / 100.0 > CLIPPING_LIMIT
            settled = started - last_exposure_write > (0.4 if clipping else EXPOSURE_SETTLE_S)
            if (
                stats.get("lit")
                and settled
                and _retarget_exposure(streamer, stats, dn_max, black_level)
            ):
                last_exposure_write = started

            png = render(frame, black_level)
            with state.lock:
                state.png, state.stats = png, stats
            consecutive_failures = 0
        except Exception as exc:
            consecutive_failures += 1
            # Mark the frame stale rather than leaving a good-looking image on
            # screen beside an error: a stale profile is worse than no profile,
            # because it is aimed at while it no longer describes the bench.
            with state.lock:
                state.stats = {
                    "lit": False,
                    "error": str(exc),
                    "stale": True,
                    "failures": consecutive_failures,
                }
            # Back off progressively; hammering a wedged link keeps it wedged.
            time.sleep(min(0.5 * consecutive_failures, 5.0))
            # A few failures in a row means the stream itself is gone, not that
            # one buffer was late. Rebuild it rather than retrying into a hole.
            # Rebuild rarely. Every rebuild re-reads control registers, so a
            # control channel that is already timing out gets hit harder by the
            # recovery than by the failure -- rebuilding every few failures kept
            # the link pinned down instead of letting it settle.
            if started - last_recovery > RECOVERY_INTERVAL_S:
                last_recovery = started
                try:
                    streamer.reset_exposure()
                    streamer.recover()
                except Exception:
                    pass
            continue

        elapsed = time.monotonic() - started
        if elapsed < GRAB_INTERVAL_S:
            time.sleep(GRAB_INTERVAL_S - elapsed)


def _retarget_exposure(
    streamer: Any, stats: dict[str, Any], dn_max: int, black_level: float
) -> bool:
    """Nudge exposure toward the target peak. Returns True if it wrote."""
    camera = streamer.camera if hasattr(streamer, "camera") else streamer
    peak = stats["peak_dn"] + black_level
    target = TARGET_PEAK_FRACTION * dn_max
    if peak <= 0:
        return False
    ratio = peak / target
    if stats.get("saturated_pct", 0.0) / 100.0 > CLIPPING_LIMIT:
        # The measured peak understates the true one once pixels clip -- they
        # cannot report higher than the ceiling -- so the ratio is a lower
        # bound. Force a decisive cut rather than trusting it.
        ratio = max(ratio, 1.0 / EXPOSURE_DEADBAND[0])
    elif EXPOSURE_DEADBAND[0] < ratio < EXPOSURE_DEADBAND[1]:
        return False

    low, high = camera.get_exposure_limits()
    # Cap well below the camera's maximum. A dim or covered field otherwise
    # drives exposure toward seconds, and a frame that takes longer than the
    # stream's own timeout simply never arrives -- the view then reports
    # "Frame acquisition timed out" forever, having caused it itself. If the
    # field cannot be seen inside this cap, the answer is "too dark", not a
    # longer exposure.
    high = min(high, MAX_VIEW_EXPOSURE_US)
    current = int(camera.get_exposure_us())
    scale = min(max(1.0 / ratio, 0.3), 3.0)
    wanted = int(min(max(current * scale, low), high))
    if wanted == current:
        return False
    if hasattr(streamer, "set_exposure"):
        streamer.set_exposure(wanted)
    else:
        camera.set_exposure_us(wanted)
    return True


def serve(camera: Any, port: int = 8008, black_level: float = 0.0) -> None:
    """Run the alignment view until interrupted."""
    dn_max = (1 << int(camera.get_bit_depth())) - 1
    state = AimState()
    worker = threading.Thread(
        target=_grab_loop, args=(camera, state, dn_max, black_level), daemon=True
    )
    worker.start()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep the console clean
            return

        def do_GET(self) -> None:
            if self.path.startswith("/frame.png"):
                with state.lock:
                    payload = state.png
                self._send(payload or b"", "image/png")
            elif self.path.startswith("/stats"):
                with state.lock:
                    payload = json.dumps(state.stats).encode()
                self._send(payload, "application/json")
            else:
                self._send(PAGE.encode(), "text/html; charset=utf-8")

        def _send(self, payload: bytes, content_type: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    with Server(("0.0.0.0", port), Handler) as httpd:
        try:
            httpd.serve_forever()
        finally:
            state.running = False
            worker.join(timeout=4.0)


# ---------------------------------------------------------------------------
# Drawing and PNG encoding, so the page needs no libraries at either end
# ---------------------------------------------------------------------------


def _blocks(image: np.ndarray, n: int) -> np.ndarray:
    rows, cols = image.shape
    r, c = max(rows // n, 1), max(cols // n, 1)
    trimmed = image[: r * n, : c * n]
    if trimmed.size == 0:
        return image
    return trimmed.reshape(n, r, n, c).mean(axis=(1, 3))


def _resize(image: np.ndarray, height: int, width: int) -> np.ndarray:
    rows, cols = image.shape
    ys = (np.arange(height) * rows // height).clip(0, rows - 1)
    xs = (np.arange(width) * cols // width).clip(0, cols - 1)
    return image[np.ix_(ys, xs)]


def _blur(image: np.ndarray, size: int) -> np.ndarray:
    """Small box blur, so pixel noise does not break the contour bands up."""
    size = max(int(size) | 1, 3)
    padded = np.pad(image, size // 2, mode="edge")
    kernel = np.ones(size) / size
    rows = np.apply_along_axis(lambda r: np.convolve(r, kernel, "valid"), 1, padded)
    return np.apply_along_axis(lambda c: np.convolve(c, kernel, "valid"), 0, rows)


def _box(canvas: np.ndarray, y0: int, x0: int, y1: int, x1: int, color: tuple) -> None:
    for y in (y0, y1 - 1):
        canvas[y, x0:x1] = color
    for x in (x0, x1 - 1):
        canvas[y0:y1, x] = color


def _cross(canvas: np.ndarray, y: int, x: int, size: int, color: tuple) -> None:
    rows, cols = canvas.shape[:2]
    canvas[y, max(x - size, 0) : min(x + size, cols)] = color
    canvas[max(y - size, 0) : min(y + size, rows), x] = color


def _png(rgb: np.ndarray) -> bytes:
    """Minimal RGB PNG encoder, so no image library is needed."""
    height, width = rgb.shape[:2]
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


PAGE = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>camchar - aim the illumination</title><style>
:root{color-scheme:light dark}
body{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
 background:#f9f9f7;color:#0b0b0b}
@media(prefers-color-scheme:dark){body{background:#0d0d0d;color:#fff}
 .card{background:#1a1a19!important;border-color:rgba(255,255,255,.1)!important}
 .muted{color:#898781}}
.wrap{max-width:940px;margin:0 auto;padding:20px}
h1{font-size:19px;margin:0 0 2px}
.muted{color:#52514e;font-size:13px;margin:0 0 16px}
.card{background:#fcfcfb;border:1px solid rgba(11,11,11,.1);border-radius:10px;
 padding:16px;margin-bottom:14px}
img{width:100%;height:auto;border-radius:6px;display:block;image-rendering:pixelated}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}
.stat{border-top:1px solid rgba(11,11,11,.1);padding-top:7px}
.v{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums}
.l{font-size:11px;text-transform:uppercase;letter-spacing:.05em;opacity:.65}
.verdict{font-size:16px;font-weight:600;padding:12px 14px;border-radius:8px;
 margin-bottom:14px}
.ok{background:rgba(12,163,12,.15);color:#0ca30c}
.no{background:rgba(250,178,25,.18)}
.key{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:12px;margin-top:10px;opacity:.8}
.key span{display:flex;align-items:center;gap:6px}
.sw{width:13px;height:13px;border-radius:3px;display:inline-block}
ol{font-size:13.5px;padding-left:20px}li{margin-bottom:5px}
.stalemsg{font-size:12.5px;color:#d03b3b;margin-top:8px;font-weight:600}
img.stale{filter:grayscale(1) opacity(.35)}
</style></head><body><div class=wrap>
<h1>Aim the illumination</h1>
<p class=muted>Contour bands show the illumination profile, darkest nearest the
peak. The white box is the region the measurement uses. Aim until the darkest
band covers the box.</p>
<div id=verdict class="verdict no">waiting for frames...</div>
<div class=card><img id=view src="/frame.png" alt="illumination profile">
<div id=stale class=stalemsg hidden>frame is stale &mdash; the profile below no
longer describes the bench</div>
<div class=key>
 <span><i class=sw style="background:#0d366b"></i>within 1% of peak</span>
 <span><i class=sw style="background:#256abf"></i>3%</span>
 <span><i class=sw style="background:#6da7ec"></i>10%</span>
 <span><i class=sw style="background:#cde2fb"></i>below half peak</span>
 <span><i class=sw style="background:#fab219"></i>brightest point</span>
</div></div>
<div class="card stats" id=stats></div>
<div class=card><strong style="font-size:14px">If the box is not covered</strong>
<ol>
<li>Centre first: move the camera or the source until the amber marker sits on
    the white crosshair.</li>
<li>Then widen: back the camera away from the diffuser until the darkest band
    spreads past the box. The lit patch wants to be well over 25 mm across.</li>
<li>Remove focusing optics from the path. Flood illumination beats an imaged
    field stop here &mdash; you want a large diffuse surface overfilling a bare
    sensor.</li>
</ol></div></div>
<script>
async function tick(){
 try{
  const s=await (await fetch('/stats?'+Date.now())).json();
  if(!s.stale) document.getElementById('view').src='/frame.png?'+Date.now();
  const v=document.getElementById('verdict');
  const img=document.getElementById('view'), st=document.getElementById('stale');
  img.classList.toggle('stale', !!s.stale); st.hidden=!s.stale;
  if(!s.lit){v.className='verdict no';v.textContent=s.error?('camera error: '+s.error)
    :'no light reaching the sensor';document.getElementById('stats').innerHTML='';}
  else{
   v.className='verdict '+(s.ready?'ok':'no');
   if(s.uniformity_valid===false){
    v.textContent='Clipping \\u2014 '+s.saturated_pct.toFixed(0)+'% of pixels are at the '
     +'ceiling, so uniformity cannot be judged yet (a clipped field always looks '
     +'flat). Exposure is being cut automatically; wait a few seconds.';
   } else
   v.textContent=s.ready?('Ready \\u2014 uniformity '+s.uniformity_pct.toFixed(1)
     +'% across the measured region, inside the '+s.limit_pct.toFixed(0)+'% limit')
    :('Not yet \\u2014 uniformity '+s.uniformity_pct.toFixed(1)+'% across the measured '
     +'region, needs '+s.limit_pct.toFixed(0)+'% or better');
   const f=(n,d=1)=>n.toFixed(d);
   document.getElementById('stats').innerHTML=[
    ['uniformity',(s.uniformity_valid===false?'\\u2014':f(s.uniformity_pct)+'%'),
      s.uniformity_valid===false?'unmeasurable while clipping':'in the measured region'],
    ['flat area',f(s.flat_area_pct,0)+'%','of frame within tolerance'],
    ['aim error',f(Math.hypot(s.peak_offset_x,s.peak_offset_y)*100,0)+'%','peak off centre'],
    ['saturated',f(s.saturated_pct,2)+'%','pixels at the ceiling'],
    ['exposure',s.exposure_us?(s.exposure_us/1000).toFixed(2)+' ms':'-','auto-adjusted'],
   ].map(([l,val,sub])=>'<div class=stat><span class=v>'+val+'</span>'
     +'<span class=l>'+l+'</span><div class=l style="text-transform:none;'
     +'letter-spacing:0">'+sub+'</div></div>').join('');
  }
 }catch(e){}
 setTimeout(tick,350);
}
tick();
</script></body></html>"""
