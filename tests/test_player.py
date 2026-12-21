import threading
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest


@pytest.fixture
def pipeline(app, tmp_path):
    """Let the real player wire its callbacks, then drive them synchronously."""
    video = tmp_path / "videos" / "realistic.mp4"
    video.touch()
    app.clear_fb_black = Mock()
    app.HAS_GST = True
    app.Gst = Mock(SECOND=1_000_000_000, MSECOND=1_000_000)
    app.Gst.Buffer.new_wrapped.side_effect = lambda data: SimpleNamespace(data=data)
    app.find_drm_output = Mock(return_value=("card1", "HDMI-A-2", 42))
    app.find_audio_devices = Mock(return_value=["hdmi", "headphones"])
    app.threading = SimpleNamespace(
        Event=threading.Event, Thread=Mock(), current_thread=threading.current_thread
    )
    app.demux_mp4_to_ram = Mock(
        return_value={
            "path": str(video),
            "width": 1920,
            "height": 1080,
            "v_fps_num": 30,
            "v_fps_den": 1,
            "has_b_frames": False,
            "frame_dur": 33_333_333,
            "v_loop_dur": 66_666_666,
            "v_pkts": [(b"A", 33_333_333, 0, 0), (b"B", 33_333_333, 33_333_333, 33_333_333)],
            "a_caps": "audio/mpeg",
            "a_pkts": [(b"x", 10), (b"y", 12)],
        }
    )
    pipe = app.Gst.parse_launch.return_value
    elements = {name: Mock() for name in ("vsrc", "vsink", "asrc", "vol")}
    pipe.get_by_name.side_effect = elements.__getitem__
    pipe.get_state.return_value = (app.Gst.StateChangeReturn.SUCCESS, app.Gst.State.PLAYING, None)
    pad = elements["vsink"].get_static_pad.return_value
    pad.get_current_caps.return_value.to_string.return_value = "video/x-raw(memory:DMABuf)"
    return pipe


def pull_buffers(source, count):
    event, callback = source.connect.call_args.args
    assert event == "need-data"
    for _ in range(count):
        callback(source, 0)
    assert [c.args[0] for c in source.emit.call_args_list] == ["push-buffer"] * count
    return [c.args[1] for c in source.emit.call_args_list]


def test_video_and_audio_timestamps_continue_across_loops(app, pipeline):
    app.player.apply(app.DEFAULT_STATE)
    video = pull_buffers(pipeline.get_by_name("vsrc"), 5)
    audio = pull_buffers(pipeline.get_by_name("asrc"), 3)

    assert [buf.data for buf in video] == [b"A", b"B", b"A", b"B", b"A"]
    assert [(buf.pts, buf.dts) for buf in video] == [(i * 33_333_333,) * 2 for i in range(5)]
    assert [(buf.data, buf.pts) for buf in audio] == [(b"x", 0), (b"y", 10), (b"x", 22)]
    health = app.player.health()
    assert health["loops"] == 2
    assert health["hw_zero_copy"] is True


def test_live_audio_changes_do_not_restart_video(app, pipeline):
    app.player.apply(app.DEFAULT_STATE)
    volume = pipeline.get_by_name("vol")
    volume.set_property.reset_mock()
    app.player.apply({**app.DEFAULT_STATE, "sound": False, "volume": 100})

    assert volume.set_property.call_args_list == [call("mute", True), call("volume", 1.15)]
    app.demux_mp4_to_ram.assert_called_once()
    app.Gst.parse_launch.assert_called_once()


def test_disconnected_display_skips_pipeline_creation(app, pipeline):
    app.find_drm_output.return_value = (None, None, None)
    app.player.apply(app.DEFAULT_STATE)

    assert app.player.health()["status"] == "no_display"
    app.Gst.parse_launch.assert_not_called()


def test_audio_start_failure_retries_video_only(app, pipeline):
    pipeline.set_state.side_effect = [
        app.Gst.StateChangeReturn.FAILURE,  # first start
        app.Gst.StateChangeReturn.SUCCESS,  # release failed pipeline
        app.Gst.StateChangeReturn.SUCCESS,  # second start
    ]
    app.player.apply(app.DEFAULT_STATE)

    first, retry = app.Gst.parse_launch.call_args_list
    assert "alsasink" in first.args[0]
    assert "alsasink" not in retry.args[0]
    assert "connector-id=42" in retry.args[0]
    assert app.player.alive()
    assert app.player.health()["audio"] == "none"


def test_bus_error_shuts_down_from_watcher_thread(app, pipeline):
    app.player.apply(app.DEFAULT_STATE)
    error = Mock(type=app.Gst.MessageType.ERROR)
    error.parse_error.return_value = (SimpleNamespace(message="decoder failed"), "")
    pipeline.get_bus.return_value.timed_pop.side_effect = [error]

    # Run the captured watcher on this thread so a self-join raises just as it would on the Pi.
    watch_bus = app.threading.Thread.call_args.kwargs["target"]
    app.player._bus_thread = threading.current_thread()
    watch_bus()

    assert app.player.health()["status"] == "error"
    assert app.player.last_error == "decoder failed"
    pipeline.set_state.assert_called_with(app.Gst.State.NULL)
    assert app.player.pipe is None


def test_power_off_waits_for_watcher_and_ends_feed(app, pipeline):
    app.player.apply(app.DEFAULT_STATE)
    source = pipeline.get_by_name("vsrc")
    callback = source.connect.call_args.args[1]
    watcher = app.threading.Thread.return_value
    app.player.apply({**app.DEFAULT_STATE, "power": False})
    callback(source, 0)

    watcher.join.assert_called_once()
    source.emit.assert_called_once_with("end-of-stream")
    assert app.player.status == "off"
