#!/usr/bin/env python3
"""Fireplace player: hardware zero-copy 1080p looping fireplace for Raspberry Pi 4
with a friendly web control UI.

Plays via GStreamer V4L2 hardware H.264 decode (bcm2835-codec) directly to VC4 KMS
overlay planes over DMA-BUF (zero GPU shader overhead, ~3.5% total CPU, 0 dropped
frames, seamless continuous-PTS looping from RAM).

    fireplace.py serve                 # what the systemd service runs
    fireplace.py add <url|file> <name> # add a video from the command line
"""
import collections
import datetime as dt
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)
    HAS_GST = True
except Exception:
    Gst = None
    HAS_GST = False

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("FIREPLACE_DATA", "/var/lib/fireplace")
VIDEOS = os.path.join(DATA, "videos")
STATE_FILE = os.path.join(DATA, "state.json")
BIND = os.environ.get("FIREPLACE_BIND", "0.0.0.0")
PORT = int(os.environ.get("FIREPLACE_PORT", "80"))
CRACKLE = os.path.join(VIDEOS, "crackle.m4a")
MAX_SOURCE_S = 120

BUILTIN_IDS = {
    # Classic & cozy hearths
    "realistic", "iron-screen", "miso-salem", "classic", "embers",
    # Water, nature & aquariums
    "fire-waterfall", "stone-waterfall", "bamboo-fountain", "aquarium", "coral-tank",
    # Holiday & seasonal
    "holiday-candles", "gingerbread-village", "santa-boots",
    # Whimsical, retro & sci-fi
    "hearth-sprite", "arcade", "rpg", "pixel", "cartoon",
    "vaporwave-hearth", "vaporwave", "cyberpunk-hearth", "cyberpunk",
    "armageddon-cavern", "armageddon", "bad-ai",
}
STYLE_ORDER = [
    # Classic & cozy hearths (Realistic first & default)
    "realistic", "iron-screen", "miso-salem", "classic", "embers",
    # Water, nature & aquariums
    "fire-waterfall", "stone-waterfall", "bamboo-fountain", "aquarium", "coral-tank",
    # Holiday & seasonal
    "holiday-candles", "gingerbread-village", "santa-boots",
    # Whimsical, retro & sci-fi
    "hearth-sprite", "arcade", "rpg", "pixel", "cartoon",
    "vaporwave-hearth", "vaporwave", "cyberpunk-hearth", "cyberpunk",
    "armageddon-cavern", "armageddon", "bad-ai",
]
AUDIO_ALIASES = {
    "armageddon-cavern": "armageddon.m4a",
    "vaporwave-hearth": "vaporwave.m4a",
    "cyberpunk-hearth": "cyberpunk.m4a",
    "coral-tank": "aquarium.m4a",
}

DEFAULT_STATE = {
    "style": "realistic",
    "power": True,
    "sound": True,
    "volume": 45,
    "schedule": {"enabled": False, "on": "17:00", "off": "23:30"},
    "cec": False,
}

lock = threading.RLock()
jobs = {}  # id -> {"name", "status", "error", "updated"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ state
def load_state():
    st = json.loads(json.dumps(DEFAULT_STATE))
    try:
        with open(STATE_FILE) as fh:
            saved = json.load(fh)
        st.update({k: v for k, v in saved.items() if k in st})
        st["schedule"] = {**DEFAULT_STATE["schedule"], **saved.get("schedule", {})}
    except (OSError, ValueError):
        pass
    return st


def save_state(st):
    os.makedirs(DATA, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(st, fh, indent=2)
    os.replace(tmp, STATE_FILE)


def list_videos():
    out = []
    if not os.path.isdir(VIDEOS):
        return out
    for fn in sorted(os.listdir(VIDEOS)):
        if fn.startswith(".") or not fn.endswith(".mp4"):
            continue
        vid = fn[:-4]
        name = vid.replace("-", " ").title()
        try:
            with open(os.path.join(VIDEOS, vid + ".txt")) as fh:
                name = fh.readline().strip() or name
        except OSError:
            pass
        thumb_path = os.path.join(VIDEOS, vid + ".jpg")
        out.append({
            "id": vid,
            "name": name,
            "thumb": os.path.exists(thumb_path),
            "thumb_v": int(os.path.getmtime(thumb_path)) if os.path.exists(thumb_path) else 0,
            "builtin": vid in BUILTIN_IDS,
        })
    out.sort(key=lambda v: (STYLE_ORDER.index(v["id"]) if v["id"] in STYLE_ORDER else 99, v["name"].lower()))
    return out


# ------------------------------------------------------------------ hardware discovery
def find_drm_output():
    """Return (card_name, connector_name, connector_id) for the connected HDMI port."""
    for status_path in sorted(glob.glob("/sys/class/drm/card*-HDMI-A-*/status")):
        try:
            status = Path(status_path)
            if status.read_text().strip() == "connected":
                card, conn = status.parent.name.split("-", 1)  # e.g. card1-HDMI-A-2
                cid_path = status.with_name("connector_id")
                cid = int(cid_path.read_text()) if cid_path.exists() else None
                return card, conn, cid
        except (OSError, ValueError):
            pass
    return None, None, None


def find_audio_devices(conn_name=None):
    """Return ALSA playback devices: active HDMI port plus the Pi 3.5mm headphone jack."""
    if os.environ.get("FIREPLACE_AUDIO_DEVICE"):
        return [os.environ["FIREPLACE_AUDIO_DEVICE"]]
    try:
        out = subprocess.run(["aplay", "-L"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    devices = []
    cards = ["vc4hdmi0", "vc4hdmi1", "vc4hdmi"]
    if conn_name and conn_name.endswith("-2"):
        cards = ["vc4hdmi1", "vc4hdmi0", "vc4hdmi"]
    for card in cards:
        if f"hdmi:CARD={card}" in out:
            devices.append(f"hdmi:CARD={card},DEV=0")
            break
    if "CARD=Headphones" in out:
        devices.append("plughw:CARD=Headphones,DEV=0")
    return devices


def read_pi_temp():
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as fh:
            return round(int(fh.read().strip()) / 1000.0, 1)
    except (OSError, ValueError):
        return None


def _proc_cpu_seconds():
    try:
        with open(f"/proc/{os.getpid()}/stat") as fh:
            parts = fh.read().split()
        return (int(parts[13]) + int(parts[14])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return 0.0


def clear_fb_black():
    """Ensure framebuffer console stays clean black when video plane is released."""
    try:
        info = Path("/sys/class/graphics/fb0")
        device = Path("/dev/fb0")
        if device.exists() and (info / "virtual_size").exists():
            w, h = [int(x) for x in (info / "virtual_size").read_text().split(",")]
            bpp = int((info / "bits_per_pixel").read_text())
            nbytes = w * h * (bpp // 8)
            if 0 < nbytes <= 64 * 1024 * 1024:
                with device.open("wb") as fb:
                    zero = b"\x00" * (1024 * 1024)
                    left = nbytes
                    while left > 0:
                        chunk = min(left, len(zero))
                        fb.write(zero[:chunk])
                        left -= chunk
    except OSError:
        pass


# ------------------------------------------------------------------ packet demux
def _demux_audio_file(path):
    """Demux an AAC/M4A file into [(bytes, duration_ns), ...] + caps string."""
    pkts = []
    caps_str = [None]
    if not os.path.exists(path):
        return pkts, None
    p = Gst.parse_launch(
        f'filesrc location="{path}" ! qtdemux ! queue ! aacparse ! appsink name=as sync=false'
    )
    asink = p.get_by_name("as")
    p.set_state(Gst.State.PLAYING)
    try:
        while True:
            sample = asink.emit("pull-sample")
            if sample is None:
                break
            if caps_str[0] is None:
                caps_str[0] = sample.get_caps().to_string()
            buf = sample.get_buffer()
            ok, info = buf.map(Gst.MapFlags.READ)
            if ok:
                dur = buf.duration if buf.duration != Gst.CLOCK_TIME_NONE else int(1024 * Gst.SECOND / 44100)
                pkts.append((bytes(info.data), dur))
                buf.unmap(info)
    finally:
        p.set_state(Gst.State.NULL)
    return pkts, caps_str[0]


def demux_mp4_to_ram(path):
    """Demux an H.264 MP4 into RAM packet rings for zero-seam infinite looping.

    Returns dict with v_pkts, v_fps_num, v_fps_den, has_b_frames, v_loop_dur,
    a_pkts, a_caps, width, height.
    """
    # Quick probe for fps and B-frames so we choose the cleanest timestamping mode
    fps_num, fps_den, has_b, width, height, has_audio = 30, 1, False, 1920, 1080, False
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,width,height,r_frame_rate,has_b_frames",
             "-of", "json", path],
            capture_output=True, text=True, timeout=15,
        ).stdout
        info = json.loads(out)
        for s in info.get("streams", []):
            if s.get("codec_type") == "video":
                width = int(s.get("width") or 1920)
                height = int(s.get("height") or 1080)
                has_b = int(s.get("has_b_frames") or 0) > 0
                fr = s.get("r_frame_rate", "30/1")
                if "/" in fr:
                    n, d = fr.split("/", 1)
                    if int(n) > 0 and int(d) > 0:
                        fps_num, fps_den = int(n), int(d)
            elif s.get("codec_type") == "audio":
                has_audio = True
    except (OSError, ValueError, subprocess.SubprocessError):
        pass

    # Built-in styles always prefer their companion <id>.m4a (or the shared crackle.m4a
    # hearth bed) over any older audio track baked into the MP4 container.
    # Custom user videos keep their own embedded audio when present.
    stem = os.path.splitext(os.path.basename(path))[0]
    style_audio = os.path.splitext(path)[0] + ".m4a"
    alias_audio = os.path.join(os.path.dirname(path), AUDIO_ALIASES[stem]) if stem in AUDIO_ALIASES else ""
    ext_audio = None
    if os.path.exists(style_audio):
        ext_audio = style_audio
    elif alias_audio and os.path.exists(alias_audio):
        ext_audio = alias_audio
    elif stem in BUILTIN_IDS and os.path.exists(CRACKLE):
        ext_audio = CRACKLE
    elif not has_audio and os.path.exists(CRACKLE):
        ext_audio = CRACKLE

    use_embedded_audio = bool(has_audio and ext_audio is None)

    v_pkts = []
    a_pkts = []
    a_caps = [None]

    pipe_desc = (
        f'filesrc location="{path}" ! qtdemux name=d '
        'd.video_0 ! queue ! h264parse config-interval=-1 ! '
        'video/x-h264,stream-format=byte-stream,alignment=au ! appsink name=vs sync=false'
    )
    if use_embedded_audio:
        pipe_desc += ' d.audio_0 ! queue ! aacparse ! appsink name=as sync=false'

    p = Gst.parse_launch(pipe_desc)
    vs = p.get_by_name("vs")
    as_ = p.get_by_name("as") if use_embedded_audio else None
    p.set_state(Gst.State.PLAYING)

    def pull_v():
        while True:
            sample = vs.emit("pull-sample")
            if sample is None:
                break
            buf = sample.get_buffer()
            ok, info = buf.map(Gst.MapFlags.READ)
            if ok:
                v_pkts.append((bytes(info.data), buf.duration, buf.pts, buf.dts))
                buf.unmap(info)

    def pull_a():
        if as_ is None:
            return
        while True:
            sample = as_.emit("pull-sample")
            if sample is None:
                break
            if a_caps[0] is None:
                a_caps[0] = sample.get_caps().to_string()
            buf = sample.get_buffer()
            ok, info = buf.map(Gst.MapFlags.READ)
            if ok:
                dur = buf.duration if buf.duration != Gst.CLOCK_TIME_NONE else int(1024 * Gst.SECOND / 44100)
                a_pkts.append((bytes(info.data), dur))
                buf.unmap(info)

    try:
        t1 = threading.Thread(target=pull_v, daemon=True)
        t2 = threading.Thread(target=pull_a, daemon=True)
        t1.start()
        t2.start()
        t1.join(timeout=30)
        t2.join(timeout=30)
    finally:
        p.set_state(Gst.State.NULL)

    if not v_pkts:
        raise RuntimeError(f"No H.264 video packets decoded from {path}")

    a_source = "embedded" if a_pkts else "none"
    if ext_audio is not None:
        a_pkts, a_caps[0] = _demux_audio_file(ext_audio)
        a_source = os.path.basename(ext_audio)
    elif not a_pkts and os.path.exists(CRACKLE):
        a_pkts, a_caps[0] = _demux_audio_file(CRACKLE)
        a_source = os.path.basename(CRACKLE)

    frame_dur = int(round(Gst.SECOND * fps_den / fps_num))
    v_loop_dur = frame_dur * len(v_pkts)
    return {
        "path": path,
        "v_pkts": v_pkts,
        "v_fps_num": fps_num,
        "v_fps_den": fps_den,
        "frame_dur": frame_dur,
        "v_loop_dur": v_loop_dur,
        "has_b_frames": has_b,
        "a_pkts": a_pkts,
        "a_caps": a_caps[0],
        "a_source": a_source,
        "width": width,
        "height": height,
    }


# ------------------------------------------------------------------ GStreamer zero-copy player
class GstPlayer:
    """Zero-copy hardware H.264 -> VC4 KMS player with continuous-PTS RAM looping."""

    def __init__(self):
        self._lock = threading.RLock()
        self.pipe = None
        self.vol_el = None
        self.current_path = None
        self.current_style = None
        self.status = "off"
        self.last_error = ""
        self.hw_caps = ""
        self.connector_info = ""
        self.audio_dev = ""
        self.width = 1920
        self.height = 1080
        self.started_at = 0.0

        # Rolling frame telemetry
        self._ftimes = collections.deque(maxlen=150)
        self._qos_dropped = 0
        self._loops = 0
        self._last_cpu_t = time.monotonic()
        self._last_cpu_s = _proc_cpu_seconds()
        self._cpu_pct = 0.0

        # Active feeder state
        self._stop_evt = threading.Event()
        self._bus_thread = None

    def _volume_curve(self, pct):
        """Perceptual volume curve matched to -20 dB RMS mastered soundscapes (zero clipping)."""
        x = max(0.0, min(1.0, float(pct) / 100.0))
        return round(1.15 * (x ** 1.7), 4)

    def _stop_pipeline_locked(self):
        self._stop_evt.set()
        pipe = self.pipe
        self.pipe = None
        self.vol_el = None
        if pipe is not None:
            try:
                pipe.set_state(Gst.State.NULL)
                pipe.get_state(2 * Gst.SECOND)
            except Exception as e:
                log("gst stop error:", e)
        # The bus watcher also stops the pipeline when GStreamer reports an error.
        watcher = self._bus_thread
        if watcher is not None and watcher is not threading.current_thread() and watcher.is_alive():
            watcher.join(timeout=1.5)
        self._bus_thread = None
        self._ftimes.clear()
        clear_fb_black()

    def stop(self):
        with self._lock:
            self._stop_pipeline_locked()
            self.current_path = None
            self.current_style = None
            self.status = "off"
            self.last_error = ""

    def _build_and_start_locked(self, media, style, sound, volume, with_audio=True):
        card, conn, cid = find_drm_output()
        if cid is None:
            self.status = "no_display"
            self.last_error = "No HDMI display detected"
            log("No connected HDMI display found")
            return False

        audio_devs = find_audio_devices(conn) if with_audio else []
        use_audio = bool(with_audio and audio_devs and media["a_pkts"] and media["a_caps"])

        # Hardware zero-copy pipeline: V4L2 M2M (bcm2835-codec) -> DMA-BUF -> VC4 KMS plane
        pipe_str = (
            "appsrc name=vsrc format=time is-live=false max-bytes=8388608 ! "
            "h264parse config-interval=-1 ! "
            "capssetter join=true replace=false caps=video/x-h264,colorimetry=bt709 ! "
            "queue max-size-buffers=24 max-size-bytes=0 max-size-time=0 ! "
            "v4l2h264dec capture-io-mode=4 ! "
            f"kmssink name=vsink driver-name=vc4 connector-id={cid} sync=true"
        )
        if use_audio:
            pipe_str += (
                " appsrc name=asrc format=time is-live=false max-bytes=524288 ! "
                "aacparse ! faad ! audioconvert ! audioresample ! "
                "volume name=vol ! tee name=atee"
            )
            for idx_d, dev in enumerate(audio_devs):
                if idx_d == 0:
                    pipe_str += (
                        f" atee. ! queue ! audioconvert ! audioresample ! "
                        f"alsasink name=asink0 device={dev} sync=true"
                    )
                else:
                    # Secondary output (e.g. 3.5mm jack alongside HDMI): non-clock-master
                    # so dual crystal oscillators never cause clock drift or video drops.
                    pipe_str += (
                        f" atee. ! queue leaky=downstream max-size-buffers=12 ! "
                        f"audioconvert ! audioresample ! "
                        f"alsasink name=asink{idx_d} device={dev} sync=false async=false provide-clock=false"
                    )

        audio_desc = f"{media.get('a_source', 'audio')} -> {' + '.join(audio_devs)}" if use_audio else "none"
        log(f"starting gst ({style}) on {card}/{conn} (cid={cid}) audio={audio_desc}")
        pipe = Gst.parse_launch(pipe_str)
        vsrc = pipe.get_by_name("vsrc")
        vsink = pipe.get_by_name("vsink")
        vol_el = pipe.get_by_name("vol") if use_audio else None

        v_caps_str = (
            f"video/x-h264,stream-format=byte-stream,alignment=au,"
            f"framerate={media['v_fps_num']}/{media['v_fps_den']}"
        )
        vsrc.set_property("caps", Gst.Caps.from_string(v_caps_str))

        v_pkts = media["v_pkts"]
        n_v = len(v_pkts)
        frame_dur = media["frame_dur"]
        has_b = media["has_b_frames"]
        v_loop_dur = media["v_loop_dur"]
        v_pts0 = v_pkts[0][2] if v_pkts[0][2] != Gst.CLOCK_TIME_NONE else 0
        v_dts0 = v_pkts[0][3] if v_pkts[0][3] != Gst.CLOCK_TIME_NONE else 0

        stop_evt = threading.Event()
        self._stop_evt = stop_evt
        v_state = {"idx": 0}

        def on_need_video(src, _length):
            if stop_evt.is_set():
                src.emit("end-of-stream")
                return
            idx = v_state["idx"]
            i = idx % n_v
            loops_done = idx // n_v
            if i == 0 and loops_done > 0:
                self._loops = loops_done
            data, _dur, pts, dts = v_pkts[i]
            buf = Gst.Buffer.new_wrapped(data)
            if not has_b:
                t_ns = idx * frame_dur
                buf.pts = t_ns
                buf.dts = t_ns
            else:
                buf.pts = loops_done * v_loop_dur + max(0, (pts - v_pts0))
                buf.dts = loops_done * v_loop_dur + max(0, (dts - v_dts0)) if dts != Gst.CLOCK_TIME_NONE else Gst.CLOCK_TIME_NONE
            buf.duration = frame_dur
            v_state["idx"] = idx + 1
            src.emit("push-buffer", buf)

        vsrc.connect("need-data", on_need_video)

        if use_audio:
            asrc = pipe.get_by_name("asrc")
            asrc.set_property("caps", Gst.Caps.from_string(media["a_caps"]))
            vol_el.set_property("mute", not bool(sound))
            vol_el.set_property("volume", self._volume_curve(volume))
            a_pkts = media["a_pkts"]
            n_a = len(a_pkts)
            a_state = {"idx": 0, "pts": 0}

            def on_need_audio(src, _length):
                if stop_evt.is_set():
                    src.emit("end-of-stream")
                    return
                data, dur = a_pkts[a_state["idx"] % n_a]
                buf = Gst.Buffer.new_wrapped(data)
                buf.pts = a_state["pts"]
                buf.duration = dur
                a_state["pts"] += dur
                a_state["idx"] += 1
                src.emit("push-buffer", buf)

            asrc.connect("need-data", on_need_audio)

        self._ftimes.clear()
        self._qos_dropped = 0
        self._loops = 0

        sink_pad = vsink.get_static_pad("sink")
        def on_frame(_pad, _info):
            self._ftimes.append(time.monotonic())
            return Gst.PadProbeReturn.OK
        sink_pad.add_probe(Gst.PadProbeType.BUFFER, on_frame)

        ret = pipe.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            pipe.set_state(Gst.State.NULL)
            if use_audio:
                log("gst failed with audio, retrying video-only")
                return self._build_and_start_locked(media, style, sound, volume, with_audio=False)
            self.status = "error"
            self.last_error = "GStreamer pipeline failed to start"
            return False

        # Wait briefly for preroll/playing so we know caps & audio succeeded
        chg, state, _pend = pipe.get_state(5 * Gst.SECOND)
        if chg == Gst.StateChangeReturn.FAILURE:
            bus = pipe.get_bus()
            err_msg = "pipeline preroll failure"
            while True:
                m = bus.pop()
                if not m:
                    break
                if m.type == Gst.MessageType.ERROR:
                    err, dbg = m.parse_error()
                    err_msg = f"{err.message}"
                    log("gst preroll error:", err_msg, dbg)
            pipe.set_state(Gst.State.NULL)
            if use_audio:
                log("retrying video-only after preroll error:", err_msg)
                return self._build_and_start_locked(media, style, sound, volume, with_audio=False)
            self.status = "error"
            self.last_error = err_msg
            return False

        caps = sink_pad.get_current_caps()
        self.hw_caps = caps.to_string() if caps else ""
        self.pipe = pipe
        self.vol_el = vol_el
        self.current_path = media["path"]
        self.current_style = style
        self.connector_info = f"{conn} (id {cid})"
        self.audio_dev = audio_desc
        self.width = media["width"]
        self.height = media["height"]
        self.started_at = time.monotonic()
        self.status = "playing"
        self.last_error = ""
        log(f"playing {style} ({self.width}x{self.height}) caps: {self.hw_caps}")

        # Background bus watcher for QoS stats and error recovery
        def watch_bus():
            bus = pipe.get_bus()
            while not stop_evt.is_set():
                msg = bus.timed_pop(250 * Gst.MSECOND)
                if not msg:
                    continue
                if msg.type == Gst.MessageType.QOS:
                    try:
                        _, _, drop = msg.parse_qos_stats()
                        self._qos_dropped = int(drop)
                    except Exception:
                        pass
                elif msg.type == Gst.MessageType.ERROR:
                    err, dbg = msg.parse_error()
                    log("gst runtime error:", err.message, dbg)
                    with self._lock:
                        if self.pipe is pipe:
                            self.status = "error"
                            self.last_error = str(err.message)
                            self._stop_pipeline_locked()
                    break

        self._bus_thread = threading.Thread(target=watch_bus, daemon=True)
        self._bus_thread.start()
        return True

    def alive(self):
        with self._lock:
            return self.pipe is not None and self.status == "playing"

    def apply(self, st, force_reload=False):
        """Make the hardware player match desired state (idempotent)."""
        if not HAS_GST:
            self.status = "error"
            self.last_error = "python3-gst-1.0 not installed"
            return

        if not st["power"]:
            self.stop()
            return

        # Resolve target video path
        style = st["style"]
        path = os.path.join(VIDEOS, style + ".mp4")
        if not os.path.exists(path):
            vids = list_videos()
            if not vids:
                self.stop()
                self.status = "error"
                self.last_error = "No videos available"
                return
            style = vids[0]["id"]
            path = os.path.join(VIDEOS, style + ".mp4")

        # Fast path: same video already playing -> live volume/mute only!
        with self._lock:
            if not force_reload and self.pipe is not None and self.status == "playing" and self.current_path == path:
                if self.vol_el is not None:
                    self.vol_el.set_property("mute", not bool(st["sound"]))
                    self.vol_el.set_property("volume", self._volume_curve(st["volume"]))
                return

        # Pre-demux into RAM *before* stopping the currently playing fire (seamless ~0.2s switch!)
        try:
            t0 = time.monotonic()
            media = demux_mp4_to_ram(path)
            log(f"demuxed {style} ({len(media['v_pkts'])} frames) in {(time.monotonic()-t0)*1000:.0f}ms")
        except Exception as e:
            log("demux failed:", path, e)
            with self._lock:
                self.status = "error"
                self.last_error = f"Cannot load {style}: {e}"
            return

        with self._lock:
            self._stop_pipeline_locked()
            self._build_and_start_locked(media, style, st["sound"], st["volume"], with_audio=True)

    def health(self):
        """Return live playback telemetry for the UI and automated QA."""
        now = time.monotonic()
        cpu_s = _proc_cpu_seconds()
        dt_c = now - self._last_cpu_t
        if dt_c >= 0.8:
            # Total system CPU% (4 cores on Pi 4 -> divide by cpu_count)
            ncpu = os.cpu_count() or 4
            self._cpu_pct = round(100.0 * (cpu_s - self._last_cpu_s) / (dt_c * ncpu), 1)
            self._last_cpu_t = now
            self._last_cpu_s = cpu_s

        with self._lock:
            ft = list(self._ftimes)
            fps = 0.0
            p99_ms = 0.0
            max_ms = 0.0
            if len(ft) >= 10:
                span = ft[-1] - ft[0]
                if span > 0:
                    fps = round((len(ft) - 1) / span, 2)
                gaps = sorted((ft[i] - ft[i - 1]) * 1000.0 for i in range(1, len(ft)))
                p99_ms = round(gaps[int(len(gaps) * 0.99)], 1)
                max_ms = round(gaps[-1], 1)

            hw_zero_copy = "memory:DMABuf" in self.hw_caps or "DMA_DRM" in self.hw_caps
            return {
                "status": self.status,
                "error": self.last_error,
                "style": self.current_style,
                "resolution": f"{self.width}x{self.height}" if self.status == "playing" else "",
                "fps": fps,
                "dropped": self._qos_dropped,
                "p99_ms": p99_ms,
                "max_ms": max_ms,
                "loops": self._loops,
                "hw_zero_copy": hw_zero_copy,
                "decoder": "V4L2 H.264 -> VC4 KMS (DMA-BUF)" if hw_zero_copy else "GStreamer",
                "connector": self.connector_info,
                "audio": self.audio_dev,
                "cpu_pct": self._cpu_pct,
                "temp_c": read_pi_temp(),
                "uptime_s": int(now - self.started_at) if self.status == "playing" else 0,
            }


player = GstPlayer()


def cec(on):
    if not shutil.which("cec-ctl"):
        return
    try:
        subprocess.run(["cec-ctl", "-d0", "--playback", "-S"], capture_output=True, timeout=10)
        args = ["--image-view-on"] if on else ["--standby"]
        subprocess.run(["cec-ctl", "-d0", "--to", "0", *args], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        log("cec:", e)


def set_state(patch):
    with lock:
        st = load_state()
        was_on = st["power"]
        for k in ("style", "power", "sound", "volume", "cec"):
            if k in patch:
                st[k] = patch[k]
        if "schedule" in patch:
            st["schedule"].update({k: v for k, v in patch["schedule"].items()
                                   if k in ("enabled", "on", "off")})
        st["volume"] = max(0, min(100, int(st["volume"])))
        save_state(st)
        player.apply(st)
    if st["cec"] and was_on != st["power"]:
        threading.Thread(target=cec, args=(st["power"],), daemon=True).start()
    return st


# ------------------------------------------------------------------ schedule & watchdog
def in_window(now, on, off):
    t = now.strftime("%H:%M")
    if on == off:
        return True
    if on < off:
        return on <= t < off
    return t >= on or t < off  # overnight window, e.g. 18:00 -> 01:00


def scheduler():
    last = None
    while True:
        try:
            st = load_state()
            sch = st["schedule"]
            if sch.get("enabled"):
                want = in_window(dt.datetime.now(), sch["on"], sch["off"])
                if last is not None and want != last:
                    log("schedule ->", "on" if want else "off")
                    set_state({"power": want})
                last = want
            else:
                last = None
            with lock:
                st = load_state()
                if st["power"] and not player.alive():
                    log("watchdog: restarting player")
                    player.apply(st, force_reload=True)
        except Exception:
            traceback.print_exc()
        time.sleep(10)


# ------------------------------------------------------------------ adding videos
def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "video"


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True, timeout=60,
    ).stdout.strip()
    return float(out)


def transcode(src, vid, name):
    """Any video -> 1920x1080 30fps H.264 (bf=0, bt709) loop whose end crossfades into its start."""
    dur = min(probe_duration(src), MAX_SOURCE_S)
    if dur < 4:
        raise ValueError("video is shorter than 4 seconds")
    xf = round(min(2.0, dur / 5), 2)
    vf = (
        "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
        "fps=30,format=yuv420p,split=3[x][y][z];"
        f"[x]trim={xf}:{dur - xf},setpts=PTS-STARTPTS,fps=30[body];"
        f"[y]trim={dur - xf}:{dur},setpts=PTS-STARTPTS,fps=30[tail];"
        f"[z]trim=0:{xf},setpts=PTS-STARTPTS,fps=30[head];"
        f"[tail][head]xfade=transition=fade:duration={xf}:offset=0[xf];"
        "[body][xf]concat=n=2:v=1:a=0[v]"
    )
    tmp = os.path.join(VIDEOS, f".{vid}.part.mp4")
    cmd = ["nice", "-n", "10", "ffmpeg", "-y", "-loglevel", "error", "-t", str(dur), "-i", src]
    if os.path.exists(CRACKLE):
        cmd += ["-stream_loop", "-1", "-i", CRACKLE]
    cmd += ["-filter_complex", "[0:v]" + vf, "-map", "[v]"]
    if os.path.exists(CRACKLE):
        cmd += ["-map", "1:a", "-c:a", "aac", "-b:a", "128k"]
    # bf=0 + g=30 + bt709 ensures optimal Pi 4B V4L2 zero-copy zero-seam looping
    cmd += [
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high",
        "-level", "4.0", "-bf", "0", "-g", "30", "-maxrate", "9M", "-bufsize", "14M",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-threads", "3", "-t", f"{dur - xf:.3f}", "-fps_mode", "cfr", "-movflags", "+faststart", tmp,
    ]
    subprocess.run(cmd, check=True, timeout=3600)
    os.replace(tmp, os.path.join(VIDEOS, vid + ".mp4"))
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", "2", "-i",
         os.path.join(VIDEOS, vid + ".mp4"), "-frames:v", "1", "-vf", "scale=480:-2",
         os.path.join(VIDEOS, vid + ".jpg")],
        timeout=120,
    )
    with open(os.path.join(VIDEOS, vid + ".txt"), "w") as fh:
        fh.write(name + "\n")


def add_video(source, name, vid=None, background=True):
    vid = vid or f"{slug(name)}-{hashlib.sha1(f'{source}-{time.time()}'.encode()).hexdigest()[:6]}"
    jobs[vid] = {"name": name, "status": "working", "error": "", "updated": time.time()}

    def run():
        tmpdir = tempfile.mkdtemp(prefix="fireplace-", dir=DATA)
        try:
            src = source
            if re.match(r"https?://", source):
                jobs[vid].update(status="downloading", updated=time.time())
                src = os.path.join(tmpdir, "src")
                req = urllib.request.Request(source, headers={"User-Agent": "FireplacePlayer/2.0"})
                with urllib.request.urlopen(req, timeout=120) as r, open(src, "wb") as fh:
                    shutil.copyfileobj(r, fh)
            jobs[vid].update(status="converting", updated=time.time())
            transcode(src, vid, name)
            jobs[vid].update(status="done", updated=time.time())
            log("added", vid)
        except Exception as e:
            jobs[vid].update(status="failed", error=str(e)[:300], updated=time.time())
            log("add failed", vid, e)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
            if source.startswith(os.path.join(DATA, "upload-")):
                try:
                    os.unlink(source)
                except OSError:
                    pass

    if background:
        threading.Thread(target=run, daemon=True).start()
    else:
        run()
    return vid


# ------------------------------------------------------------------ web server
_page_cache = {"mtime": 0, "html": "<p>index.html missing</p>"}


def load_page():
    p = Path(HERE) / "index.html"
    try:
        mt = p.stat().st_mtime
        if mt != _page_cache["mtime"]:
            _page_cache["html"] = p.read_text(encoding="utf-8")
            _page_cache["mtime"] = mt
    except OSError:
        pass
    return _page_cache["html"]


_ts = {"at": 0, "data": {}}


def tailscale_info():
    if time.time() - _ts["at"] < 15:
        return _ts["data"]
    info = {}
    try:
        out = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                             text=True, timeout=5).stdout
        j = json.loads(out)
        info = {
            "state": j.get("BackendState", ""),
            "login": j.get("AuthURL", ""),
            "name": (j.get("Self") or {}).get("DNSName", "").rstrip("."),
        }
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    _ts.update(at=time.time(), data=info)
    return info


class Handler(BaseHTTPRequestHandler):
    server_version = "fireplace/2"

    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, ctype="application/json", head_only=False):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def body_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def snapshot(self):
        st = load_state()
        # Clean up completed jobs older than 30s
        now = time.time()
        active_jobs = {
            k: v for k, v in list(jobs.items())
            if v["status"] != "done" or (now - v.get("updated", 0) < 30)
        }
        return {
            "state": st,
            "videos": list_videos(),
            "jobs": active_jobs,
            "health": player.health(),
            "time": dt.datetime.now().strftime("%H:%M"),
            "host": socket.gethostname(),
            "tailscale": tailscale_info(),
        }

    def _send_asset(self, filename, ctype, max_age=3600, head_only=False):
        p = os.path.join(HERE, filename)
        if not os.path.exists(p):
            return self.send(404, {"error": "not found"}, head_only=head_only)
        with open(p, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", f"public, max-age={max_age}")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def _serve_get(self, head_only=False):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            host = self.headers.get("Host") or socket.gethostname()
            proto = self.headers.get("X-Forwarded-Proto") or "http"
            origin = f"{proto}://{host}"
            return self.send(200, load_page().replace("{{ORIGIN}}", origin), "text/html; charset=utf-8", head_only=head_only)
        if path == "/og-card.jpg":
            return self._send_asset("og-card.jpg", "image/jpeg", max_age=3600, head_only=head_only)
        if path in ("/apple-touch-icon.png", "/favicon.ico"):
            return self._send_asset("apple-touch-icon.png", "image/png", max_age=86400, head_only=head_only)
        if path == "/api/state":
            return self.send(200, self.snapshot(), head_only=head_only)
        if path == "/api/health":
            return self.send(200, player.health(), head_only=head_only)
        m = re.fullmatch(r"/thumb/([a-z0-9-]+)\.jpg", path)
        if m:
            p = os.path.join(VIDEOS, m.group(1) + ".jpg")
            if os.path.exists(p):
                with open(p, "rb") as fh:
                    data = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=300")
                self.end_headers()
                if not head_only:
                    self.wfile.write(data)
                return
        self.send(404, {"error": "not found"}, head_only=head_only)

    def do_GET(self):
        self._serve_get(head_only=False)

    def do_HEAD(self):
        self._serve_get(head_only=True)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/api/state":
                patch = self.body_json()
                if "style" in patch and not os.path.exists(os.path.join(VIDEOS, str(patch["style"]) + ".mp4")):
                    return self.send(400, {"error": "Unknown fireplace style"})
                set_state(patch)
                return self.send(200, self.snapshot())
            if path == "/api/restart-player":
                with lock:
                    st = load_state()
                    player.apply(st, force_reload=True)
                return self.send(200, self.snapshot())
            if path == "/api/add-url":
                b = self.body_json()
                url = b.get("url", "").strip()
                name = b.get("name", "").strip() or "My Fireplace"
                if not re.match(r"https?://", url):
                    return self.send(400, {"error": "Enter a valid http(s) link to a video file"})
                add_video(url, name)
                return self.send(200, self.snapshot())
        except (ValueError, KeyError) as e:
            return self.send(400, {"error": str(e)})
        self.send(404, {"error": "not found"})

    def do_PUT(self):
        u = urllib.parse.urlparse(self.path)
        if u.path != "/api/upload":
            return self.send(404, {"error": "not found"})
        name = urllib.parse.parse_qs(u.query).get("name", ["My Fireplace"])[0][:60]
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 2 * 1024 ** 3:
            return self.send(400, {"error": "File is empty or too large (2 GB max)"})
        fd, tmp = tempfile.mkstemp(prefix="upload-", dir=DATA)
        with os.fdopen(fd, "wb") as fh:
            left = n
            while left:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                fh.write(chunk)
                left -= len(chunk)
        add_video(tmp, name)
        self.send(200, self.snapshot())

    def do_DELETE(self):
        m = re.fullmatch(r"/api/video/([a-z0-9-]+)", urllib.parse.urlparse(self.path).path)
        if not m:
            return self.send(404, {"error": "not found"})
        vid = m.group(1)
        with lock:
            st = load_state()
            if st["style"] == vid:
                return self.send(400, {"error": "That fireplace is currently playing — switch to another style first"})
            for ext in (".mp4", ".jpg", ".txt"):
                try:
                    os.unlink(os.path.join(VIDEOS, vid + ext))
                except OSError:
                    pass
            jobs.pop(vid, None)
        self.send(200, self.snapshot())


class ReuseHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class DualStackHTTPServer(ReuseHTTPServer):
    """Listen on both IPv6 and IPv4 (handles Tailscale IPv6 MagicDNS on iOS)."""
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def make_httpd(bind, port):
    if bind in ("0.0.0.0", "::", ""):
        try:
            return DualStackHTTPServer(("::", port), Handler)
        except OSError as e:
            log("dual-stack bind fallback to IPv4:", e)
    return ReuseHTTPServer((bind, port), Handler)


def serve():
    os.makedirs(VIDEOS, exist_ok=True)
    clear_fb_black()

    httpd = make_httpd(BIND, PORT)

    def shutdown_handler(signum, _frame):
        log(f"received signal {signum}, shutting down cleanly...")
        player.stop()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown_handler)
    signal.signal(signal.SIGINT, shutdown_handler)

    with lock:
        player.apply(load_state())
    threading.Thread(target=scheduler, daemon=True).start()
    log(f"control page on http://{socket.gethostname()}:{PORT}/")
    httpd.serve_forever()
    player.stop()


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "serve":
        serve()
    elif len(sys.argv) >= 4 and sys.argv[1] == "add":
        os.makedirs(VIDEOS, exist_ok=True)
        vid = sys.argv[4] if len(sys.argv) > 4 else None
        vid = add_video(sys.argv[2], sys.argv[3], vid=vid, background=False)
        print(vid, jobs[vid]["status"], jobs[vid]["error"])
        sys.exit(0 if jobs[vid]["status"] == "done" else 1)
    else:
        print(__doc__)
        sys.exit(2)
