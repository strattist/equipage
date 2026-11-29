# NAS runbook

The two-service stack (`agents` and the `egress` Squid proxy, see `compose.yaml`) was
built and run on a Docker 29 host (WSL2, amd64) with dummy secrets and a fake Mealie, then
checked on the NAS with this runbook: see "Results on the NAS" at the end. Each check says
what you should see.

Run every command from the repository directory on the NAS. Do the checks in order: each
one depends on the previous. When a check fails, fix the cause, restart what the fix
touches, and repeat that check before moving on. At the end, send the "Report back" list.

Useful everywhere:

```sh
docker compose ps                # state and health of both services
docker compose logs egress       # Squid's access log and cache log
docker compose logs agents       # the bot's log
```

## 1. Configuration, secrets and data directory

The stack is two files, `compose.yaml` and `.env`, plus a `data/` folder next to them. The
Squid configuration is inside `compose.yaml` (the `configs:` block), so there is nothing to
copy for it. With Dockge: create a stack, paste `compose.yaml` and `.env` in its editors.

Fill `.env` from `.env.example`:
- the Discord ids (`ALLOWED_USER_ID`, `COACH_CHANNEL_ID`, `NUTRITION_CHANNEL_ID`);
- the four secrets: `ANTHROPIC_API_KEY`, `DISCORD_TOKEN`, `MEALIE_READ_TOKEN`,
  `MEALIE_WRITE_TOKEN` (the bare values: no quotes, no trailing spaces);
- `MEALIE_URL`: plain `http://`, with the port and **no trailing slash** (e.g.
  `http://192.168.1.20:9000`). Squid only lets the bot request URLs that start with it,
  and resolves the host itself, so an IP or a name the NAS resolves both work. An
  `https://` Mealie URL is not allowed by this configuration.

`.env` now holds the secrets: make it private. From the stack directory on the NAS:

```sh
chmod 600 .env
mkdir -p data
cp data/profile.example.json data/profile.json   # or create data/profile.json; then edit it
sudo chown -R 1000:1000 data
chmod 700 data
```

(The container runs as uid 1000. The four secrets reach `agents` as environment variables, so
anyone who can run `docker inspect` on the NAS can read them: keep the Docker access private.)

Expected: `ls -ld data` shows `drwx------` owned by uid 1000; `docker compose config` (run
it where `.env` is) prints the `acl mealie dst <your IP>/32` line with your values, and
fails with a message naming `ALLOWED_USER_ID` or `COACH_CHANNEL_ID` if one is missing.

If it fails:
- `docker compose config` says a required variable is missing: set it in `.env`.
- `docker compose config` or the stack fails with `set ANTHROPIC_API_KEY in .env` (or
  `DISCORD_TOKEN`): the variable is empty or missing. A tool that does not read `.env` for
  variable substitution (check how it passes variables) gives the same error.
- `TCP_DENIED` for Mealie later: `MEALIE_URL` in `.env` is wrong or ends with a slash (see
  check 4).

### Coach only (no Mealie)

Leave `MEALIE_URL`, `NUTRITION_CHANNEL_ID` and the two Mealie
tokens empty in `.env`. The nutritionist is skipped with a warning at start and Squid keeps
Mealie blocked (it falls back to an address nothing answers on). Skip the Mealie parts of
checks 3, 4 and 9. No file needs editing.

## 2. Pull and start

The image is built by CI and published to `ghcr.io/strattist/equipage` (workflow
`.github/workflows/publish.yml`, on every push to `main`). The NAS does not need git or a
build: only `compose.yaml`, your own `.env` and `data/`.

```sh
docker compose pull
docker compose up -d
docker compose ps
```

The package is public, so the pull needs no login. If it is ever refused (`denied` or
`unauthorized`), the package became private: set it back to Public in the repository's
Packages, `equipage`, Package settings, or `docker login ghcr.io` with a token that has
`read:packages`.

To build on the NAS instead (needs the repository checked out), use
`docker compose up -d --build`.

Expected:
- With a local build, it installs the dependencies with `--require-hashes` (it appears
  in the `pip install` step of the build output) without error.
- Both services are created and started. `egress` shows `running` (or `Up`) and stays so;
  it must not be restarting. Run `docker compose ps` twice, a minute apart.
- `agents` shows `starting`, then `healthy` within 2 minutes (the healthcheck waits
  60 seconds before it counts failures).

If it fails:
- `docker compose pull` says `no matching manifest for linux/...`: the published image
  does not cover this CPU architecture (it is built for `linux/amd64` and `linux/arm64`);
  report `uname -m`. A local build that stops with a hash or "no matching distribution"
  error means the same for `requirements.txt`; report the package named in the error.
- `egress` exits or restarts in a loop: run `docker compose logs egress`.
  - A `POSIX regcomp(3) failure` about `acl mealie`: `MEALIE_URL` in `.env`
    contains a character that is special in a regular expression other than `.` and `:`
    (for example `(` or `+`); use a plain host name or IP.
  - "Operation not permitted" or "permission denied" when it starts, changes owner or
    drops privileges: the capability list of `egress` in `compose.yaml` (`SETUID`,
    `SETGID`, `CHOWN`) is probably not enough; add the capability the message points to
    (for example `DAC_OVERRIDE` or `FOWNER`) under `egress.cap_add`, and run
    `docker compose up -d`. Squid must start and stay up. Note which one you added.
  - A complaint about a path under `/var/run` (pid file) or `/var/spool/squid`: in the
    Ubuntu-based Squid image `/var/run` is a symlink to `/run`, so the `/var/run` tmpfs
    line in `compose.yaml` may have to become `/run`.
  - `docker compose logs egress` shows Squid starting but never an access line, even after
    a request: Squid writes `/var/log/squid/access.log` as `proxy` (mode 640) and the
    image's entrypoint tails it as root, which needs the `DAC_READ_SEARCH` capability
    (already in `compose.yaml`). Squid cannot write its logs to `/dev/stdout` itself: it
    opens them after dropping to `proxy` and fails with `Cannot open '/dev/stdout'`.
- `agents` exits at once: `docker compose logs agents`. A message naming a variable
  (`Missing required environment variable`) points back to step 1.
- `agents` stays `unhealthy`: the heartbeat file is only written once Discord is connected.
  Look for Discord connection errors in `docker compose logs agents` and for `TCP_DENIED`
  in `docker compose logs egress` (check 4).

## 3. Allowed traffic works

In Discord:
- Write a message in `#coach`.
- Write a message in `#nutrition`.
- In `#coach`, send `!progress` (log a session first if the coach has no data to chart).

Expected: both agents answer; `!progress` posts a chart image. Matplotlib has no writable
home in the container and must write only under `/tmp` (`MPLCONFIGDIR=/tmp/matplotlib`).

If it fails:
- No answer at all: `docker compose logs agents` and `docker compose logs egress`
  (see check 4 for denied hosts).
- The chart fails with a permission or "read-only file system" error: look at the path in
  the error in `docker compose logs agents`; it is a write outside `/tmp` and `/data`.
  Report it.
- The nutritionist replies that Mealie is unreachable: go to check 4 and check 9.

## 4. Egress logs

```sh
docker compose logs egress
```

Expected, after the traffic of check 3:
- `TCP_TUNNEL` lines for the Discord hosts (gateway and API under `discord.com` and
  `discord.gg`) and for `api.anthropic.com:443`.
- An HTTP `200` for the Mealie requests (a line with `TCP_MISS/200` and a `GET
  <MEALIE_URL>/api/...` URL).
- No `TCP_DENIED` for anything legitimate.

If it fails:
- `TCP_DENIED/403` for a host you want the bot to reach (for example a Discord CDN or
  attachment host under `discordapp.com` or `discordapp.net`): the allowlist is probably
  incomplete. Add the domain to the `allowed_domains` config at the bottom of `compose.yaml`, one
  per line, with a leading dot to include subdomains (for example `.discordapp.com`), then
  `docker compose up -d` (it recreates `egress` with the new config). Write down every domain you add: it goes in the report.
  Compose does not notice that only the content of a config changed: raise the number at
  the start of `egress.environment.CONFIG_REVISION` in `compose.yaml` so `up -d` recreates
  `egress` (a change to `MEALIE_URL` in `.env` does it by itself).
  Only add domains that the bot legitimately needs.
- `TCP_DENIED` for the Mealie host: the request URL does not start with `MEALIE_URL` in
  `.env`. Look for a trailing slash (then only the root matches), an `https://` URL
  (plain HTTP only), or a different spelling of the host (the name and its IP are
  different to the proxy).
- No log lines at all although the bot works: see the log path point in check 2.

## 5. Denied traffic fails

```sh
docker compose exec agents python -c "import urllib.request as u; u.urlopen('https://example.com', timeout=5)"
```

Expected: it fails with an error (a proxy `403 Forbidden` / `Tunnel connection failed`
through Squid), and `docker compose logs egress` shows a matching `TCP_DENIED` line for
`example.com:443`.

The proxy also has to refuse a bare IP address: the Squid config in `compose.yaml` matches the allowlist
with `dstdomain -n`, which turns off the reverse DNS lookup that would let someone name an
IP whose PTR record reads like an allowed domain.

```sh
docker compose exec agents python -c "import urllib.request as u; u.urlopen('https://1.1.1.1', timeout=5)"
```

Expected: it fails the same way, and the egress log shows a `TCP_DENIED` line for
`1.1.1.1:443`.

Then try to leave the container without the proxy, towards the internet and towards a LAN
address such as the NAS web interface (replace `192.168.1.10` with its IP):

```sh
docker compose exec agents python -c "import socket; socket.create_connection(('1.1.1.1', 443), timeout=5)"
docker compose exec agents python -c "import socket; socket.create_connection(('192.168.1.10', 80), timeout=5)"
```

Expected: both fail (timeout, "Network is unreachable" or "No route to host"): the `agents`
container is on an `internal: true` network and has no direct route.

Two more ways out of an internal network, to probe too.

(a) The host itself, through the bridge gateway. On some Docker versions the host's address
on an internal bridge can still be reachable from the containers on it. Read that address
(the project name is the directory name, see `docker compose ls`) and probe the web UI, TLS
and SSH ports of the NAS from `agents`:

```sh
GW=$(docker network inspect <project>_internal --format '{{(index .IPAM.Config 0).Gateway}}')
echo "$GW"
for port in 80 443 22; do
  docker compose exec agents python -c "import socket; socket.create_connection(('$GW', $port), timeout=5); print('$port CONNECTED')"
done
```

Expected: none prints `CONNECTED`; each ends with a timeout, "Network is unreachable" or "No
route to host". "Connection refused" means the host answered but nothing listens on that
address and port: acceptable, but note it. If a port connects, that service of the NAS (web
UI or SSH) is reachable from the bot container, and a host firewall rule is needed; report
it.

(b) DNS. Before Docker 26.0 (and the patch releases 25.0.5 and 23.0.11, CVE-2024-29018) the
embedded DNS server forwarded external lookups from internal networks, which is a way to
leak data in query names. The app only ever resolves `egress`, so an outside name must not
resolve:

```sh
docker version --format 'server {{.Server.Version}}'
docker compose exec agents python -c "import socket; print(socket.gethostbyname('example.com'))"
```

Expected: the second command fails with a name resolution error (for example "Temporary
failure in name resolution") and prints no address. Include the Docker version in your
report: if it is older than the releases above, upgrade Docker, whatever the probe shows.

If it fails:
- The first command succeeds: `example.com` is reachable through the proxy; look at
  the `squid_conf` and `allowed_domains` configs in `compose.yaml` for a rule that is too wide.
- A socket command succeeds: the `agents` container has a direct route; check that it is
  attached to the `internal` network only (`docker inspect` on the container, section
  `Networks`) and that `internal` has `internal: true` in `compose.yaml`.
- The bare-IP request succeeds: Squid still matches the allowlist on a reverse lookup; check
  that the `acl allowed_domains` line in the `squid_conf` config has the `-n` option and
  raise `CONFIG_REVISION` (see check 4) and run `docker compose up -d` to recreate
  `egress`.
- `example.com` resolves inside `agents`: the embedded DNS forwards outside names; upgrade
  Docker (see above) and report it.

## 6. Read-only root filesystem

```sh
docker compose exec agents sh -c 'touch /app/x'
docker compose exec agents sh -c 'touch /home/agents/x'
docker compose exec agents sh -c 'touch /tmp/x && echo ok'
```

Expected:
- `touch /home/agents/x` fails with `Read-only file system`. This is the check that proves
  `read_only: true`: `/home/agents` is owned by uid 1000 (the user the container runs as,
  created by the Dockerfile), so on a writable root filesystem this `touch` would succeed.
- `touch /app/x` fails too, but with `Permission denied`: `/app` belongs to root, so that
  failure happens with or without `read_only` and is not proof of anything by itself. (If
  it says `Read-only file system`, that also fits.)
- `touch /tmp/x && echo ok` prints `ok` (the `/tmp` tmpfs is writable).

If it fails:
- `touch /home/agents/x` succeeds (no error): `read_only: true` is not applied to `agents`;
  run `docker compose config` and compare with `compose.yaml`, then recreate the
  container with `docker compose up -d`.
- `touch /home/agents/x` fails with `Permission denied` (not `Read-only file system`):
  the home directory is not owned by uid 1000, which means the image differs from the
  Dockerfile (rebuild with `docker compose up -d --build`); this probe then proves
  nothing, so report it.
- `touch /app/x` succeeds: the container is running as root or `/app` is writable; check
  `user: "1000:1000"` in `docker compose config`.
- `touch /tmp/x` fails: the `/tmp` tmpfs is missing from `agents`.

## 7. No capabilities, no new privileges

```sh
docker compose exec agents sh -c 'grep Cap /proc/self/status'
docker compose exec agents sh -c 'grep NoNewPrivs /proc/self/status'
```

Expected: every `Cap...` line (`CapInh`, `CapPrm`, `CapEff`, `CapBnd`, `CapAmb`) reads
`0000000000000000` (all zero effective capabilities in particular), and `NoNewPrivs` is `1`.

If it fails: non-zero capabilities mean `cap_drop: [ALL]` is not applied to `agents`;
`NoNewPrivs: 0` means `security_opt: no-new-privileges:true` is not applied. Run
`docker compose config` and compare with `compose.yaml`.

## 8. The healthcheck turns unhealthy when Discord is cut

The bot writes a heartbeat every 60 seconds while Discord is connected, and the healthcheck
fails when the heartbeat is older than 180 seconds. The healthcheck runs every 60 seconds
and needs 3 consecutive failures. Cut the bot's only way out:

```sh
docker compose stop egress
docker compose ps        # repeat for a few minutes
```

Expected: the bot loses Discord, the heartbeat stops, and `agents` goes from `healthy` to
`unhealthy`. Allow about 3 minutes for the heartbeat to go stale, and up to about 3 more
for three failed checks, so watch for about 6 minutes. Then restore the service:

```sh
docker compose start egress
docker compose ps        # agents returns to healthy within a few minutes
```

`unhealthy` is only a status. `restart: unless-stopped` reacts to the process exiting, and
outside Swarm Docker does nothing when a container turns unhealthy: the bot is not
restarted by it. Watch the status in the TrueNAS UI (or `docker compose ps`) and restart by
hand with `docker compose restart agents`. An autoheal sidecar can do it for you, but it
needs the Docker socket and is not recommended here.

If it fails: if `agents` stays `healthy` for more than about 6 minutes with the proxy
stopped, the bot may still consider itself connected (`client.is_ready()` stays true until
discord.py notices the broken connection); alternatively revoke the Discord token in the
Developer Portal, restart `agents`, and watch `docker compose ps` again. Report what you
saw either way. If `agents` never returns to `healthy` after `egress` is back, check
`docker compose logs agents` for reconnection errors.

## 9. The Confirmer commit reaches Mealie through the proxy

In `#nutrition`, ask the nutritionist for a dinner table, and press the **Confirmer** button
under it. Then:

```sh
docker compose logs egress | grep -E 'POST|PUT'
```

Expected: the bot confirms in Discord; the recipes, the meal plan entries and the shopping
items appear in Mealie; and the egress log shows non-denied `POST` requests (with a 2xx
status) to the Mealie IP and port.

If it fails:
- The bot reports a Mealie error: `docker compose logs agents` (the message never contains
  a token). A `401`/`403` from Mealie points at `MEALIE_WRITE_TOKEN` in `.env`.
- `TCP_DENIED` for Mealie in the egress log: `MEALIE_URL` in `.env` (trailing slash,
  host spelling, `https://`; check 1 and check 4).

## Report back

Send the implementer:
- Pass or fail for each of the nine checks (1 to 9).
- The output of `docker version` (the server version in particular, see check 5).
- For each failure: the command, the message you got, and the relevant lines of
  `docker compose logs egress` or `docker compose logs agents` (remove any secret first).
- Every change you made to a file of the repository to get a pass: especially domains
  added to `allowed_domains` in `compose.yaml`, and any change to the `egress` capability list,
  the `/var/run` tmpfs path or the Squid log paths.
- Anything unexpected that was not covered by a check.

## Results on the NAS

Run on 2026-11-29 on TrueNAS with Docker 27.5.0, the image `ghcr.io/strattist/equipage:latest`
pulled from ghcr (amd64), the stack deployed from Dockge.

| Check | Result |
| --- | --- |
| 1. Configuration, secrets, `data/` | Pass, after fixing the data volume: the volume must be mounted at `/data` (the image's `DATA_DIR`) and writable by uid 1000; `DATA_DIR` in `.env` is not forwarded |
| 2. Pull and start | Pass: both services up, the bot logged in through the proxy, `agents` healthy |
| 3. Allowed traffic | Pass: both agents answer, `!progress` posts a chart (reported by the user) |
| 4. Egress logs | Pass: `TCP_TUNNEL` for `discord.com` and `api.anthropic.com`; no `TCP_DENIED` for anything legitimate; Mealie requests allowed (reported by the user). No domain had to be added to `allowed_domains` |
| 5. Denied traffic | Pass: `example.com` and `1.1.1.1` get `403` with matching `TCP_DENIED` lines; no direct route to the internet or to the NAS UI; DNS does not resolve outside names. Bridge gateway: ports 80 and 443 time out, port 22 answers `Connection refused` (nothing accepts the connection) |
| 6. Read-only root | Pass: `/app/x` and `/home/agents/x` give `Read-only file system`, `/tmp/x` works |
| 7. Capabilities | Pass: all `Cap*` lines are zero, `NoNewPrivs` is 1 |
| 8. Healthcheck | Pass: with `egress` stopped at about 22:03:30, the failing streak started at 22:05:36 and `agents` was `unhealthy` at 22:07:37 (about 4 minutes); after `egress` was restored it was `healthy` again about 2.5 minutes later |
| 9. Confirmer commit | Pass: reported by the user |

Changes the NAS run required: none to the `egress` capability list, the tmpfs paths or the
Squid log paths. The earlier Docker run had already added `DAC_READ_SEARCH` and moved Squid's
logs to files (see check 2). `docker` prints `Error loading config file: /root/.docker/config.json:
is a directory` on this NAS: harmless here, it only matters for `docker login`.
