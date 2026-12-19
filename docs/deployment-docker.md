# Docker & Container Platforms Deployment Guide

This guide covers deploying VoxelPod with Docker Compose and running it on Podman, Portainer, Unraid, and TrueNAS SCALE.

If you want to publish your Minecraft servers through `playit.gg` without opening router ports, follow the dedicated [Docker with `playit.gg` Guide](deployment-playit.md).

---

## Prerequisites

- Linux host
- Docker Engine `24+` and Docker Compose v2

---

## Option A: Quick Installer

Run the installer and press Enter once to confirm the detected defaults:

```bash
curl -fsSLO https://raw.githubusercontent.com/iiTzBambusel/voxelpod/v0.2.2/scripts/install.sh && bash install.sh
```

The installer creates `./voxelpod/data` and `./voxelpod/secrets`, detects your user and Docker group IDs, starts VoxelPod, and prints your setup token. Pass `--yes` to skip the prompt or `--custom` to change the directory, port, or data path.

---

## Option B: Docker Compose

Create `./data` and `./secrets`, download [`docker-compose.yml`](../docker-compose.yml), and start VoxelPod:

```bash
mkdir -p voxelpod/data voxelpod/secrets && chmod 700 voxelpod/secrets && cd voxelpod
curl -fsSLO https://raw.githubusercontent.com/iiTzBambusel/voxelpod/v0.2.2/docker-compose.yml
docker compose up -d
docker compose logs voxelpod 2>&1 | grep "One-Time Setup Token"
```

On first startup, VoxelPod creates `data/app/`, `data/servers/`, `data/backups/`, and `data/imports/`, generates a 256-bit master encryption key at `secrets/master.key`, and prints a **One-Time Setup Token** in the logs.

Open `http://<server-ip>:8000` in your browser to create your admin account. When you create a Minecraft server in the dashboard, VoxelPod automatically assigns a free port starting at `25565`.

> If `docker compose logs socket-proxy` reports `permission denied` on `/var/run/docker.sock`, check `stat -c '%g' /var/run/docker.sock` and set `DOCKER_GID=<gid>` in a `.env` file.

---

## Upgrades & Backups

### Upgrading VoxelPod

From your VoxelPod directory (`cd voxelpod`), update the pinned version in `.env` (if present), pull the new image, and recreate the container:

```bash
# If your .env pins VOXELPOD_VERSION, update it first (replace <version> with e.g. 0.2.3 or latest):
sed -i 's/^VOXELPOD_VERSION=.*/VOXELPOD_VERSION=<version>/' .env
docker compose pull voxelpod
docker compose up -d
```

- **Running without a `.env` file?** Update the `VOXELPOD_VERSION` default in `docker-compose.yml` or run with `VOXELPOD_VERSION=<version> docker compose up -d`. If you already use `VOXELPOD_VERSION=latest`, skip the `sed` command.
- **Update `socket-proxy` too:** Run `docker compose pull && docker compose up -d` instead of pulling only `voxelpod`.
- **Compose file changes:** Check [`CHANGELOG.md`](../CHANGELOG.md) before upgrading. If [`docker-compose.yml`](../docker-compose.yml) changed in a release (for example, new logging or `socket-proxy` settings), re-download it for the target tag without touching `./data`, `./secrets`, or `.env`:
  ```bash
  curl -fsSL https://raw.githubusercontent.com/iiTzBambusel/voxelpod/v<version>/docker-compose.yml -o docker-compose.yml
  ```
- **Portainer / Dockge / stack UIs:** Update `VOXELPOD_VERSION` under **Environment variables** (or update the stack YAML) and redeploy with image re-pull enabled.
- **Zero-downtime for Minecraft servers:** Database migrations run automatically on startup, and running Minecraft sibling containers keep running uninterrupted while VoxelPod restarts. You can also check for updates and copy the exact commands for the latest release in **Settings → System Status & Updates**.

### Backing up VoxelPod

- **Minecraft worlds:** Use VoxelPod's built-in `.tar.zst` backup profiles and schedules (stored under `data/backups/`).
- **Control plane & master key:** Back up `data/app/voxelpod.db` (recommended before major upgrades), keep a separate backup of `secrets/master.key`, and save `.env` if you customized it.

---

## Other Container Platforms

### Podman

- Point the `socket-proxy` mount to `/run/podman/podman.sock:/var/run/docker.sock:ro` (rootful) or `${XDG_RUNTIME_DIR}/podman/podman.sock:/var/run/docker.sock:ro` (rootless).
- On SELinux hosts, append `:Z` to bind mounts (`./data:/data:Z`) and set `security_opt: [label=disable]` on `socket-proxy` if needed.

### Portainer

- Paste `docker-compose.yml` into **Stacks → Add stack**, set `VOXELPOD_HOST_DATA_DIR` and `VOXELPOD_SECRETS_DIR` to absolute host directories owned by `VOXELPOD_UID:VOXELPOD_GID` (or use Docker named volumes), and deploy.
- Set `DOCKER_GID` under **Environment variables** only if your host's Docker group ID differs from `986`.

### Unraid

- Install the **Compose Manager** plugin and create a stack from `docker-compose.yml`.
- Set `VOXELPOD_HOST_DATA_DIR` and `VOXELPOD_SECRETS_DIR` to dedicated appdata folders owned by `VOXELPOD_UID:VOXELPOD_GID` and check `stat -c '%g' /var/run/docker.sock` for `DOCKER_GID`.

### TrueNAS SCALE

- Create a stack under **Apps → Custom App (YAML / Docker Compose)** using `docker-compose.yml`.
- Set `VOXELPOD_HOST_DATA_DIR` and `VOXELPOD_SECRETS_DIR` to dedicated dataset paths with POSIX permissions matching `VOXELPOD_UID:VOXELPOD_GID`.
