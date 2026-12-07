# Security Policy

## Scope & Threat Model

Fireplace Player is designed to run on a **trusted home LAN or private Tailscale tailnet** (no authentication is built into the local control page by design, so family members can switch fires instantly from any phone on the network).

- **Do not expose port 80 directly to the public internet.**
- To restrict the web UI strictly to your Tailscale network, set `FIREPLACE_BIND` to your Pi's Tailscale IP in `/etc/systemd/system/fireplace.service`.

## Reporting a Vulnerability

If you discover a security issue (for example, path traversal, command injection, or privilege escalation in `fireplace.py` or `install.sh`), please open a GitHub Security Advisory on this repository rather than posting an exploit publicly.
