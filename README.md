<p align="center">
  <img src="github-card.png" alt="Fireplace — 13 cozy, cosmic & slightly unhinged 1080p fires for Raspberry Pi 4B" width="100%">
</p>

# Fireplace

A turn-key Raspberry Pi 4B full-screen **1080p looping fireplace player** designed for a TV placed in (or covering) a fireplace, with a fast, cozy mobile web remote over your LAN or Tailscale.

- **Hardware Zero-Copy 1080p Playback:** Decodes H.264 on the Pi 4B's V4L2 hardware codec (`bcm2835-codec`) and scans out DMA-BUF frames straight to the VC4 KMS display plane via GStreamer (`v4l2h264dec` → `kmssink`) — no desktop environment, no X11/Wayland, no GPU shader upload overhead.
- **Measured Pi 4B Performance:** **30.0 fps locked · 0 dropped frames · 33.6 ms p99 frame pacing · ~3.5% total CPU · ~53°C** (down from ~85% CPU with `mpv`).
- **True Gapless Looping:** Pre-demuxes the active video and audio tracks into RAM and streams continuous monotonically increasing timestamps — zero stutter at the loop seam, zero black flash, and zero SD-card wear during 24/7 operation.
- **Warm Per-Style Soundscapes (HDMI + 3.5mm Simultaneous):** 60-second seamless hearth loops mastered for small TV/monitor speakers and headphones alike, with subtle style-matched Easter eggs (sleeping cat purrs on Miso & Salem, distant UFO bloops on Armageddon, chiptune crackle & bloops on 8-Bit Hearth, midnight window rain on Neon Rain, subtle warped-tape wobble on Fever Dream AI, and more) — streamed simultaneously to both the active HDMI port and the Pi's 3.5mm jack.
- **Friendly Zero-Dependency Web UI:** Dual-stack IPv4/IPv6 server (works smoothly over LAN and Tailscale, including mobile `tailscale serve` HTTPS). Switch fires with one tap, toggle power, adjust sound/volume live without restarting video, set a daily on/off schedule, optionally wake/sleep your TV over HDMI-CEC, and monitor live Pi smoothness & temperature.

## The 13 Built-in Hearths

| | Style | Vibe |
|---|---|---|
| <img src="videos/armageddon.jpg" width="180"> | **Armageddon** | Surrealist "Happy Apocalypse" inspired by Anne Spalter's digital fine art — rotating geometric cosmic portal, painted UFOs & turquoise tractor beam, shooting comets, and starry-eyed aliens roasting a marshmallow |
| <img src="videos/miso-salem.jpg" width="180"> | **Miso & Salem** | Two real cats (Miso the snowshoe Siamese and Salem the fluffy black cat) fast asleep and gently breathing on a shaggy sheepskin rug in front of a crackling brick hearth |
| <img src="videos/realistic.jpg" width="180"> | **Realistic** | Straight-on full-bleed dark soot-stained brick firebox interior with charred oak logs on a wrought-iron grate, breathing coals, natural flames, and rising embers |
| <img src="videos/hearth-sprite.jpg" width="180"> | **Hearth Sprite** | Hand-painted watercolor cottage hearth with a cheeky animated fire sprite (blinking, glancing eyes, grinning mouth, blue heart glow, and flickering candles) |
| <img src="videos/vaporwave.jpg" width="180"> | **Vaporwave** | Retro-80s darkwave terrace with electric magenta-cyan plasma flames, sliced sunset sun, marble bust, chrome pillars, shimmering neon ocean, and subtle CRT scanlines |
| <img src="videos/arcade.jpg" width="180"> | **8-Bit Hearth** | Full-screen straight-on firebox built entirely from giant chonky 20×20 arcade pixels (`96×54` exact integer nearest-neighbor scale to 1080p) |
| <img src="videos/rpg.jpg" width="180"> | **16-Bit Tavern** | Crisp SNES-era pixel-art RPG inn hearth with stepped pixel flames, flickering mantel candle, sword & shield, and a sleeping pixel tabby cat |
| <img src="videos/cyberpunk.jpg" width="180"> | **Neon Rain** | Rainy midnight cyberpunk loft fireplace overlooking a misty neon megacity with falling rain streaks on the glass, distant flying cars, and a steaming mug |
| <img src="videos/bad-ai.jpg" width="180"> | **Fever Dream AI** | Lovingly cursed early-2023 bad-AI comedy hearth — Escher bricks, swimming breadstick/spaghetti logs, melting clocks, a glowing 4-eared Victorian cat portrait, and a marshmallow-to-pizza fork |
| <img src="videos/classic.jpg" width="180"> | **Classic** | Procedural warm flames over glowing charred logs on dark brick |
| <img src="videos/embers.jpg" width="180"> | **Embers** | Late-night breathing coal bed with low flames and drifting sparks |
| <img src="videos/cartoon.jpg" width="180"> | **Cartoon** | Bold storybook-banded flat flames on warm brick |
| <img src="videos/pixel.jpg" width="180"> | **Pixel** | Classic demoscene cellular pixel fire |

## Quick Start

### Hardware
- **Raspberry Pi 4B** (2 GB / 4 GB / 8 GB) running **Raspberry Pi OS Lite (64-bit, Bookworm or Trixie)**
- TV or display connected via micro-HDMI (either HDMI port is auto-detected; audio streams simultaneously over the active HDMI port and the Pi's 3.5mm headphone jack)

### Option A: Install on a Running Pi

```bash
git clone https://github.com/twidtwid/fireplace.git
scp -r fireplace <user>@fireplace.local:~
ssh <user>@fireplace.local 'cd ~/fireplace && sudo ./install.sh'
```

Re-running `sudo ./install.sh` updates the code and built-in hearths while preserving `/var/lib/fireplace/state.json`.

### Option B: Provision a Fresh SD Card (Auto-Installs on First Boot)

1. Flash **Raspberry Pi OS Lite (64-bit)** using Raspberry Pi Imager (configure hostname `fireplace`, Wi-Fi, timezone, user, and SSH).
2. Re-insert the SD card and run:
   ```bash
   python3 prepare_card.py /Volumes/bootfs
   ```
3. Boot the Pi connected to your TV — first boot installs packages, enables quiet boot (no login prompt or cursor), starts the player, and optionally connects to Tailscale.

Once running, open **`http://fireplace/`** (on Tailscale) or **`http://fireplace.local/`** (on home Wi-Fi). For automatic HTTPS on iOS/mobile Tailscale clients, run `sudo tailscale serve --bg http://127.0.0.1:80` on the Pi.

## Rendering & Customizing Styles

All built-in hearths are generated reproducibly on a desktop/laptop (not on the Pi) with Python (`numpy` + `Pillow`) and `ffmpeg`:

```bash
# Render a single style
uv run --with numpy --with pillow python3 tools/render_styles.py armageddon

# Render all built-in styles
uv run --with numpy --with pillow python3 tools/render_styles.py
```

Want to contribute your own fireplace style? Check out **[CONTRIBUTING.md](CONTRIBUTING.md)** (and **[AGENTS.md](AGENTS.md)** if you're working with an AI coding agent).

## Repository Layout

| Path | Description |
|---|---|
| `fireplace.py` | GStreamer V4L2→KMS zero-copy player, RAM loop feeder, scheduler, HDMI-CEC, HTTP server |
| `index.html` | Mobile-first control page (zero external dependencies) |
| `install.sh` | Installs GStreamer/ffmpeg, systemd service, quiet boot, and Tailscale |
| `firstboot.sh`, `prepare_card.py` | Optional headless first-boot SD card provisioning |
| `tools/render_styles.py` | Reproducible 1080p30 seamless-loop renderers for all 13 built-in styles |
| `tools/assets/` | Source artwork for the painted/hybrid hearths |
| `videos/` | Pre-rendered 1080p30 H.264 (`bf=0`, `bt709`) loops, thumbnails, shared `crackle.m4a`, and per-style `.m4a` soundscapes |
| `og-card.jpg`, `github-card.png` | Open Graph (`1200×630`) and GitHub Social Preview (`1280×640`) cards |
| `AGENTS.md`, `CONTRIBUTING.md` | Agent instructions and contributor guide for adding new fireplaces |

## Useful Commands on the Pi

```bash
# Live playback health (fps, dropped frames, CPU%, temp, DMA-BUF status)
curl -s http://fireplace/api/health | python3 -m json.tool

# Follow service logs
journalctl -u fireplace -f
```

## License

[MIT](LICENSE)
