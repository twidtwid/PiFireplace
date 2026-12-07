#!/usr/bin/env python3
"""Put the fireplace player on a freshly flashed Raspberry Pi OS card so it
installs itself on first boot.

Flash the card with Raspberry Pi Imager first (Pi OS Lite 64-bit, with your
Wi-Fi, user, hostname set in its customisation step), re-insert it, then:

    python3 prepare_card.py /Volumes/bootfs

Handles both kinds of Imager customisation: cloud-init (user-data, Trixie
and later) and firstrun.sh (Bookworm).
"""
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ["fireplace.py", "index.html", "og-card.jpg", "apple-touch-icon.png", "install.sh", "firstboot.sh", "README.md"]


def main(boot):
    if not os.path.exists(os.path.join(boot, "cmdline.txt")):
        sys.exit(f"{boot} doesn't look like a Pi boot partition (no cmdline.txt)")
    dest = os.path.join(boot, "fireplace-player")
    os.makedirs(os.path.join(dest, "videos"), exist_ok=True)
    for f in FILES:
        if os.path.exists(os.path.join(HERE, f)):
            shutil.copyfile(os.path.join(HERE, f), os.path.join(dest, f))
    for f in os.listdir(os.path.join(HERE, "videos")):
        shutil.copyfile(os.path.join(HERE, "videos", f), os.path.join(dest, "videos", f))
    print("copied player to", dest)

    hook_now = "bash /boot/firmware/fireplace-player/firstboot.sh now"
    user_data = os.path.join(boot, "user-data")
    firstrun = os.path.join(boot, "firstrun.sh")
    if os.path.exists(user_data):
        s = open(user_data).read()
        if "fireplace-player" not in s:
            m = re.search(r"^runcmd:[ \t]*\n([ \t]*)(-?)", s, re.M)
            if m:
                indent = m.group(1) if m.group(2) else "  "
                at = m.start(1)
                s = s[:at] + f'{indent}- [bash, -c, "{hook_now}"]\n' + s[at:]
            else:
                s = s.rstrip("\n") + f'\n\nruncmd:\n  - [bash, -c, "{hook_now}"]\n'
            open(user_data, "w").write(s)
        print("hooked into cloud-init user-data")
    elif os.path.exists(firstrun):
        s = open(firstrun).read()
        if "fireplace-player" not in s:
            # firstrun.sh runs early (before Wi-Fi), so only register the service here;
            # it runs after the reboot that firstrun.sh triggers.
            line = "bash /boot/firmware/fireplace-player/firstboot.sh || " \
                   "bash /boot/fireplace-player/firstboot.sh\n"
            m = re.search(r"^rm -f /boot.*firstrun\.sh", s, re.M)
            at = m.start() if m else len(s)
            s = s[:at] + line + s[at:]
            open(firstrun, "w").write(s)
        print("hooked into firstrun.sh")
    else:
        sys.exit("No Imager customisation found (user-data or firstrun.sh). Re-flash with "
                 "Raspberry Pi Imager and fill in the Wi-Fi/user settings, then run this again.")
    print("Done. Eject the card, put it in the Pi, and plug the Pi into the TV.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/Volumes/bootfs")
