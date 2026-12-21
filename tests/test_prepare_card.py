import pytest

import prepare_card


def test_rejects_non_boot_directory_before_copying(tmp_path):
    with pytest.raises(SystemExit, match="no cmdline.txt"):
        prepare_card.main(tmp_path)
    assert not (tmp_path / "fireplace-player").exists()


@pytest.mark.parametrize(
    ("filename", "original", "hook"),
    [
        (
            "user-data",
            "#cloud-config\nruncmd:\n  - echo ready\n",
            '  - [bash, -c, "bash /boot/firmware/fireplace-player/firstboot.sh now"]',
        ),
        (
            "firstrun.sh",
            "#!/bin/bash\nrm -f /boot/firstrun.sh\n",
            "bash /boot/firmware/fireplace-player/firstboot.sh || bash /boot/fireplace-player/firstboot.sh",
        ),
    ],
)
def test_card_setup_inserts_hook_once_before_existing_commands(
    tmp_path, monkeypatch, filename, original, hook
):
    source = tmp_path / "source"
    (source / "videos").mkdir(parents=True)
    (source / "videos" / "classic.mp4").write_bytes(b"loop")
    monkeypatch.setattr(prepare_card, "HERE", str(source))
    boot = tmp_path / "boot"
    boot.mkdir()
    (boot / "cmdline.txt").touch()
    config = boot / filename
    config.write_text(original)

    prepare_card.main(boot)
    prepare_card.main(boot)

    prefix, command = original.rsplit("\n", 2)[:2]
    assert config.read_text() == f"{prefix}\n{hook}\n{command}\n"
    assert (boot / "fireplace-player/videos/classic.mp4").read_bytes() == b"loop"
