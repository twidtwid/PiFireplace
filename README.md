<p align="center">
  <img src="github-card.png" alt="PiFireplace — 25 cozy, aquatic, holiday & cosmic 1080p fires for Raspberry Pi 4B" width="100%">
</p>

# PiFireplace

Turn a Raspberry Pi 4B and an HDMI display into a full-screen fireplace. Choose from 25 looping scenes, from oak logs to a coral reef. Use your phone to switch scenes, adjust sound, or schedule the fire.

[Quick start](#quick-start) · [Gallery](#the-25-built-in-hearths) · [Development](#development) · [Changelog](CHANGELOG.md)

- **Playback** — GStreamer decodes H.264 in hardware and sends frames directly to the display via DMA-BUF. The player loops packets from RAM without restarting the decoder.
- **Sound** — Listen through HDMI and the headphone jack together. Scenes can use custom audio, including purring cats and rain, or share the crackling fire.
- **Control** — The built-in web remote works over the local network or Tailscale. You can change volume during playback, check frame timing, and control compatible TVs over HDMI-CEC.

A Pi 4B recorded 30 fps at 1080p, zero dropped frames, 33.6 ms p99 frame spacing, and about 3.5% total CPU usage.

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

Use a Raspberry Pi 4B running Raspberry Pi OS Lite (64-bit Bookworm or Trixie). Connect the display to either micro-HDMI port. The installer needs internet access to fetch packages.

### Get the player and videos

Run these commands on the Pi for option A or on your computer for option B.

```bash
git clone --depth 1 https://github.com/twidtwid/PiFireplace.git
cd PiFireplace
```

**Allow about 500 MiB for the media download.** The `--depth 1` option skips older commits. Git still downloads the current `videos/` directory, which both installation methods use. If you only want to run tests, see [Development](#development).

### Option A — Install on a running Pi

From the checkout on the Pi, run the installer as your regular user with `sudo`.

```bash
sudo bash install.sh
```

To update an existing installation, run `git pull --ff-only` and repeat the install command. The installer keeps your settings in `/var/lib/fireplace/state.json`.

### Option B — Prepare a fresh SD card

1. Flash Raspberry Pi OS Lite (64-bit) with Raspberry Pi Imager. Set the hostname to `fireplace` and configure Wi-Fi, timezone, user, and SSH.
2. Reinsert the card. From the checkout on your computer, run the following command. Replace the example macOS path with your boot partition's mount point.

   ```bash
   python3 prepare_card.py /Volumes/bootfs
   ```

3. Eject the card, insert it in the Pi, and power on. Allow time for package installation and a reboot.

### Open the remote

Visit [fireplace.local](http://fireplace.local/) on your home network. Substitute your Pi's hostname if you chose another name. Keep the remote on a trusted network. See [SECURITY.md](SECURITY.md) for details.

If you joined the Pi to Tailscale, visit [fireplace](http://fireplace/). To enable HTTPS through Tailscale, run `sudo tailscale serve --bg http://127.0.0.1:80` on the Pi.

## Development

For a small checkout that skips the media and artwork, start in a new directory and run the following commands.

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/twidtwid/PiFireplace.git
cd PiFireplace
git sparse-checkout set --no-cone '/*' '!/videos/' '!/tools/assets/'
```

Run the same checks as CI on Python 3.11 or 3.13 from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m py_compile fireplace.py tools/render_styles.py prepare_card.py
ruff check .
python -m pytest -q -W error
```

The tests use temporary files, simulated displays, and mock GStreamer pipelines. They run on Linux and macOS without a Pi, FFmpeg, or a real SD card. Check playback and frame timing on a Pi when changing the video pipeline.

Run `git sparse-checkout disable` to fetch the media and artwork before installing or rendering.

### Media for future releases

The current checkout includes the videos. For future releases, maintainers can attach a versioned `videos-<version>.tar.gz` archive and its SHA-256 checksum to the matching [GitHub release](https://github.com/twidtwid/PiFireplace/releases). Keep the top-level `videos/` directory, MP4 loops, JPEG thumbnails, text labels, and M4A soundtracks together. Document how to verify and extract the archive in the repository root before changing either installation path.

## Rendering & Customizing Styles

The renderer supports 16 of the 25 bundled scenes. Use a computer with `uv` and `ffmpeg` installed. Rendering overwrites the corresponding files in `videos/`.

```bash
# Render a single style
uv run --with numpy --with pillow python3 tools/render_styles.py armageddon

# Render every style registered in tools/render_styles.py
uv run --with numpy --with pillow python3 tools/render_styles.py
```

Want to contribute your own fireplace style? Check out **[CONTRIBUTING.md](CONTRIBUTING.md)** (and **[AGENTS.md](AGENTS.md)** if you're working with an AI coding agent).

## Repository Layout

| Path | Description |
|---|---|
| `fireplace.py` | GStreamer V4L2→KMS zero-copy player, RAM loop feeder, scheduler, HDMI-CEC, HTTP server |
| `tests/` | Hardware-independent tests for playback, controls, and card setup |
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
