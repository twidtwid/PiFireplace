# Changelog

## v1.0.0 (unreleased)

PiFireplace plays 25 bundled 1080p scenes on a Raspberry Pi 4B. The web remote controls playback, sound, scheduling, and optional HDMI-CEC power commands.

### Added

- Hardware-independent pytest coverage for loop timing, audio fallback, display detection, state, scheduling, HTTP requests, and SD-card preparation.
- GitHub Actions checks on Linux and macOS. CI skips the bundled media and source artwork.
- Shallow clone instructions for installation, a smaller checkout for development, and guidance for publishing future media archives.

### Fixed

- The GStreamer bus watcher can shut down a failed pipeline without trying to join its own thread.
- Display detection, framebuffer setup, page loading, and SD-card preparation close files after use.
- The installation instructions now invoke Bash directly, so the script needs no executable bit.

### Changed

- Removed unused renderer calculations. The bundled videos, thumbnails, and soundtracks are unchanged.
