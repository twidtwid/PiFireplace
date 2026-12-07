## Summary
Describe what this PR adds or fixes.

## Checklist
- [ ] Tested Python syntax (`python3 -m py_compile fireplace.py tools/render_styles.py`)
- [ ] If adding/modifying a fireplace video:
  - [ ] `ffprobe` confirms `1920x1080`, `30/1` fps, `has_b_frames=0`, `bt709`
  - [ ] Loop seam verified smooth (no visible jump or audio click)
  - [ ] Companion `.jpg` thumbnail and `.txt` display name included
  - [ ] Artwork is original / cleared and EXIF-stripped
- [ ] Preview screenshot attached (for UI or new fireplace styles)
