# Container and network hardening: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Docker stack safe to run on the NAS: secrets as files, all outbound traffic through an allowlisting proxy, a locked-down container, locked and audited dependencies, and a written NAS verification runbook (spec phase 4).

**Architecture:** The agents container sits on an `internal: true` Docker network with no route out; a Squid sidecar (`egress`) is its only way out and only allows Discord, `api.anthropic.com` and the Mealie host. The app learns three small things: read secrets from `*_FILE`, use a proxy (`HTTPS_PROXY`) for Discord and Mealie, and write a heartbeat file for the Docker healthcheck. Everything else is configuration, guarded by static tests.

**Tech Stack:** Docker Compose, Squid, uv (`pip compile --generate-hashes`), GitHub Actions, pytest, PyYAML (tests only).

**Spec:** `docs/superpowers/specs/2026-11-23-structured-interface-and-hardening-design.md` (section 6). The optional Mealie gate stays documented only: `docs/mealie-gate.md`.

## Global Constraints

- **Do not commit** unless the user asks in that message (their global rule); leave changes in the working tree.
- **There is no Docker in the development environment.** Nothing can be built or run here: the static guard tests are the only automated proof, and no task may claim a container behaves a certain way. Container behavior is verified by the user on the NAS with the runbook of Task 8.
- Spec values, verbatim: `read_only: true` with tmpfs for `/tmp`; `cap_drop: [ALL]`; `security_opt: [no-new-privileges:true]`; `pids_limit`, memory and CPU limits; a healthcheck; secrets as files (`*_FILE`) instead of one `.env` holding everything; `data/` mode 700; the agents container reaches the internet only through the egress proxy (domain allowlist: Discord gateway and API, `api.anthropic.com`, the Mealie host), with no route to the rest of the LAN; base image pinned by digest; dependencies locked with hashes (`--require-hashes`); `pip-audit` and `hadolint` in pre-commit or CI; nightly SQLite backup documented.
- Python 3.12; tests run with `.venv/bin/python -m pytest -q`; `ruff check` and `ruff format` as in `.pre-commit-config.yaml` (4 files were already unformatted before this work: do not reformat them).
- Tools never raise; Mealie error text never contains a token.

## Review Focus

1. A secret given both as `NAME` and `NAME_FILE`, an empty secret file, or a missing one: the bot must refuse to start with a message naming the variable, never run with a blank token (Task 1).
2. `HTTPS_PROXY` unset (local development): Discord, Anthropic and Mealie must still connect directly (Tasks 2, 3).
3. The healthcheck when Discord is disconnected: the heartbeat must stop, so the container turns unhealthy; a missing heartbeat file is unhealthy, not an exception (Task 3).
4. A read-only root filesystem: every write must land in `/data` or `/tmp` (SQLite, the profile temp file, matplotlib's cache, the heartbeat). A chart render with an unwritable home must still work (Task 5, runbook).
5. A lock file generated for one platform only: it must resolve for both `linux/amd64` and `linux/arm64` (Task 4).

---

### Task 1: Secrets from files

**Files:**
- Modify: `app/config.py`, `tests/test_config.py`

**Interfaces:**
- Produces: `config.SECRET_NAMES = ("ANTHROPIC_API_KEY", "DISCORD_TOKEN", "MEALIE_READ_TOKEN", "MEALIE_WRITE_TOKEN", "MEALIE_API_TOKEN")` and `config.load_secret_files(env: MutableMapping[str, str] = os.environ) -> None`. For each name with `NAME_FILE` set: reads the file, strips whitespace, stores the value in `env[NAME]`. It is called once at the end of `app/config.py`'s import, so it runs before `app.runtime` builds the Anthropic client. `SystemExit` messages name the variable: when both `NAME` and `NAME_FILE` are set, when the file cannot be read, when it is empty.

- [ ] **Step 1: Write the failing tests** in `tests/test_config.py`, with a plain dict as `env` and `tmp_path` files:

```python
def test_secret_file_is_read_and_stripped(tmp_path):
    secret = tmp_path / "token"; secret.write_text("abc123\n")
    env = {"DISCORD_TOKEN_FILE": str(secret)}
    config.load_secret_files(env)
    assert env["DISCORD_TOKEN"] == "abc123"

def test_secret_without_file_is_untouched():
    env = {"DISCORD_TOKEN": "plain"}
    config.load_secret_files(env)
    assert env == {"DISCORD_TOKEN": "plain"}

@pytest.mark.parametrize("case", ["both", "missing", "empty"])
def test_bad_secret_file_exits_naming_the_variable(tmp_path, case): ...
```

The last test builds `env` per case (`both`: `DISCORD_TOKEN` and a valid `DISCORD_TOKEN_FILE`; `missing`: a path that does not exist; `empty`: an empty file) and asserts `pytest.raises(SystemExit)` with `"DISCORD_TOKEN"` in the message.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_config.py -q`
Expected: FAIL (`load_secret_files` missing).

- [ ] **Step 3: Implement** `load_secret_files` as specified and call `load_secret_files()` at the end of `app/config.py`.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass. Leave changes in the working tree.

---

### Task 2: Proxy support in the app

**Files:**
- Modify: `app/config.py`, `app/bot.py`, `app/mealie.py`, `app/nutritionist.py`
- Modify: `tests/test_mealie.py`, `tests/test_bot_helpers.py`, `tests/test_config.py`

**Interfaces:**
- Produces: `config.PROXY_URL: str | None` (`os.environ.get("HTTPS_PROXY") or None`, read at import). `bot.build_client(proxy: str | None) -> discord.Client` (the module-level `client = build_client(config.PROXY_URL)`). `MealieReader.__init__(self, base_url: str, token: str, proxy: str | None = None)`, stored and passed as `proxy=` on every `session.request`; `MealieClient` inherits it. `nutritionist.mealie_reader()` and `mealie_writer()` pass `config.PROXY_URL`. The Anthropic client needs no code: the SDK honors `HTTPS_PROXY` from the environment (checked on anthropic 2.13).

- [ ] **Step 1: Write the failing tests**

```python
def test_build_client_uses_the_proxy(bot):
    assert bot.build_client("http://egress:3128").http.proxy == "http://egress:3128"
    assert bot.build_client(None).http.proxy is None

async def test_mealie_requests_go_through_the_proxy(mealie):
    fake, _ = mealie
    # The fake Mealie plays the proxy; the target host does not exist.
    async with MealieReader("http://mealie.invalid:9000", fake.token, proxy=fake.base_url) as reader:
        assert await reader.search_recipes() == []
```

If aiohttp's test server rejects absolute-form request targets, replace the second test with one that monkeypatches `aiohttp.ClientSession.request` and asserts it received `proxy="http://egress:3128"`. Add a `tests/test_config.py` test that `config.PROXY_URL` is `None` when `HTTPS_PROXY` is empty (reload as in the existing `PROGRESS_AUTO_DAYS` test).

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_bot_helpers.py tests/test_mealie.py tests/test_config.py -q`
Expected: FAIL (`build_client`, `proxy` missing).

- [ ] **Step 3: Implement** the interfaces above. With `PROXY_URL` unset, behavior is unchanged (direct connections).

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass. Leave changes in the working tree.

---

### Task 3: Heartbeat and healthcheck

**Files:**
- Create: `app/health.py`, `tests/test_health.py`
- Modify: `app/bot.py`, `tests/test_bot_helpers.py`

**Interfaces:**
- Produces in `app/health.py` (imports nothing from the rest of the app, so the healthcheck needs no Discord settings): `HEARTBEAT_PATH: Path` (from env `HEARTBEAT_PATH`, default `/tmp/heartbeat`), `touch(path: Path | None = None) -> None` (creates or updates the file), `is_healthy(max_age_s: float = 180, path: Path | None = None) -> bool` (`False` when the file is missing or older than `max_age_s`), `main() -> int` (0 healthy, 1 not) with `if __name__ == "__main__": raise SystemExit(main())`.
- Produces in `app/bot.py`: `heartbeat_job() -> None` (calls `health.touch()` only if `client.is_ready()`); `register_jobs` always adds job id `"heartbeat"` with `IntervalTrigger(seconds=60)`.

- [ ] **Step 1: Write the failing tests**: `touch` creates the file and `is_healthy` is true; `is_healthy` is false for a missing file and for a file whose mtime is older than `max_age_s` (set with `os.utime`); `main()` returns 0 and 1 accordingly; `bot.heartbeat_job` creates the file when `bot.client.is_ready` is monkeypatched to `lambda: True` and does nothing when it returns `False`; `register_jobs` registers `"heartbeat"` whatever `PROGRESS_AUTO_DAYS` is.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_health.py tests/test_bot_helpers.py -q`
Expected: FAIL (`app.health` missing).

- [ ] **Step 3: Implement** the interfaces above.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass. Leave changes in the working tree.

---

### Task 4: Locked dependencies with hashes

**Files:**
- Create: `requirements.in`, `tests/test_requirements.py`
- Modify: `requirements.txt` (generated), `requirements-dev.txt` (add `pyyaml`)

**Interfaces:**
- Produces: `requirements.in` holds today's loose list (`anthropic>=1.1.0`, `discord.py>=2.4`, `apscheduler>=3.10,<4`, `matplotlib>=3.8`, `tzdata`); `requirements.txt` is generated from it and holds only exact pins, each followed by `--hash=sha256:...` lines.

- [ ] **Step 1: Write the failing test** `tests/test_requirements.py`: parse `requirements.txt` (join continuation lines, ignore comments and blanks); assert every requirement matches `name==version` and carries at least one `--hash=sha256:`; assert `requirements.in` exists.

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_requirements.py -q`
Expected: FAIL (unpinned lines, no hashes).

- [ ] **Step 3: Generate the lock.** Move the current `requirements.txt` to `requirements.in`, then run `uv pip compile requirements.in --universal --python-version 3.12 --generate-hashes -o requirements.txt` (`--universal` covers `linux/amd64` and `linux/arm64`).

- [ ] **Step 4: Verify the lock installs from scratch.** In a fresh directory outside the repo: `uv venv --python 3.12 v && uv pip install --python v/bin/python --require-hashes -r <repo>/requirements.txt && uv pip install --python v/bin/python -r <repo>/requirements-dev.txt`, then run the suite with that interpreter from the repo root.
Expected: install succeeds with hashes required; `pytest -q` all pass. Note any version changes the lock made in the task's ledger line.

- [ ] **Step 5: Install PyYAML into the repo's own `.venv`** (`uv pip install --python .venv/bin/python -r requirements-dev.txt`), then run the test and the full suite.

Run: `.venv/bin/python -m pytest -q`
Expected: all pass. Leave changes in the working tree.

---

### Task 5: Dockerfile

**Files:**
- Modify: `Dockerfile`, `.dockerignore`
- Create: `tests/test_dockerfile.py`

**Interfaces:**
- Produces: a `Dockerfile` whose `FROM` is `python:3.12-slim@sha256:<index digest>`, installs with `pip install --no-cache-dir --require-hashes -r requirements.txt`, sets `MPLCONFIGDIR=/tmp/matplotlib` and `HEARTBEAT_PATH=/tmp/heartbeat`, runs as `USER 1000:1000`, and declares `HEALTHCHECK --interval=60s --timeout=10s --start-period=60s --retries=3 CMD ["python", "-m", "app.health"]`. `.dockerignore` adds `secrets/`, `egress/`, `.claude/`, `.superpowers/`, `.github/`.

- [ ] **Step 1: Write the failing tests** `tests/test_dockerfile.py` on the file's text: `FROM` contains `@sha256:` followed by 64 hex digits; the pip line contains `--require-hashes`; the last `USER` is numeric and not `0`/`root`; a `HEALTHCHECK` instruction and `app.health` are present; `.dockerignore` lists `secrets/`.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_dockerfile.py -q`
Expected: FAIL.

- [ ] **Step 3: Get the digest** of the multi-arch index for `python:3.12-slim`: `docker buildx imagetools inspect python:3.12-slim` where Docker exists, otherwise the registry API (`curl` a token from `auth.docker.io`, then `HEAD /v2/library/python/manifests/3.12-slim` with the OCI index `Accept` header and read `Docker-Content-Digest`). Record the digest and the date in the task's ledger line.

- [ ] **Step 4: Edit the Dockerfile and `.dockerignore`** as specified.

- [ ] **Step 5: Run the tests and the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass. The image itself is not built here (no Docker); Task 8 covers the build on the NAS. Leave changes in the working tree.

---

### Task 6: Compose stack and the egress proxy

**Files:**
- Modify: `compose.yaml`, `.gitignore` (`secrets/*` and `!secrets/README.md`), `.env.example` (non-secret settings only, secrets moved out)
- Create: `egress/squid.conf`, `egress/allowed-domains.txt`, `secrets/README.md`, `tests/test_compose.py`

**Interfaces:**
- Produces: `compose.yaml` with two services and two networks. `agents`: `build: .`, `restart: unless-stopped`, `user: "1000:1000"`, `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]`, `security_opt: ["no-new-privileges:true"]`, `pids_limit: 200`, `mem_limit: 768m`, `cpus: 1.0`, `env_file: .env`, `environment` with `TZ`, `HTTPS_PROXY`/`HTTP_PROXY` = `http://egress:3128`, `NO_PROXY: egress,localhost` and one `NAME_FILE: /run/secrets/<name>` per secret, `secrets` for the five names of Task 1 (only the ones in use need files), `volumes: ["./data:/data"]`, `networks: [internal]`, `depends_on: [egress]`, no `ports`. `egress`: a pinned `ubuntu/squid@sha256:<digest>` image, `restart: unless-stopped`, `no-new-privileges`, `cap_drop: [ALL]` with only the capabilities Squid needs added back, `mem_limit`, `pids_limit`, config files mounted `:ro`, `networks: [internal, external]`, no `ports`. `networks`: `internal: {internal: true}` and `external: {}`. `secrets`: file sources under `./secrets/`.
- `egress/squid.conf` (copy exactly, then edit the two Mealie lines for the NAS):

```text
http_port 3128
acl SSL_ports port 443
acl CONNECT method CONNECT
acl allowed_domains dstdomain "/etc/squid/allowed-domains.txt"
acl mealie dst MEALIE_IP/32
acl mealie_port port MEALIE_PORT
http_access deny CONNECT !SSL_ports
http_access allow CONNECT allowed_domains
http_access allow mealie mealie_port
http_access deny all
cache deny all
access_log stdio:/dev/stdout
cache_log /dev/stderr
via off
forwarded_for delete
```

- `egress/allowed-domains.txt`: `.discord.com`, `.discord.gg`, `api.anthropic.com` (a leading dot allows subdomains).

- [ ] **Step 1: Write the failing tests** `tests/test_compose.py` (PyYAML on `compose.yaml`): `agents` has `read_only`, `cap_drop == ["ALL"]`, `no-new-privileges:true`, `pids_limit`, `mem_limit`, `cpus`, a numeric non-root `user`, no `ports`, `networks == ["internal"]`, `HTTPS_PROXY` pointing at `egress`; the `internal` network has `internal: true`; `egress` has no `ports`, `no-new-privileges` and both networks; no secret value appears in `environment` (only `*_FILE` entries); `egress/squid.conf` ends with `http_access deny all` and contains no `http_access allow all`; `.gitignore` ignores `secrets/*`.

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_compose.py -q`
Expected: FAIL.

- [ ] **Step 3: Write the files** above. Resolve the Squid image digest like Task 5's, and say in `egress/squid.conf`'s header comment which two lines to edit. `secrets/README.md` lists the secret file names (`anthropic_api_key`, `discord_token`, `mealie_read_token`, `mealie_write_token`), says each holds the bare value, and says `chmod 600`.

- [ ] **Step 4: Run the tests and the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass. Squid's own capability needs and the allowlist's completeness are verified on the NAS (Task 8), not here. Leave changes in the working tree.

---

### Task 7: CI and dependency updates

**Files:**
- Create: `.github/workflows/ci.yml`, `.github/dependabot.yml`

**Interfaces:**
- Produces: a CI workflow on `pull_request` and push to `main` with jobs: tests (`pip install --require-hashes -r requirements.txt`, then dev requirements, then `pytest -q`), `ruff check app tests`, `pip-audit --require-hashes -r requirements.txt`, and `hadolint Dockerfile`. Dependabot covers the `pip`, `docker` and `github-actions` ecosystems weekly. Third-party actions are pinned by commit SHA.

- [ ] **Step 1: Resolve action SHAs** with `gh api repos/<owner>/<action>/git/ref/tags/<tag> --jq .object.sha` for `actions/checkout`, `actions/setup-python` and `hadolint/hadolint-action` (peel annotated tags to the commit if needed), and write them with the tag as a comment.

- [ ] **Step 2: Write both files.** `ruff check` must not fail on the one lint error that predates this work (`tests/test_bot_helpers.py`, RUF015): fix it in this task, with the suite still green, instead of weakening the job.

- [ ] **Step 3: Validate the YAML** with `.venv/bin/python -c "import yaml,sys; [yaml.safe_load(open(f)) for f in sys.argv[1:]]" .github/workflows/ci.yml .github/dependabot.yml` and run `.venv/bin/ruff check app tests` and the full suite.
Expected: no errors. The workflow itself only runs once pushed; say so in the final message. Leave changes in the working tree.

---

### Task 8: Documentation and the NAS runbook

**Files:**
- Modify: `README.md` (Docker / TrueNAS section)
- Create: `docs/nas-runbook.md`

**Interfaces:**
- Produces: the README section describes the stack (two services, two networks), the secret files, `.env` for non-secret settings, `data/` mode 700 owned by uid 1000, and the backup advice (a periodic ZFS snapshot of the dataset, or `sqlite3 data/agents.sqlite3 ".backup '<path>'"` from a cron job). `docs/nas-runbook.md` is the checklist the user runs on the NAS, each item with the command and the expected result; the user reports results and the implementer records them.

- [ ] **Step 1: Write the runbook** with these checks (commands from the repo directory on the NAS):
  1. Edit the two Mealie lines in `egress/squid.conf`; create the four secret files (`chmod 600`) and `data/` (`chmod 700`, owner 1000).
  2. `docker compose up -d --build` builds with `--require-hashes` and starts both services; `docker compose ps` shows `agents` healthy within 2 minutes (`start-period` 60 s).
  3. Allowed traffic works: the bot answers in `#coach` and `#nutrition`; `!progress` renders a chart (matplotlib writes only under `/tmp`).
  4. The egress logs (`docker compose logs egress`) show `TCP_TUNNEL` for Discord and Anthropic and an HTTP `200` for Mealie, and no `TCP_DENIED` for something legitimate; add any missing legitimate domain to `egress/allowed-domains.txt` and note it.
  5. Denied traffic fails: `docker compose exec agents python -c "import urllib.request as u; u.urlopen('https://example.com', timeout=5)"` fails; a connection straight to a LAN address (the NAS UI) fails because the container has no direct route.
  6. Read-only root: `docker compose exec agents sh -c 'touch /app/x'` fails; `touch /tmp/x` works.
  7. No capabilities and no new privileges: `docker compose exec agents sh -c 'grep Cap /proc/self/status'` shows all-zero effective capabilities.
  8. Healthcheck turns unhealthy when Discord is cut: stop the bot's network briefly (or revoke the token) and watch `docker compose ps` within about 3 minutes.
  9. The Confirmer commit still reaches Mealie through the proxy.

- [ ] **Step 2: Update the README** (and the Requirements bullet saying the container must reach `MEALIE_URL`: it is now the proxy that must).

- [ ] **Step 3: Check the docs against the files**

Run: `grep -rn "env_file\|HTTPS_PROXY\|_FILE" README.md compose.yaml .env.example` and `.venv/bin/python -m pytest -q`
Expected: the README matches what `compose.yaml` and `.env.example` say; all tests pass. Leave changes in the working tree.
