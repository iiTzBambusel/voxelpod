# Native Linux Deployment Guide

In native Linux mode, VoxelPod runs directly on the host as a `systemd` service while `wollomatic/socket-proxy` and all `itzg/minecraft-server` instances continue to run as isolated Docker containers.

The socket proxy binds strictly to `127.0.0.1:2375` so only local host processes can reach it.

---

## Prerequisites

- Linux host with `systemd`
- Python `3.12+` (`python3`, `pip`)
- Node.js `24` (`node`, `npm`) for building the frontend
- Docker Engine and Docker Compose v2

---

## 1. Create the `voxelpod` User and Directories

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin voxelpod
sudo mkdir -p /srv/voxelpod /etc/voxelpod /opt/voxelpod
sudo chown -R voxelpod:voxelpod /srv/voxelpod
sudo chmod 750 /etc/voxelpod
```

Note the numeric UID and GID for Step 4:

```bash
id -u voxelpod
id -g voxelpod
```

---

## 2. Install VoxelPod to `/opt/voxelpod`

```bash
sudo git clone https://github.com/iiTzBambusel/voxelpod.git /opt/voxelpod
cd /opt/voxelpod
sudo git checkout v0.2.5
```

Install the backend dependencies and build the static frontend:

```bash
sudo python3 -m pip install --no-cache-dir -r /opt/voxelpod/backend/requirements.txt
sudo npm --prefix /opt/voxelpod/frontend ci
sudo npm --prefix /opt/voxelpod/frontend run build
```

---

## 3. Start `wollomatic/socket-proxy` on `127.0.0.1:2375`

Check your host Docker socket GID:

```bash
stat -c '%g' /var/run/docker.sock
```

Copy [`docs/examples/docker-compose.socket-proxy-native.yml`](examples/docker-compose.socket-proxy-native.yml) and start the proxy (replace `986` if your GID differs):

```bash
sudo mkdir -p /opt/voxelpod-proxy
sudo cp /opt/voxelpod/docs/examples/docker-compose.socket-proxy-native.yml /opt/voxelpod-proxy/docker-compose.yml
cd /opt/voxelpod-proxy
sudo DOCKER_GID=986 docker compose up -d
```

Ensure the `voxelpod-mc` bridge network exists:

```bash
docker network inspect voxelpod-mc >/dev/null 2>&1 || docker network create --driver bridge voxelpod-mc
```

---

## 4. Generate the Master Key and Environment File

Generate `/etc/voxelpod/master.key` outside `/srv/voxelpod/app/`:

```bash
sudo PYTHONPATH=/opt/voxelpod/backend python3 -m app.cli generate-key --output /etc/voxelpod/master.key
sudo chown root:voxelpod /etc/voxelpod/master.key
sudo chmod 640 /etc/voxelpod/master.key
```

Create `/etc/voxelpod/voxelpod.env` and replace `VOXELPOD_UID` and `VOXELPOD_GID` with the values from Step 1:

```bash
sudo tee /etc/voxelpod/voxelpod.env >/dev/null <<'EOF'
VOXELPOD_DATA_DIR=/srv/voxelpod
VOXELPOD_HOST_DATA_DIR=/srv/voxelpod
VOXELPOD_UID=999
VOXELPOD_GID=999
DOCKER_PROXY_URL=http://127.0.0.1:2375
VOXELPOD_RCON_ADDRESS_MODE=bridge_ip
VOXELPOD_MC_BIND_ADDRESS=0.0.0.0
VOXELPOD_MC_NETWORK=voxelpod-mc
VOXELPOD_PORT_RANGE=25565-25665
VOXELPOD_MASTER_KEY_FILE=/etc/voxelpod/master.key
VOXELPOD_COOKIE_SECURE=auto
VOXELPOD_AUDIT_RETENTION_DAYS=90
VOXELPOD_AUDIT_MAX_ROWS=50000
EOF
sudo chown root:voxelpod /etc/voxelpod/voxelpod.env
sudo chmod 640 /etc/voxelpod/voxelpod.env
```

---

## 5. Install and Start the `systemd` Service

```bash
sudo cp /opt/voxelpod/docs/examples/voxelpod.service /etc/systemd/system/voxelpod.service
sudo systemctl daemon-reload
sudo systemctl enable --now voxelpod
```

Read the **One-Time Setup Token** from the service logs:

```bash
sudo journalctl -u voxelpod --no-pager | grep "One-Time Setup Token"
```

Open `http://127.0.0.1:8000` (or access VoxelPod through your [reverse proxy](reverse-proxy.md)) to complete initial setup.

---

## Upgrades & Backups

### Upgrading VoxelPod

Check [`CHANGELOG.md`](../CHANGELOG.md) for any changes to [`voxelpod.service`](examples/voxelpod.service) or [`docker-compose.socket-proxy-native.yml`](examples/docker-compose.socket-proxy-native.yml), then pull the target release tag (replace `<version>` with e.g. `0.2.3`), update dependencies, rebuild the frontend, and restart the service:

```bash
cd /opt/voxelpod
sudo git fetch --tags && sudo git checkout v<version>
sudo python3 -m pip install --no-cache-dir -r backend/requirements.txt
sudo npm --prefix frontend ci && sudo npm --prefix frontend run build
sudo systemctl restart voxelpod
```

- Database migrations run automatically on startup, and running Minecraft sibling containers keep running uninterrupted while `voxelpod` restarts.
- You can also copy the exact commands for the latest release in **Settings → System Status & Updates**.
- **Update `socket-proxy` separately when needed:**
  ```bash
  cd /opt/voxelpod-proxy
  sudo docker compose pull && sudo docker compose up -d
  ```

### Backing up VoxelPod

- **Minecraft worlds:** Use VoxelPod's built-in `.tar.zst` backup profiles and schedules (stored under `/srv/voxelpod/backups/`).
- **Control plane, master key & config:** Back up `/srv/voxelpod/app/voxelpod.db` (recommended before major upgrades) and keep a separate backup of `/etc/voxelpod/master.key` and `/etc/voxelpod/voxelpod.env`.

---

## Troubleshooting

- **RCON connection timeouts:** Confirm `VOXELPOD_RCON_ADDRESS_MODE=bridge_ip` is set in `/etc/voxelpod/voxelpod.env` and that your host firewall allows traffic from the host to the `voxelpod-mc` bridge subnet on port `25575`.
- **Docker proxy connection refused:** Verify `docker ps` shows `socket-proxy` running on `127.0.0.1:2375`.
- **Permission denied on `/srv/voxelpod`:** Ensure `/srv/voxelpod` is owned by the same `VOXELPOD_UID:VOXELPOD_GID` configured in `/etc/voxelpod/voxelpod.env` and `voxelpod.service`.
