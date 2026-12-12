<p align="center">
  <img src="github-card.png" alt="PiFireplace — 25 cozy, aquatic, holiday & cosmic 1080p fires for Raspberry Pi 4B" width="100%">
</p>

# PiFireplace

A turn-key Raspberry Pi 4B full-screen **1080p looping TV-in-the-fireplace player** designed for a display placed inside a real fireplace opening, with a fast, cozy mobile web remote over your LAN or Tailscale.

- **Hardware Zero-Copy 1080p Playback:** Decodes H.264 on the Pi 4B's V4L2 hardware codec (`bcm2835-codec`) and scans out DMA-BUF frames straight to the VC4 KMS display plane via GStreamer (`v4l2h264dec` → `kmssink`) — no desktop environment, no X11/Wayland, no GPU shader upload overhead.
- **Measured Pi 4B Performance:** **30.0 fps locked · 0 dropped frames · 33.6 ms p99 frame pacing · ~3.5% total CPU · ~53°C** (down from ~85% CPU with `mpv`).
- **True Gapless Looping:** Pre-demuxes the active video and audio tracks into RAM and streams continuous monotonically increasing timestamps — zero stutter at the loop seam, zero black flash, and zero SD-card wear during 24/7 operation.
- **Warm Per-Style Soundscapes (HDMI + 3.5mm Simultaneous):** 60-second seamless hearth loops mastered for small TV/monitor speakers and headphones alike, with subtle style-matched Easter eggs (sleeping cat purrs on Miso & Salem, distant UFO bloops on Armageddon, chiptune crackle & bloops on 8-Bit Hearth, midnight window rain on Neon Rain, subtle warped-tape wobble on Fever Dream AI, and more) — streamed simultaneously to both the active HDMI port and the Pi's 3.5mm jack.
- **Friendly Zero-Dependency Web UI:** Dual-stack IPv4/IPv6 server (works smoothly over LAN and Tailscale, including mobile `tailscale serve` HTTPS). Switch fires with one tap, toggle power, adjust sound/volume live without restarting video, set a daily on/off schedule, optionally wake/sleep your TV over HDMI-CEC, and monitor live Pi smoothness & temperature.

## The 25 Built-in Hearths

### Classic & Cozy Hearths
| | Style | Vibe |
|---|---|---|
| <img src="videos/realistic.jpg" width="180"> | **Realistic** *(Default)* | Straight-on full-bleed dark soot-stained brick firebox interior with charred oak logs on a wrought-iron grate, breathing coals, natural flames, and rising embers |
| <img src="videos/iron-screen.jpg" width="180"> | **Art Nouveau Hearth** | Full-bleed angled herringbone brick firebox framed by an open hand-forged Art Nouveau wrought-iron filigree screen with oak flames dancing behind the scrollwork |
| <img src="videos/miso-salem.jpg" width="180"> | **Miso & Salem** | Two real cats (Miso the snowshoe Siamese and Salem the fluffy black cat) fast asleep and gently breathing on a sheepskin rug right at the lip of a roaring dark brick firebox, with subtle purring |
| <img src="videos/classic.jpg" width="180"> | **Classic** | Procedural warm flames over glowing charred logs on dark brick |
| <img src="videos/embers.jpg" width="180"> | **Embers** | Late-night breathing coal bed with low flames and drifting sparks |

### Water, Nature & Aquariums
| | Style | Vibe |
|---|---|---|
| <img src="videos/fire-waterfall.jpg" width="180"> | **Fire & Water** | Lush mossy fern grotto waterfall cascading inside obsidian firebox walls behind a ribbon of golden flames over lava rocks, with drifting golden fireflies and blended fire + waterfall audio |
| <img src="videos/stone-waterfall.jpg" width="180"> | **Zen Waterfall** | Full-bleed angled wet basalt stone firebox with a serene central sheet waterfall pouring into a dark river-pebble reflection pool, expanding ripples, mist, and grotto water audio |
| <img src="videos/bamboo-fountain.jpg" width="180"> | **Bamboo Fountain** | Shallow Kyoto stone firebox housing a close-up hemp-bound bamboo `kakehi` spout pouring into a rough-hewn granite `tsukubai` basin with orbiting pink sakura blossoms, backlit bamboo slats, and swaying maple leaves |
| <img src="videos/aquarium.jpg" width="180"> | **Reef Aquarium** | Edge-to-edge built-in tropical reef canyon aquarium with rippling sunlit water, swaying sea-grass & peach anemone, rising air bubbles, swimming reef fish, and soothing airstone ambience |
| <img src="videos/coral-tank.jpg" width="180"> | **Coral Tank** | Bright indoor saltwater coral reef tank with angled glass reflections, pink bubble-tip anemone, green brain coral, frothy airstone column, Mandarin dragonet, clownfish, tangs, butterflyfish, and flame angelfish |

### Holiday & Seasonal
| | Style | Vibe |
|---|---|---|
| <img src="videos/holiday-candles.jpg" width="180"> | **Candlelight & Pine** | Fourteen staggered ivory pillar candles on antique brass stands nestled in Fraser fir boughs, glossy holly berries, pinecones, and cinnamon sticks inside the brick firebox, each flame swaying independently |
| <img src="videos/gingerbread-village.jpg" width="180"> | **Gingerbread Hearth** | Snow-dusted miniature Bavarian gingerbread village inside the dark brick firebox with glowing candlelit windows, curling chimney smoke, twinkling fairy lights, snowfall, and a vintage toy steam train chugging across the foreground track |
| <img src="videos/santa-boots.jpg" width="180"> | **Stuck in the Flue** | Playful Christmas Eve gag: Santa's snow-dusted leather boots & red velvet fur cuffs dangling from the dark upper chimney flue over low embers, wiggling periodically and shaking down snowflakes & soot sparkles (with subtle distant sleighbells & rooftop snow crunch — zero "Ho Ho Ho") |

### Whimsical, Retro & Sci-Fi
| | Style | Vibe |
|---|---|---|
| <img src="videos/hearth-sprite.jpg" width="180"> | **Hearth Sprite** | Full-bleed hand-painted watercolor stone firebox with a hanging brass kettle and a cheeky animated fire sprite (blinking, glancing eyes, grinning mouth, and blue heart glow) |
| <img src="videos/arcade.jpg" width="180"> | **8-Bit Hearth** | Full-screen straight-on firebox built entirely from giant chonky 20×20 arcade pixels (`96×54` exact integer nearest-neighbor scale to 1080p) with retro chiptune crackle & subtle bloops |
| <img src="videos/rpg.jpg" width="180"> | **16-Bit Tavern** | Full-bleed SNES pixel-art medieval stone firebox (`240×135` exact 8× integer scale) with hanging iron cauldron, stepped pixel flames, and a sleeping pixel tabby cat on the hearthstone |
| <img src="videos/pixel.jpg" width="180"> | **Pixel** | Classic demoscene cellular pixel fire |
| <img src="videos/cartoon.jpg" width="180"> | **Cartoon** | Bold storybook-banded flat flames on warm brick |
| <img src="videos/vaporwave-hearth.jpg" width="180"> | **Vaporwave Firebox** | Pitch-black matte-obsidian grid firebox melting into the real opening, chrome grate with magenta-cyan plasma flames, sliced sunset sun, and shimmering neon ocean horizon |
| <img src="videos/vaporwave.jpg" width="180"> | **Vaporwave** | Retro-80s darkwave terrace with electric magenta-cyan plasma flames, sliced sunset sun, marble bust, chrome pillars, shimmering neon ocean, and subtle CRT scanlines |
| <img src="videos/cyberpunk-hearth.jpg" width="180"> | **Neon Rain Firebox** | Full-bleed dark brushed-steel glass-backed cyberpunk firebox overlooking a rainy midnight neon megacity with falling rain streaks, distant flying cars, and warm flames |
| <img src="videos/cyberpunk.jpg" width="180"> | **Neon Rain** | Rainy midnight cyberpunk loft fireplace overlooking a misty neon megacity with falling rain streaks on the glass, distant flying cars, and a steaming mug |
| <img src="videos/armageddon-cavern.jpg" width="180"> | **Armageddon Cavern** | TV-in-the-fireplace edition of Armageddon — pitch-black rocky firebox cavern opening straight into Anne Spalter's rotating cosmic spiral portal, painted UFOs, tractor beam, and starry-eyed aliens nestled on the hearth ledges |
| <img src="videos/armageddon.jpg" width="180"> | **Armageddon** | Surrealist "Happy Apocalypse" inspired by Anne Spalter's digital fine art — wide cosmic desert, rotating geometric spiral portal, painted UFOs & turquoise tractor beam, comets, and aliens roasting a marshmallow |
| <img src="videos/bad-ai.jpg" width="180"> | **Fever Dream AI** | Full-bleed cursed early-2023 bad-AI brick firebox — swimming braided challah & marinara spaghetti logs, Dali melting pocket watch, and a hand poking out of a brick cubbyhole roasting a marshmallow-to-pepperoni-pizza fork |

## Quick Start

### Hardware
- **Raspberry Pi 4B** (2 GB / 4 GB / 8 GB) running **Raspberry Pi OS Lite (64-bit, Bookworm or Trixie)**
- TV or display connected via micro-HDMI (either HDMI port is auto-detected; audio streams simultaneously over the active HDMI port and the Pi's 3.5mm headphone jack)

### Option A: Install on a Running Pi

```bash
git clone https://github.com/twidtwid/PiFireplace.git
scp -r PiFireplace <user>@fireplace.local:~
ssh <user>@fireplace.local 'cd ~/PiFireplace && sudo ./install.sh'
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
| `tools/render_styles.py` | Reproducible 1080p30 seamless-loop renderers for built-in styles |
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
