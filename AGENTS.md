# AGENTS.md — Instructions for LLMs & Coding Agents (PiFireplace)

This repository (**PiFireplace**) powers a dedicated Raspberry Pi 4B full-screen 1080p TV-in-the-fireplace player with a zero-dependency web control UI. Follow these guidelines when modifying the player, UI, or rendering new fireplace styles.

## Architecture & Performance Contract

- **Playback engine (`fireplace.py`):** Uses GStreamer (`python3-gi`, `Gst 1.0`) to decode H.264 on the Pi 4B's hardware V4L2 M2M codec (`bcm2835-codec`, `v4l2h264dec capture-io-mode=4`) and scan out frames zero-copy over DMA-BUF directly to the VC4 KMS display plane (`kmssink driver-name=vc4 connector-id=<id> sync=true`).
  - **Do NOT switch back to `mpv`:** On Pi 4B (Debian Bookworm/Trixie), `mpv --vo=gpu` software decode burns ~85% CPU, and `mpv --hwdec=v4l2m2m` drops >50% of frames on H.264 streams with B-frames.
  - **True gapless looping:** `demux_mp4_to_ram()` pre-demuxes the active MP4 into RAM packet rings and feeds `appsrc` with continuously incrementing timestamps (`pts = dts = idx * frame_dur`). `v4l2h264dec` never sees an EOS or seek, eliminating loop-seam stutters and SD-card wear.
  - **Audio routing & per-style soundscapes:** `find_audio_devices()` outputs simultaneously to the active HDMI port (`hdmi:CARD=vc4hdmi*,DEV=0`, clock master `sync=true`) and the Pi's 3.5mm jack (`plughw:CARD=Headphones,DEV=0`, non-clock-master `sync=false async=false provide-clock=false` behind a `queue leaky=downstream` so dual crystals never stall video). For built-in styles, `demux_mp4_to_ram()` prefers companion `videos/<id>.m4a` (falling back to `videos/crackle.m4a`) over any older embedded MP4 audio; all tracks are mastered to `-20 dB RMS` (`-4` to `-6 dBFS` peak, `44.1 kHz` stereo AAC, 60s seamless circular loop) to match `_volume_curve()` without clipping.
  - **Target QA bar on Pi 4B:** `1920x1080`, `30.0 fps`, `dropped == 0`, `hw_zero_copy == True` (`memory:DMABuf` / `DMA_DRM`), `p99_ms <= 36.0`, `cpu_pct <= 8.0%` total, clean `SIGTERM` shutdown without `SIGKILL`.
- **Web server (`fireplace.py` + `index.html`):**
  - Pure stdlib `DualStackHTTPServer` (`AF_INET6` bound to `::` with `IPV6_V6ONLY=0` so both IPv4 and IPv6 LAN/Tailscale clients connect cleanly), zero external CDN dependencies (must work offline).
  - Always keep `do_HEAD` working alongside `do_GET` so link unfurlers (iMessage, Slack, Discord) can probe `/`, `/og-card.jpg`, and `/apple-touch-icon.png`.
  - Keep `index.html` auto-reloaded by mtime via `load_page()`.

## Video Encoding Contract (Critical for Hardware Zero-Copy)

Every video in `videos/<id>.mp4` MUST satisfy:
- **Resolution & FPS:** `1920x1080`, constant `30/1` fps (`-fps_mode cfr`).
- **Codec & Profile:** H.264 (`libx264`), High profile, Level `4.0`, `yuv420p`.
- **Zero B-frames & 1s GOP:** `-bf 0 -g 30` (required for sub-millisecond jitter continuous-PTS looping on `v4l2h264dec`).
- **Explicit BT.709 colorimetry:** `-color_primaries bt709 -color_trc bt709 -colorspace bt709` (unspecified colorimetry causes V4L2 caps negotiation failures).
- **Seamless loop:** Frame `N-1` must flow seamlessly into frame `0` (either mathematically periodic in `tools/render_styles.py` or crossfaded).
- **Companion files:** Every `videos/<id>.mp4` needs `videos/<id>.jpg` (480px wide JPEG thumbnail), `videos/<id>.txt` (single-line display name), and optionally `videos/<id>.m4a` (seamless 44.1 kHz stereo AAC soundscape mastered near `-20 dB RMS`; otherwise `videos/crackle.m4a` is used automatically).

## Adding a New Fireplace Style

1. **Artwork (if painted/hybrid):** Place 16:9 source art in `tools/assets/<id>_bg.jpg` (EXIF-stripped, no watermarks/text). **Frame straight-on INSIDE the firebox** (no room, no mantel, no "fireplace inside a fireplace") with dark soot-charcoal edges that melt into a real fireplace opening, and leave the firebox cavity directly above the logs dark/unobstructed for animated flames.
2. **Coordinate mapping:** Always render a gridded coordinate overlay first so flame roots, firebox arches, and animated elements align pixel-accurately.
3. **Renderer:** Add `style_<id>()` in `tools/render_styles.py` using `_make_flame_engine(...)` (all frequencies must be integer cycles per `LOOP_S = 20` seconds so the loop is 100% periodic) and register it in `STYLES`.
   - For pixel art styles, render at an integer divisor of `1920x1080` (e.g., `96x54` = exact `20x` scale, `192x108` = `10x`, `320x180` = `6x`) and set `frame.scale = "neighbor"`.
4. **Visual QA BEFORE full render:** Render 1–2 single preview frames and inspect them visually for blown-out white cores, misaligned flame bases, unintended warp spillover, or clipping before running the full 600-frame encode.
5. **Render full loop:**
   ```bash
   uv run --with numpy --with pillow python3 tools/render_styles.py <id>
   ```
6. **Register order:** Add `<id>` to `BUILTIN_IDS` and `STYLE_ORDER` in `fireplace.py`.
7. **Verify with `ffprobe`:** Confirm `1920,1080,0,bt709,30/1,20.000000,600` (`has_b_frames=0`).

## QA & Verification Checklist

Never ship untested changes. Before finishing any change:
- Run `python3 -m py_compile fireplace.py tools/render_styles.py prepare_card.py`.
- Verify live playback on the Pi via `GET /api/health` across every new/modified style (`dropped == 0`, `hw_zero_copy == true`, `fps ~ 30.0`, `p99_ms <= 36`, `cpu_pct < 10%`) and across at least one full 20-second loop seam (`loops >= 1`).
- Check `http://<host>/` in a real browser (desktop and 390px mobile viewport) for 0 console errors, 0 failed network requests, and clean layout.
- Scan for accidental PII (usernames, tailnet hostnames, LAN IPs, EXIF metadata) before committing.
