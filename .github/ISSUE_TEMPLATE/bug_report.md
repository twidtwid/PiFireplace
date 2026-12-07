---
name: Bug Report
about: Report a playback, performance, or UI issue
title: "[Bug] "
labels: bug
---

**Hardware & OS**
- Pi model (e.g. Raspberry Pi 4B 4GB / 8GB):
- OS version (`cat /etc/os-release`):

**What happened?**
Describe the issue.

**Health telemetry & logs**
Please paste the output of:
```bash
curl -s http://fireplace/api/health
journalctl -u fireplace -n 40 --no-pager
```
