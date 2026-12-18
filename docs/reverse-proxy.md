# Reverse Proxy & HTTPS Guide

In Docker Compose, VoxelPod binds to `0.0.0.0:8000` by default for LAN access (and `127.0.0.1:8000` in the native `systemd` unit). When placing a reverse proxy in front of VoxelPod, bind it to `127.0.0.1:8000` and let the reverse proxy handle TLS termination.

---

## Required VoxelPod Settings

Set these variables in `.env` (Docker) or `/etc/voxelpod/voxelpod.env` (native Linux):

```env
VOXELPOD_BIND_ADDRESS=127.0.0.1
VOXELPOD_PORT=8000
VOXELPOD_TRUSTED_PROXIES=127.0.0.1
VOXELPOD_PUBLIC_URL=https://panel.example.com
VOXELPOD_COOKIE_SECURE=auto
```

- **`VOXELPOD_TRUSTED_PROXIES`:** Comma-separated IPs or CIDRs of your reverse proxy (for example `127.0.0.1` for a host proxy, or `172.18.0.0/16` for a proxy container on a Docker network). VoxelPod only honors `X-Forwarded-For` and `X-Forwarded-Proto` from trusted proxies to prevent IP spoofing against login rate limiting.
- **`VOXELPOD_PUBLIC_URL`:** Exact public origin (`scheme://host[:port]`, no trailing slash or path). Required so CSRF `Origin` checks and WebSocket console `Origin` validation accept your domain.
- **`VOXELPOD_COOKIE_SECURE=auto`:** Automatically marks session cookies `Secure` when requests arrive over HTTPS (or via a trusted proxy with `X-Forwarded-Proto: https`).

---

## Caddy

Caddy automatically obtains and renews Let's Encrypt TLS certificates, passes `X-Forwarded-*` headers, and proxies WebSockets without extra directives.

`/etc/caddy/Caddyfile`:

```caddyfile
panel.example.com {
    reverse_proxy 127.0.0.1:8000 {
        flush_interval -1
    }
}
```

`flush_interval -1` ensures real-time streaming for `.tar.zst` backup downloads and WebSocket responses.

---

## Nginx

Nginx requires explicit `Upgrade` / `Connection` headers for the live console WebSocket (`/api/servers/{id}/console/ws`) and generous timeouts for live console sessions and large backup downloads.

`/etc/nginx/sites-available/voxelpod.conf`:

```nginx
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

server {
    listen 443 ssl http2;
    server_name panel.example.com;

    ssl_certificate     /etc/letsencrypt/live/panel.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/panel.example.com/privkey.pem;

    # Match VOXELPOD_FILE_MAX_UPLOAD_MB (1024m) or raise (e.g. 16g or 0) for large world imports
    client_max_body_size 1024m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Required for WebSocket live console
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;

        # Prevent premature disconnects on idle consoles or large backup downloads
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_buffering off;
    }
}
```

---

## Traefik v3

When running Traefik as a Docker container alongside VoxelPod on a shared proxy network (for example `proxy`), add the Traefik network subnet to `VOXELPOD_TRUSTED_PROXIES` (e.g. `172.20.0.0/16`) and attach Traefik labels to the `voxelpod` service in `docker-compose.override.yml`:

```yaml
services:
  voxelpod:
    networks:
      - voxelpod-docker
      - voxelpod-mc
      - proxy
    labels:
      - "traefik.enable=true"
      - "traefik.docker.network=proxy"
      - "traefik.http.routers.voxelpod.rule=Host(`panel.example.com`)"
      - "traefik.http.routers.voxelpod.entrypoints=websecure"
      - "traefik.http.routers.voxelpod.tls.certresolver=letsencrypt"
      - "traefik.http.services.voxelpod.loadbalancer.server.port=8000"

networks:
  proxy:
    external: true
```

Traefik v3 forwards `X-Forwarded-For`, `X-Forwarded-Proto`, and WebSocket upgrades automatically. Set `VOXELPOD_BIND_ADDRESS=127.0.0.1` in `.env` so port `8000` is not exposed directly alongside Traefik.
