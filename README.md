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

Supply the confirmed installed version so the dashboard can compare it with new releases. The default mode checks the official GitHub changelog and public CurseForge listing every six hours and shows a notice when it finds the matching server ZIP. This mode needs no API key and never installs an update by itself.

**Try upgrade** requires a confirmed installed version. For keyless use, download the official server ZIP from the linked CurseForge page and upload it using the dashboard's Server pack section. Alternatively copy it, with its original filename, into `~/.local/share/atm10-manager/incoming/`. The manager checks the archive contents before stopping Minecraft. With a CurseForge API key it can download the ZIP directly and verify the published checksum. A manual request runs on the next manager tick and checks that Minecraft is healthy and empty before proceeding. Set `auto_update` to `true` in settings only if you want scheduled installation with an API key.

The default update window is 03:00–06:00 Europe/London. You can edit the window, watchdog setting, and custom paths to preserve in `~/.local/share/atm10-manager/settings.json`. The updater checks the 1.21.1 release line. Pack-managed configuration comes from the new archive unless configured for preservation.

## Dashboard and logs

Use **Create full backup** before major in-game changes. The manager checks free space, gracefully stops Minecraft, copies the complete server directory into `~/.local/share/atm10-manager/manual-backups/`, and starts Minecraft again if it was running. Watch the backup activity and completed path on the dashboard. Manual backups are retained independently of upgrade rollback snapshots and are not automatically deleted.

The installer prompts for a dashboard username and password on the first install or upgrade with authentication. Sign in on the dashboard page to access the controls and live console. Existing credentials continue to work. Sessions expire after eight hours or when the dashboard service restarts. The server stores only its salted password hash in `~/.local/share/atm10-manager/dashboard-auth.json`.

For Cloudflare Tunnel, set the dashboard's public hostname at the installer prompt or set `dashboard_public_host` in `~/.local/share/atm10-manager/settings.json` and restart `atm10-admin.service`. If `cloudflared` runs on the Minecraft host, route that hostname to `http://127.0.0.1:8766` and leave the HTTP Host Header override blank so the dashboard can verify the public hostname. Use HTTPS in your browser. The admin listener stays on loopback. The LAN dashboard uses plain HTTP, so use the HTTPS or SSH-tunnel URL when entering credentials.

Port 8765 is the main dashboard. Set dashboard_host to the LAN IP for direct access. Sign in to see the controls and live console.

The admin dashboard listens separately on loopback. Forward local port 8766 to `127.0.0.1:8766` and open <http://127.0.0.1:8766/>. Use **Start**, **Stop**, or enter a Minecraft console command without the leading slash, such as `list` or `say Server maintenance in 10 minutes`. **Live console** refreshes the latest Minecraft service journal entries every two seconds. Local users on the server can also reach this loopback interface, so use it on a server with trusted local accounts.

Cloudflare Tunnel can also point to the configured port 8765 listener. Preserve the public Host header and restart atm10-dashboard.service after changing dashboard_public_host.

For upgrades, download the latest installer and run it without a version argument to retain the recorded version. Use **Stop** and **Start** once to attach the console input to an already running server. The installer preserves a configured `dashboard_host` and migrates a legacy IPv4 bind from the previous launcher. Leave the read-only dashboard on loopback unless direct LAN access is wanted.

```sh
journalctl --user -u atm10.service -f
journalctl --user -u atm10-manager.service -n 50
```

## Development

Run `python3 build_installer.py` to regenerate the standalone installer and `python3 check_manager.py` to exercise the Minecraft status protocol and simulated backup and rollback flows.

This project is independent of CurseForge, Mojang, and the ATM team.


## Server statistics

The authenticated dashboard shows unique players, total joins, and last join times
from the last 24 hours of retained Minecraft journal entries. While Minecraft
responds, the manager asks Spark for TPS/MSPT roughly every 15 minutes without
starting a profiler. Set `statistics_sample_minutes` in settings to adjust the
interval (1 to 60), or use 0 to disable scheduled samples. **Sample now** requests
the same lightweight snapshot. **Run 2-minute Spark profile** is manual only;
refresh the statistics page to see Spark links after the upload finishes.
History depends on retained journal output, and diagnostics require server-side Spark.


## Manager releases

The **Manager updates** panel checks published manager releases about every 15
minutes. Automatic installation is off until enabled in the dashboard. The
manager only accepts stable releases tagged `manager-vX.Y.Z` with a Python
source asset named `atm10-manager.py`, an SHA-256 digest supplied by GitHub,
and a matching `MANAGER_VERSION` in the source. Publish an asset from the
tested commit; draft releases, prereleases and pushes alone do not deploy it.
The server keeps `manager.py.previous`, restarts the two web services only, and
gives both dashboards up to 30 seconds per attempt to answer HTTP. It retries
once, then restores only the previous manager source if both attempts fail.
Unsuccessful versions are not automatically retried; use the dashboard to retry.

### Upload cleanup

After a verified pack upgrade and on a daily maintenance check, the manager
recursively scans its incoming directory for versioned server-pack ZIPs at or
below the installed version and abandoned manager upload chunks older than
seven days. It does not follow symlinks, delete unrelated files or directories,
or touch backups. Newer complete ZIPs are retained for installation or retry.

### Crash reports

The authenticated dashboard lists local Minecraft crash reports, journal
entries around a selected crash, recent possible service failures, and the
latest console output. Journal history depends on systemd retention.

The interactive installer optionally accepts an existing OpenAI API key without
echoing it. It saves it as `openai.key` in the manager data directory with
owner-only permissions. Leave it blank to hide AI Analysis; the local crash
page still works. For analysis, review or edit the excerpt (automatic redaction
is best-effort), then explicitly submit it. The manager sends only that excerpt
to OpenAI, using the Responses API with storage disabled; normal API charges
and applicable provider data handling still apply.

### ATM10 and ATM11 profiles

Manager 1.1.0 adds an optional independent ATM11 installation at
`~/serverfiles-atm11`. The existing `~/serverfiles` remains ATM10 by default,
and installing the manager does not select ATM11. Both profiles share the
same systemd Minecraft service and port, so only the selected one can run.
The profile switch requires any running server to be healthy and empty.
The new installation is staged before stopping ATM10; if the target fails
to start, the manager attempts to restore the previous selection.

1. Install Java 25 **alongside** ATM10's current Java runtime; leave the
   system default unchanged. The manager checks `/usr/lib/jvm` and PATH,
   or use the optional `atm11_java` setting for an explicit executable.
2. Download a clean ATM11 server pack from the ATM11 CurseForge project
   and upload its `ServerFiles-<version>.zip` in **Server profiles**. The
   filename alone cannot prove the pack identity; don't upload an ATM10 ZIP
   here.
3. When the server is empty, accept the Minecraft EULA for the new install
   and click **Switch to ATM11**. Refresh the dashboard for progress. ATM11
   creates a separate world. Repeat with **Switch to ATM10** to return.

The ATM11 world, version state, uploaded ZIPs, and backups are separate.
ATM11 upgrades are manual, using a newer uploaded ATM11 ZIP or the configured
CurseForge API key. The journal is shared by both profiles. Existing ATM10
auto-update settings still apply to ATM10 only.

### Fresh installation from a server ZIP

On a machine without either server profile, run `bash install-atm10-manager.sh`
interactively as the Minecraft service user (no version argument). Choose
ATM10 or ATM11, provide the path to the corresponding official server ZIP
already on the machine, and accept the Minecraft EULA. The installer checks
for Java 21 (ATM10) or Java 25 (ATM11) and records that executable for the
selected profile without changing the system default. It keeps the original
ZIP and starts the selected server as a fresh world. ATM11-only installs do
not require an ATM10 directory.

Existing installs bypass these prompts and retain their selected profile,
worlds and configured settings. A ZIP filename does not identify its pack:
download the server files from the matching official CurseForge project.
