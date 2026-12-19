# Docker Deployment with `playit.gg`

This guide explains how to run VoxelPod together with `playit.gg` in Docker so players can join your Minecraft servers without router port forwarding.

In [`docs/examples/docker-compose.playit.yml`](examples/docker-compose.playit.yml), VoxelPod binds Minecraft ports to `127.0.0.1` only, `playit-agent` runs with `network_mode: host` to forward traffic to `127.0.0.1:<server-port>`, and both `socket-proxy` and RCON remain isolated inside Docker.

---

## Prerequisites

- Linux host
- Docker Engine `24+` and Docker Compose v2
- A `playit.gg` account with an agent `SECRET_KEY`

---

## Option A: Quick Installer

Run the installer with `--playit`:

```bash
curl -fsSLO https://raw.githubusercontent.com/iiTzBambusel/voxelpod/v0.2.2/scripts/install.sh && bash install.sh --playit
```

The script asks for your `PLAYIT_SECRET_KEY` without echoing it to the terminal, stores it in `.env` with `chmod 600`, starts VoxelPod and `playit-agent`, and prints your dashboard URL and setup token.

---

## Option B: Manual Docker Compose

### 1. Create folders and save your `playit.gg` key in `.env`

Create `./voxelpod/data` and `./voxelpod/secrets`, then store your agent `SECRET_KEY` in `.env`:

```bash
mkdir -p voxelpod/data voxelpod/secrets && chmod 700 voxelpod/secrets && cd voxelpod
echo "PLAYIT_SECRET_KEY=your-agent-secret-key" > .env
chmod 600 .env
```

If you deploy via Portainer or Dockge, add `PLAYIT_SECRET_KEY` under **Environment variables** instead of creating a `.env` file.

### 2. Download the Compose file and start the stack

```bash
curl -fsSL https://raw.githubusercontent.com/iiTzBambusel/voxelpod/v0.2.2/docs/examples/docker-compose.playit.yml -o docker-compose.yml
docker compose up -d
docker compose logs voxelpod 2>&1 | grep "One-Time Setup Token"
```

---

## Connect Your First Minecraft Server

1. Open `http://<server-ip>:8000` in your browser and complete the initial setup with the setup token.
2. Click **Create Server**, choose Vanilla or Paper, accept the Minecraft EULA, and start the server.
3. Check the port shown for your server in VoxelPod (for example `25565`).
4. In your `playit.gg` dashboard, add a **Minecraft Java** tunnel with:
   - **Local Address:** `127.0.0.1`
   - **Local Port:** the port shown in VoxelPod (for example `25565`)
5. Join the server in Minecraft using the public `*.playit.gg` address shown in your `playit.gg` dashboard.

---

## Upgrades & Backups

### Upgrading VoxelPod and `playit.gg`

From your VoxelPod directory (`cd voxelpod`), update VoxelPod without interrupting active player connections:

```bash
# If your .env pins VOXELPOD_VERSION, update it first (replace <version> with e.g. 0.2.3 or latest):
sed -i 's/^VOXELPOD_VERSION=.*/VOXELPOD_VERSION=<version>/' .env
docker compose pull voxelpod
docker compose up -d
```

- **Running without `VOXELPOD_VERSION` in `.env`?** Add `VOXELPOD_VERSION=<version>` to `.env`, update the default in `docker-compose.yml`, or run with `VOXELPOD_VERSION=<version> docker compose up -d`. If you already use `VOXELPOD_VERSION=latest`, skip the `sed` command.
- **Update the full stack (`voxelpod`, `playit-agent`, and `socket-proxy`):**
  ```bash
  docker compose pull
  docker compose up -d
  ```
  Updating `playit-agent` briefly disconnects players currently connected through the `playit.gg` tunnel; updating only `voxelpod` (commands above) keeps both Minecraft servers and the tunnel online uninterrupted.
- **Compose file changes:** Check [`CHANGELOG.md`](../CHANGELOG.md) before upgrading. If [`docs/examples/docker-compose.playit.yml`](examples/docker-compose.playit.yml) changed in a release (for example, `cap_add: [CHOWN]` or log rotation settings), re-download it without overwriting `.env` (which holds your `PLAYIT_SECRET_KEY`), `./data`, or `./secrets`:
  ```bash
  curl -fsSL https://raw.githubusercontent.com/iiTzBambusel/voxelpod/v<version>/docs/examples/docker-compose.playit.yml -o docker-compose.yml
  ```
- **Portainer / Dockge:** Update `VOXELPOD_VERSION` under **Environment variables** (or update the stack YAML) and redeploy with image re-pull enabled.
- Database migrations run automatically on startup. You can also copy the exact commands for the latest release in **Settings → System Status & Updates**.

### Backing up VoxelPod

- **Minecraft worlds:** Use VoxelPod's built-in `.tar.zst` backup profiles and schedules (stored under `data/backups/`).
- **Control plane, master key & tunnel config:** Back up `data/app/voxelpod.db` (recommended before major upgrades), keep a separate backup of `secrets/master.key`, and keep a secure copy of `.env` (containing `PLAYIT_SECRET_KEY`).

---

## Troubleshooting

### Agent shows offline (`control session expired; reconnecting reason=SessionNotSetup`)

Because `playit-agent` runs with `network_mode: host`, hosts that have an IPv6 interface enabled without a working global IPv6 route can get stuck in an IPv6 reconnect loop on UDP port `5525`.

1. Open the agent settings in your `playit.gg` web dashboard.
2. Switch the IP setting from **Allow IPv6** to **Only IPv4**.
3. Restart the agent container:

```bash
docker compose restart playit-agent
```

### Running alongside another `playit-agent` container

Do not share the same `PLAYIT_SECRET_KEY` across two running `playit-agent` containers — they will kick each other out of the control session (`SessionNotSetup`). Either create a dedicated agent in the `playit.gg` dashboard for VoxelPod, or remove the `playit-agent` service from `docker-compose.yml` and point a tunnel on your existing host-networked agent to `127.0.0.1:<server_port>`.

---

## Securing the Web Dashboard

Keep the dashboard on your local network or VPN. If you expose it over the internet, place a TLS reverse proxy such as [Caddy](reverse-proxy.md#caddy) in front of VoxelPod and set `VOXELPOD_TRUSTED_PROXIES` and `VOXELPOD_PUBLIC_URL`.
