# Contributing a Fireplace to PiFireplace

Contributions are very welcome — especially new TV-in-the-fireplace styles! Whether you're crafting a cozy realistic hearth, a pixel-art dungeon firebox, an animated cosmic portal, or something delightfully unhinged, here is how to build one that runs silky-smooth at 1080p on a Raspberry Pi 4B.

## Requirements for Any Contributed Fireplace

Every fireplace style lives in `videos/` as three required files (plus an optional custom soundscape):
- `videos/<id>.mp4` — **1920×1080, 30 fps, seamless loop**
- `videos/<id>.jpg` — **480px-wide JPEG thumbnail**
- `videos/<id>.txt` — **Display name** (one line, e.g. `Cosmic Hearth`)
- `videos/<id>.m4a` *(optional)* — **Custom seamless ambient audio loop** (`44.1 kHz` stereo AAC, ~`-20 dB RMS`, subtle enough to leave on for hours; if omitted, the shared `videos/crackle.m4a` warm hearth loop plays automatically)

### Strict Encoding Spec (Pi 4B Hardware Zero-Copy)

To play at ~3.5% CPU with 0 dropped frames and zero loop-seam stutter on the Pi 4B's V4L2 hardware decoder (`bcm2835-codec`), every `.mp4` must match:

```bash
ffmpeg -y -i input.mov -stream_loop -1 -i videos/crackle.m4a \
  -vf "scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080,format=yuv420p" \
  -c:v libx264 -profile:v high -level 4.0 -preset slow \
  -bf 0 -g 30 -crf 19 -maxrate 9M -bufsize 14M \
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 \
  -c:a aac -b:a 128k -fps_mode cfr -movflags +faststart \
  videos/<id>.mp4
```

Verify your encode with `ffprobe`:
```bash
ffprobe -v error -select_streams v:0 \
  -show_entries stream=width,height,has_b_frames,color_space,r_frame_rate,duration,nb_frames \
  -of csv=p=0 videos/<id>.mp4
# Expected: 1920,1080,0,bt709,30/1,20.000000,600
```

## Two Ways to Build a Style

### Option 1: Painted/Photographic Scene + Procedural Animation (Recommended)
This is how `Armageddon`, `Miso & Salem`, `Realistic`, `Hearth Sprite`, `Vaporwave`, `Neon Rain`, and `Fever Dream AI` are built:

1. Create a full-bleed 16:9 backdrop image (`tools/assets/<id>_bg.jpg`) with a **dark, empty firebox cavity directly above the logs** so animated flames composite naturally.
2. Strip any EXIF metadata and make sure you have rights to share the artwork (original art, CC0, or properly licensed assets).
3. Add a `style_<id>()` function in `tools/render_styles.py` using `_make_flame_engine(...)`.
   - Keep all animation cycles as **integer multiples per loop** (`LOOP_S = 20` seconds) so frame `599` flows invisibly into frame `0`.
4. Register `<id>` in `STYLES` in `tools/render_styles.py`, and in `BUILTIN_IDS` / `STYLE_ORDER` in `fireplace.py`.
5. Render locally on your computer (not on the Pi):
   ```bash
   uv run --with numpy --with pillow python3 tools/render_styles.py <id>
   ```

### Option 2: Pure Procedural / Pixel Art
For chonky pixel-art styles (like `8-Bit Hearth` at `96×54` → exact 20× integer scaling to `1920×1080`), set:
```python
frame.size = (96, 54)      # integer divisor of 1920x1080
frame.scale = "neighbor"   # crisp nearest-neighbor pixel edges
```

## Design Tips for TVs Inside a Real Fireplace
- **Frame INSIDE the firebox (no "fireplace inside a fireplace"):** Because the screen sits inside a real mantel and surround, straight-on full-bleed interior firebox views with deep dark soot-charcoal outer edges look dramatically more convincing than wide living-room scenes with a second mantel drawn inside the screen.
- **No shaky handheld video:** If using real footage, the camera must be 100% tripod-locked.
- **Mind dark-room contrast:** TVs inside a fireplace look best when the surrounding edges stay rich and dark so the firelight pops without washing out the room.
- **Avoid blown-out white cores:** Keep flame highlights rich amber-gold with only small incandescent inner filaments.
- **Avoid trademarks/IP:** Keep character names and art original.

## Pull Request Checklist
- [ ] Video verified with `ffprobe` (`1920x1080`, `30/1` fps, `has_b_frames=0`, `bt709`)
- [ ] Loop seam checked visually (no jump or flash between last frame and frame 0)
- [ ] Thumbnail `videos/<id>.jpg` and title `videos/<id>.txt` included
- [ ] Artwork is original, CC0, or properly credited with EXIF stripped
- [ ] Screenshot or thumbnail preview attached in the PR description
