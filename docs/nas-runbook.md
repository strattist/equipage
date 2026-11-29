# NAS runbook

The two-service stack (`agents` and the `egress` Squid proxy, see `compose.yaml`) was
built and run once on a Docker 29 host (WSL2, amd64) with dummy secrets and a fake Mealie.
That run checked: the build with `--require-hashes`, the non-root user, no capabilities and
`no-new-privileges`, the read-only root, Squid starting and staying up, the allowlist
(Discord and Anthropic tunnelled, `example.com` denied, an unlisted LAN IP denied), no
route out of the `internal` network, Mealie reached through the proxy, and the
healthcheck going to failing when the heartbeat is stale. It did **not** check a real
Discord login, a real Mealie, the arm64 image or TrueNAS itself. This runbook is how you
check those on the NAS; each check says what you should see.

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

Edit the two Mealie lines in `egress/squid.conf`. They are placeholders and Squid does not
start until you replace them:

```
acl mealie dst MEALIE_IP/32       ->  e.g.  acl mealie dst 192.168.1.20/32
acl mealie_port port MEALIE_PORT  ->  e.g.  acl mealie_port port 9000
```

Squid compares the IP the host name of `MEALIE_URL` resolves to with `MEALIE_IP`, and the
port with `MEALIE_PORT`. Mealie is expected over plain HTTP (`http://...`); an `https://`
Mealie URL is not allowed by this configuration.

Create `.env` (non-secret settings only), the profile, the four secret files and `data/`.
`cp -n` never overwrites: if you already have a `.env` it is left as it is (and `cp` says
nothing about it), so only copy `.env.example` over it by hand if you want a fresh start.

```sh
cp -n .env.example .env                    # then fill in the ids and MEALIE_URL
mkdir -p data
cp -n data/profile.example.json data/profile.json   # then edit it
sudo chown -R 1000:1000 data
chmod 700 data

# One file per secret, the bare value only (see secrets/README.md). The values are
# typed at a hidden prompt (nothing is echoed), so they never appear on a command line
# or in the shell history. `umask 077` makes the files private from the moment they are
# created; it runs in a subshell so your session umask is left as it was. (Use bash or
# zsh: plain `sh` does not support `read -s`.)
(
  umask 077
  for name in anthropic_api_key discord_token mealie_read_token mealie_write_token; do
    printf '%s: ' "$name"
    read -rs value
    echo
    printf '%s' "$value" > "secrets/$name"
  done
)
# belt and braces: the mode is already 600, this makes sure
chmod 600 secrets/anthropic_api_key secrets/discord_token \
          secrets/mealie_read_token secrets/mealie_write_token
# Docker mounts each secret file with its host owner and mode, and the container runs as
# uid 1000: a 600 file owned by your login user (usually not uid 1000) would be unreadable
# to the bot. Give the files to uid 1000, after the chmod (you no longer own them after).
sudo chown 1000:1000 secrets/anthropic_api_key secrets/discord_token \
                     secrets/mealie_read_token secrets/mealie_write_token
```

Then confirm that `.env` holds no secret value (this must print nothing):

```sh
grep -nE '^(ANTHROPIC_API_KEY|DISCORD_TOKEN|MEALIE_READ_TOKEN|MEALIE_WRITE_TOKEN|MEALIE_API_TOKEN)=' .env
```

Expected: `ls -ld data` shows `drwx------` owned by uid 1000; the four secret files exist with
mode `-rw-------`, owned by uid 1000 (`ls -ln secrets`); the `grep` prints nothing; `egress/squid.conf` no longer contains
`MEALIE_IP` or `MEALIE_PORT`.

If it fails:
- `grep` prints a line: remove that line from `.env`. A stale `.env` that still holds a
  secret next to its `*_FILE` variable makes the bot exit with `Set either NAME or
  NAME_FILE, not both`, naming the variable.
- The bot later exits with `Cannot read NAME_FILE (...): Permission denied`: a secret file
  is not owned by uid 1000 (Docker mounts it with its host owner and mode, and the container
  user is uid 1000). Run the `sudo chown 1000:1000 secrets/...` line above on that file
  (keep the `600` mode).
- `MEALIE_IP` or `MEALIE_PORT` are still in `egress/squid.conf`: edit them (see above).

### Coach only (no Mealie)

As shipped, the stack needs Mealie: `compose.yaml` requires the two Mealie secret files
(non-empty) and Squid does not start while `MEALIE_IP` and `MEALIE_PORT` are placeholders.
To run only the coach, edit the files instead (nothing else changes):
- `compose.yaml`: delete the `MEALIE_READ_TOKEN_FILE` and `MEALIE_WRITE_TOKEN_FILE` lines
  under `agents.environment`, the `mealie_read_token` and `mealie_write_token` entries under
  `agents.secrets`, and the two entries of the top-level `secrets:` block.
- `egress/squid.conf`: delete the `acl mealie ...` and `acl mealie_port ...` lines and the
  `http_access allow mealie mealie_port` rule. Keep the other lines, in particular the
  final `http_access deny all`.
- Do not create the two Mealie secret files, and leave the `MEALIE_*` values out of `.env`.
  Skip the Mealie parts of checks 3, 4 and 9.

`tests/test_compose.py` describes the shipped stack, so a test or two about the Mealie
secrets and rules may fail on an edited copy; that is expected.

## 2. Pull and start

The image is built by CI and published to `ghcr.io/strattist/equipage` (workflow
`.github/workflows/publish.yml`, on every push to `main`). The NAS does not need git or a
build: only `compose.yaml`, `egress/` and your own `.env`, `secrets/` and `data/`.

```sh
docker compose pull
docker compose up -d
docker compose ps
```

If the pull is refused (`denied` or `unauthorized`), the package is still private: on
GitHub open the repository's Packages, `equipage`, Package settings, and set the
visibility to Public (a one-time step), or `docker login ghcr.io` with a token that has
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
  - Message about `MEALIE_IP` or `MEALIE_PORT`: step 1 was not completed.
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
  (`Set either ... not both`, `Cannot read ..._FILE`, `Missing required environment
  variable`) points back to step 1.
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
  http://<MEALIE_IP>:<MEALIE_PORT>/api/...` URL).
- No `TCP_DENIED` for anything legitimate.

If it fails:
- `TCP_DENIED/403` for a host you want the bot to reach (for example a Discord CDN or
  attachment host under `discordapp.com` or `discordapp.net`): the allowlist is probably
  incomplete. Add the domain to `egress/allowed-domains.txt`, one per line, with a leading
  dot to include subdomains (for example `.discordapp.com`), then
  `docker compose restart egress`. Write down every domain you add: it goes in the report.
  Only add domains that the bot legitimately needs.
- `TCP_DENIED` for the Mealie host: the `MEALIE_IP`/`MEALIE_PORT` lines do not match
  `MEALIE_URL` (IP, port, or an `https://` URL; plain HTTP only).
- No log lines at all although the bot works: see the log path point in check 2.

## 5. Denied traffic fails

```sh
docker compose exec agents python -c "import urllib.request as u; u.urlopen('https://example.com', timeout=5)"
```

Expected: it fails with an error (a proxy `403 Forbidden` / `Tunnel connection failed`
through Squid), and `docker compose logs egress` shows a matching `TCP_DENIED` line for
`example.com:443`.

The proxy also has to refuse a bare IP address: `egress/squid.conf` matches the allowlist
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
  `egress/allowed-domains.txt` and `egress/squid.conf` for a rule that is too wide.
- A socket command succeeds: the `agents` container has a direct route; check that it is
  attached to the `internal` network only (`docker inspect` on the container, section
  `Networks`) and that `internal` has `internal: true` in `compose.yaml`.
- The bare-IP request succeeds: Squid still matches the allowlist on a reverse lookup; check
  that the `acl allowed_domains` line in `egress/squid.conf` has the `-n` option and
  restart `egress`.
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
  a token). A `401`/`403` from Mealie points at `secrets/mealie_write_token`.
- `TCP_DENIED` for Mealie in the egress log: the Mealie lines in `egress/squid.conf`
  (check 1 and check 4).

## Report back

Send the implementer:
- Pass or fail for each of the nine checks (1 to 9).
- The output of `docker version` (the server version in particular, see check 5).
- For each failure: the command, the message you got, and the relevant lines of
  `docker compose logs egress` or `docker compose logs agents` (remove any secret first).
- Every change you made to a file of the repository to get a pass: especially domains
  added to `egress/allowed-domains.txt`, and any change to the `egress` capability list,
  the `/var/run` tmpfs path or the Squid log paths.
- Anything unexpected that was not covered by a check.
