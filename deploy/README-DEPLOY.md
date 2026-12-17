# Deploying the pilot

Target: `demo.softwarehub.tech` on `187.127.132.18` (VPS 1939472, AlmaLinux 10.2, Docker 29.7).

## Rules
1. Never stop, restart or edit another site, container, DNS record or certificate on this host.
2. The app binds `127.0.0.1:8090` only. Nothing is exposed directly.
3. One new nginx container (or one new server block) for `demo.softwarehub.tech` forwards to it.
4. Data lives in the `appdata` volume, so a rebuild keeps runs, leads and approvals.
5. Host is tight: 12 of 15 GB RAM used and swap full, so the pilot is capped at 512 MB.

## Steps
```bash
# 1. as root on the server
mkdir -p /opt/agent-os && cd /opt/agent-os
git clone --depth 1 -b platform-foundation https://github.com/deveshsarkaar/agent-os.git src
cd src
cp .env.example .env        # then fill GEMINI_API_KEY, JEV_API_KEY, APP_SECRET

# 2. build and start (loopback only)
docker compose -f deploy/demo.compose.yml up -d --build

# 3. verify from the server
curl -sS http://127.0.0.1:8090/api/health
curl -sS http://127.0.0.1:8090/api/kpis
```

## Edge
Add one server block for `demo.softwarehub.tech` only:

```
server {
  listen 80;
  server_name demo.softwarehub.tech;
  location / {
    proxy_pass http://172.17.0.1:8090;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  }
}
```
Then issue the certificate for that name alone. No other name, no wildcard, no existing block edited.

## Rollback
`docker compose -f deploy/demo.compose.yml down` removes only this stack; the `appdata` volume stays.
