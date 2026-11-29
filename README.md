# ATM10 Server Manager

An independent Ubuntu utility for self-hosted All the Mods 10 servers. It manages an existing installation at `~/serverfiles` using systemd user services.

- Starts Minecraft on boot and retries after crashes.
- Checks the Minecraft status endpoint and attempts graceful recovery when replies stop.
- Uses the authenticated CurseForge REST API to find the official server pack associated with an ATM10 release (project 925200).
- In a maintenance window, waits for an empty server, verifies the pack archive, preserves the world and server settings, and rolls back failed startups.
- Keeps the two most recent pre-update snapshots and serves a loopback-only status dashboard.

## Install

Requirements include Ubuntu with systemd, Python 3, Java 21, and an existing ATM10 server with `run.sh`. The account needs permission to enable systemd user lingering. Stop any manually running Minecraft process before installation.

```sh
bash install-atm10-manager.sh <installed-ATM10-version>
```

Supply the confirmed installed version or omit it to leave updates disabled. Enter the CurseForge API key at the hidden prompt. The installer stores it only on the server in a private file. Keep that file out of Git.

The default update window is 03:00–06:00 Europe/London. You can edit the window, watchdog setting, and custom paths to preserve in `~/.local/share/atm10-manager/settings.json`. The updater checks the 1.21.1 release line. Pack-managed configuration comes from the new archive unless configured for preservation.

## Dashboard and logs

Forward local port 8765 over SSH to `127.0.0.1:8765` on the server, then visit <http://127.0.0.1:8765/>. The dashboard is read-only.

The admin dashboard listens separately on loopback. Forward local port 8766 to `127.0.0.1:8766` and open <http://127.0.0.1:8766/>. Use **Start**, **Stop**, or enter a Minecraft console command without the leading slash, such as `list` or `say Server maintenance in 10 minutes`. **Live console** refreshes the latest Minecraft service journal entries every two seconds. Local users on the server can also reach this loopback interface, so use it on a server with trusted local accounts.

To show controls on the main dashboard on a trusted LAN, set `dashboard_host` to the server's LAN IPv4 address and `dashboard_admin_client` to the managing PC's LAN IPv4 address in `~/.local/share/atm10-manager/settings.json`. Restart `atm10-dashboard.service` with `systemctl --user restart atm10-dashboard.service`, then open the dashboard using the server IP and port 8765. The service checks the direct connection's source IP and only enables controls for that client. Keep this behind your LAN firewall. This option uses plain HTTP and assumes the client IP is reserved for your PC. For remote access use the SSH tunnel.

For upgrades, download the latest installer and run it without a version argument to retain the recorded version. Use **Stop** and **Start** once to attach the console input to an already running server. The installer preserves a configured `dashboard_host` and migrates a legacy IPv4 bind from the previous launcher. Leave the read-only dashboard on loopback unless direct LAN access is wanted.

```sh
journalctl --user -u atm10.service -f
journalctl --user -u atm10-manager.service -n 50
```

## Development

Run `python3 build_installer.py` to regenerate the standalone installer and `python3 check_manager.py` to exercise the Minecraft status protocol and simulated backup and rollback flows.

This project is independent of CurseForge, Mojang, and the ATM team.
