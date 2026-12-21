from datetime import time
from io import BytesIO
from os import utime
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize(
    ("on", "off", "now", "active"),
    [
        ("17:00", "23:30", "17:00", True),
        ("17:00", "23:30", "23:30", False),
        ("18:00", "01:00", "23:59", True),
        ("18:00", "01:00", "00:00", True),
        ("18:00", "01:00", "01:00", False),
        ("18:00", "01:00", "12:00", False),
        ("10:00", "10:00", "12:00", True),
    ],
)
def test_schedule_window(app, on, off, now, active):
    assert app.in_window(time.fromisoformat(now), on, off) is active


@pytest.mark.parametrize(("volume", "expected"), [(-1, 0), (38, 38), (101, 100)])
def test_state_patch_preserves_schedule_and_clamps_volume(app, volume, expected):
    app.save_state({"style": "embers", "schedule": {"on": "19:30"}})
    app.player.apply = Mock()
    app.set_state({"volume": volume, "schedule": {"enabled": True, "unknown": 1}})

    saved = app.load_state()
    assert saved["style"] == "embers"
    assert saved["volume"] == expected
    assert saved["schedule"] == {"enabled": True, "on": "19:30", "off": "23:30"}
    app.player.apply.assert_called_once_with(saved)


def test_corrupt_state_recovers_independent_defaults(app, tmp_path):
    (tmp_path / "state.json").write_text('{"schedule":')
    first = app.load_state()
    first["schedule"]["enabled"] = True
    assert app.load_state()["schedule"]["enabled"] is False


def test_catalog_orders_builtins_then_custom_titles_and_ignores_partial_files(app, tmp_path):
    videos = tmp_path / "videos"
    for stem in ("classic", "realistic", "zoo", "my-fire", ".new.part"):
        (videos / f"{stem}.mp4").touch()
    (videos / "zoo.txt").write_text("Aquarium\nignored\n")
    (videos / "zoo.jpg").touch()

    catalog = app.list_videos()
    assert [v["id"] for v in catalog] == ["realistic", "classic", "zoo", "my-fire"]
    assert [v["builtin"] for v in catalog] == [True, True, False, False]
    assert catalog[2]["name"] == "Aquarium" and catalog[2]["thumb"]
    assert catalog[3]["name"] == "My Fire" and not catalog[3]["thumb"]


def test_drm_uses_connected_port_and_its_connector_id(app, tmp_path):
    first = tmp_path / "card1-HDMI-A-1"
    second = tmp_path / "card1-HDMI-A-2"
    first.mkdir()
    second.mkdir()
    (first / "status").write_text("disconnected\n")
    (second / "status").write_text("connected\n")
    (second / "connector_id").write_text("42\n")
    app.glob = Mock()
    app.glob.glob.return_value = [str(d / "status") for d in (first, second)]
    assert app.find_drm_output() == ("card1", "HDMI-A-2", 42)


def test_framebuffer_clear_uses_display_dimensions_and_pixel_depth(app, tmp_path):
    device = tmp_path / "fb0"
    device.write_bytes(b"old frame")
    (tmp_path / "virtual_size").write_text("4,3\n")
    (tmp_path / "bits_per_pixel").write_text("16\n")
    app.Path = {"/dev/fb0": device, "/sys/class/graphics/fb0": tmp_path}.__getitem__
    app.clear_fb_black()
    assert device.read_bytes() == bytes(4 * 3 * 2)


def test_audio_follows_second_hdmi_and_keeps_headphones(app):
    app.subprocess.run = Mock()
    app.subprocess.run.return_value.stdout = (
        "hdmi:CARD=vc4hdmi0,DEV=0\nhdmi:CARD=vc4hdmi1,DEV=0\nplughw:CARD=Headphones,DEV=0"
    )
    assert app.find_audio_devices("HDMI-A-2") == [
        "hdmi:CARD=vc4hdmi1,DEV=0",
        "plughw:CARD=Headphones,DEV=0",
    ]


def test_audio_override_skips_device_probe(app, monkeypatch):
    monkeypatch.setenv("FIREPLACE_AUDIO_DEVICE", "custom")
    assert app.find_audio_devices() == ["custom"]
    app.subprocess.run.assert_not_called()


@pytest.mark.parametrize(("power", "command"), [(True, "--image-view-on"), (False, "--standby")])
def test_cec_sends_tv_power_command(app, power, command):
    app.shutil = Mock()
    app.subprocess.run = Mock()
    app.cec(power)
    assert app.subprocess.run.call_args.args[0] == ["cec-ctl", "-d0", "--to", "0", command]


def request(app, method, path):
    """Exercise the standard HTTP handler with in-memory streams instead of a socket."""
    client = Mock()
    client.makefile.return_value = BytesIO(
        f"{method} {path} HTTP/1.0\r\nHost: fireplace.local\r\n\r\n".encode()
    )
    response = BytesIO()
    client.sendall.side_effect = response.write
    app.Handler(client, ("localhost", 0), None)
    headers, _, body = response.getvalue().partition(b"\r\n\r\n")
    return headers.split(b"\r\n"), body


def test_control_page_reloads_when_modified(app, tmp_path):
    app.HERE = str(tmp_path)
    page = tmp_path / "index.html"
    page.write_text("old")
    assert app.load_page() == "old"
    page.write_text("new")
    modified = page.stat().st_mtime + 10
    utime(page, (modified, modified))
    assert app.load_page() == "new"


@pytest.mark.parametrize("path", ["/", "/og-card.jpg", "/apple-touch-icon.png"])
def test_head_reports_get_length_without_sending_body(app, tmp_path, path):
    app.HERE = str(tmp_path)
    (tmp_path / "index.html").write_text("<p>{{ORIGIN}}</p>")
    (tmp_path / "og-card.jpg").write_bytes(b"card")
    (tmp_path / "apple-touch-icon.png").write_bytes(b"icon")

    get_headers, body = request(app, "GET", path)
    head_headers, head_body = request(app, "HEAD", path)
    assert b"200 OK" in get_headers[0] and b"200 OK" in head_headers[0]
    assert body and head_body == b""
    length = f"Content-Length: {len(body)}".encode()
    assert length in get_headers and length in head_headers
