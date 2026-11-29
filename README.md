# Equipage

Two Discord agents that run on a home NAS (TrueNAS) and help with sport and food:

- **Coach** (`#coach`): plans the training week, checks in every 2 days, adapts the load to what you report, and posts progress charts.
- **Nutritionist** (`#nutrition`): plans the week's dinners (and next-day leftover lunches) in [Mealie](https://mealie.io), builds the shopping list, and works from what is in the fridge.

Both agents talk to the user in French. Everything else (code, database, prompts, this README) is English. See the language policy in `docs/superpowers/specs/2026-11-17-coach-design.md`.

> **Status:** the bot foundation, the coach and the nutritionist are implemented (`docs/superpowers/plans/`). The nutritionist has been checked live against a real Mealie and Discord.

## How it works

One bot process routes each Discord channel to an `Agent` (name + prompt file + tools). A shared run loop replays the last 24 chat messages, runs the Anthropic tool runner, and saves the visible text. Durable facts (plan, logs, benchmarks, fridge, meal draft) live in SQLite and are read and written through tools, never from the model's memory.

```
Discord #coach ───────► Coach ────────┐
                                      ├─► run_agent ─► Anthropic API
Discord #nutrition ───► Nutritionist ─┘        │
                              │                ▼
                              │          SQLite (/data)
                              ▼
                       Mealie REST API
```

The nutritionist reads the coach's planned sessions from the shared database to know which days are exercise days.

### Coach

- Weekly structure (Mon steady row, Wed HIIT, Thu brisk walk, Fri rower intervals, Sat light strength, 2 full rest days), adapted from your feedback in both directions.
- Pull-based: the coach never writes first and never asks for reports. You decide when to tell it what you did; an unlogged session is simply unknown.
- Exercise names in replies become links to a short explanation or video.
- `!progress` posts a chart (automatically too if you set `PROGRESS_AUTO_DAYS`): rowing benchmark distance, HIIT effort vs rest, distance per rower session, with a short encouraging message based on the real numbers.
- Joint pain stops the session; no medical advice.

### Nutritionist

- Sundays at `NUTRITION_WEEKLY_HOUR`: asks which days you are away, fridge changes, and how many new recipes you want this week.
- Proposes a dinner table; you can ask for changes ("remplace jeudi par du poisson").
- **Nothing is written to Mealie until you press the Confirmer button** under the table. The button disappears once used, and only the latest table can be confirmed.
- Input limits (`app/validate.py`): what the nutritionist stores is bounded and must not contain links, markdown links or Discord mentions. The fridge takes at most 40 lines and 600 characters, one `name: quantity` per line with plain letters, digits and basic punctuation; rejected lines are reported back and a replace whose lines are all rejected leaves the fridge untouched.
- Every recipe is for 2 portions (dinner + next day's lunch). Protein dinners fall on exercise days, veggie dinners on the others.

## Requirements

- Python 3.12 (3.12 for discord.py compatibility), [uv](https://docs.astral.sh/uv/) for the virtualenv, or Docker.
- An Anthropic API key.
- A Discord bot in your server, with two channels (`#coach`, `#nutrition`).
- A Mealie instance reachable from the egress proxy, over plain HTTP (nutritionist only).

## Setup

### 1. Discord

1. In the [Developer Portal](https://discord.com/developers/applications), create an application and add a bot. Copy the bot token.
2. Under *Bot*, enable the **Message Content** intent.
3. Invite the bot with scope `bot` and permissions View Channels, Send Messages, Read Message History, Attach Files.
4. Enable Developer Mode in Discord (*Settings → Advanced*), then right-click to copy your user ID and each channel's ID.

### 2. Mealie (nutritionist)

Create two API tokens at `<MEALIE_URL>/user/profile/api-tokens` (`MEALIE_READ_TOKEN` and `MEALIE_WRITE_TOKEN`). Mealie cannot restrict a token's rights, so both can do everything their user can: the read/write separation is enforced by the bot (the read client only sends GET) and the two tokens can be revoked separately. A gate in front of Mealie could enforce it outside the bot, see `docs/mealie-gate.md`. The endpoints used are documented in `docs/mealie-endpoints.md` (taken from your instance's `/docs`).

### 3. Configuration

```bash
cp .env.example .env
cp data/profile.example.json data/profile.json
```

Fill in `.env`:

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | yes | | Anthropic API access |
| `DISCORD_TOKEN` | yes | | Bot token |
| `ALLOWED_USER_ID` | yes | | The only user the bot answers to (and who can press Confirmer) |
| `COACH_CHANNEL_ID` | yes | | `#coach` channel |
| `NUTRITION_CHANNEL_ID` | for nutritionist | | `#nutrition` channel; the nutritionist is skipped with a warning if this or a Mealie variable is unset |
| `MEALIE_URL` | for nutritionist | | Base URL of your Mealie, reachable from the bot's container. Plain `http://`, no trailing slash (e.g. `http://192.168.1.20:9000`). In Docker the egress proxy makes the request and allows only URLs that start with this value, so the proxy must be able to resolve and reach that host |
| `MEALIE_READ_TOKEN` | for nutritionist | | Token used for recipe search and reading only (the bot's read client refuses any non-GET request; Mealie itself does not restrict the token) |
| `MEALIE_WRITE_TOKEN` | for nutritionist | | Token used only by the Confirmer commit (recipes, meal plan, shopping list) |
| `MEALIE_API_TOKEN` | legacy | | One token for both roles: still works, with a warning |
| `CLAUDE_MODEL` | no | `claude-opus-5-5` | `claude-sonnet-5-5` is the cheaper option |
| `TZ` | no | `Europe/Paris` | Scheduler timezone |
| `PROGRESS_AUTO_DAYS` | no | `0` | `0`: the progress chart is only posted on `!progress`. `N`: also posted automatically when there is new data, at most every N days |
| `PROGRESS_HOUR` | no | `18` | Hour of the automatic progress job |
| `NUTRITION_WEEKLY_HOUR` | no | `10` | Hour of the Sunday nutrition run |
| `EQUIPAGE_TAG` | Docker, no | `latest` | Image tag to pull: `sha-<commit>` or `v1.2.3` to pin |
| `DATA_DIR` | no, without Docker only | `./data` | SQLite database and profile. In Docker it is `/data`, set by the image, and is not read from `.env`: change the volume in `compose.yaml` instead |

Edit `data/profile.json` with your age, height and weight. `.env` and `data/` (except `profile.example.json`) are git-ignored.

The four secrets (`ANTHROPIC_API_KEY`, `DISCORD_TOKEN`, `MEALIE_READ_TOKEN`, `MEALIE_WRITE_TOKEN`) are set in `.env` like the rest, and the file must stay private. Instead of a value, the bot also accepts `NAME_FILE`, a path to a file holding it (for Docker secrets or a secrets manager); it refuses to start if a secret is set both as `NAME` and as `NAME_FILE`, or if the file is empty. In Docker, `compose.yaml` passes the four values from `.env` as environment variables (Compose cannot mount `.env` values as secret files on a read-only container) and sets `HTTPS_PROXY` (and `HTTP_PROXY`) to the egress proxy; outside Docker leave the proxy unset and the bot connects directly.

## Run

### Locally

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt -r requirements-dev.txt
set -a; . ./.env; set +a     # the bot does not read .env itself
.venv/bin/python -m app.bot
```

### Docker / TrueNAS

`compose.yaml` defines two services on two networks:

- `agents` runs the bot on the `internal` network, which has no route to the outside. The container is read-only, runs as uid 1000 without capabilities, and has no published port.
- `egress` is a Squid proxy on both `internal` and `external`: the only way out for `agents`. It allows Discord and Anthropic, plus the Mealie IP and port from `.env`. Its configuration is inlined in `compose.yaml` (the `configs:` block at the bottom), so there is no other file to maintain.

**Everything is in `compose.yaml` and `.env`.** That is what you need in a tool such as Dockge: create a stack, paste `compose.yaml`, paste `.env` (from `.env.example`) and fill it in, then deploy. The only thing outside is the `data/` folder next to them: create it with mode 700 and owner uid 1000 (or point the `./data:/data` volume at a TrueNAS dataset so the database survives updates), and put `profile.json` in it (`data/profile.example.json` is the template).

In `.env`, set the channel IDs, the four secrets and `MEALIE_URL`. The `.env` file holds the secrets: keep it private (`chmod 600`) and out of git. `agents` receives them as environment variables, so anyone who can run `docker inspect` on the NAS can read them.

The image is built by CI and published to `ghcr.io/strattist/equipage` (`linux/amd64` and `linux/arm64`, on every push to `main`), so the NAS needs no git checkout. With Docker Compose directly:

```bash
docker compose pull
docker compose up -d
```

To update, `docker compose pull && docker compose up -d` (in Dockge: update the stack). `EQUIPAGE_TAG` in `.env` pins a tag other than `latest` (`sha-<commit>`, or `v1.2.3` for a tagged release). GitHub creates a new package private: make it public once (the repository's Packages, `equipage`, Package settings) or `docker login ghcr.io` on the NAS with a token that has `read:packages`. To build locally instead of pulling, use `docker compose up -d --build`.

To add a domain to the allowlist, add a line to the `allowed_domains` config in `compose.yaml` (one per line, with a leading dot for subdomains), raise the number at the start of `CONFIG_REVISION` under `egress` (Compose does not recreate a container when only a config's content changes), and redeploy. Changing `MEALIE_URL` in `.env` recreates `egress` by itself.

The stack was checked on a TrueNAS NAS (proxy allowlist, no direct route out, read-only root, no capabilities, healthcheck, Confirmer commit through the proxy): the results are at the end of `docs/nas-runbook.md`. Run the same checklist after changing the stack. CI and Dependabot configuration live under `.github/`.

The healthcheck only reports a status: `restart: unless-stopped` reacts to the process exiting, and outside Swarm Docker does nothing when a container turns `unhealthy`, so the bot is not restarted by it. Watch the status in the TrueNAS UI, restart it by hand (`docker compose restart agents`), or run an autoheal sidecar (not recommended: it needs the Docker socket).

Coach only (no Mealie): leave `MEALIE_URL`, `NUTRITION_CHANNEL_ID` and the two Mealie tokens empty in `.env`. The nutritionist is skipped with a warning and Squid keeps Mealie blocked.

Backups: take a periodic ZFS snapshot of the dataset holding `data/`, or run a cron job such as `sqlite3 data/agents.sqlite3 ".backup '<path>'"` (a nightly copy to another dataset is a good default).

An optional gate in front of Mealie (an extra check on Mealie writes) is not built.

## Tests

```bash
.venv/bin/python -m pytest
```

Pure logic (meal rules, tools, Mealie client against a mocked server, commit, button logic) is covered. Live Discord and API behavior is verified by hand, following the last task of each plan.

## Documentation

| File | What it covers |
|---|---|
| `docs/superpowers/specs/2026-11-17-coach-design.md` | Coach and bot foundation: goals, decisions, language policy |
| `docs/superpowers/specs/2026-11-17-nutritionist-design.md` | Nutritionist: rules, confirmation flow, Mealie integration |
| `docs/mealie-gate.md` | Design (not built) of a proxy that would enforce read/write separation in front of Mealie |
| `docs/superpowers/plans/2026-11-17-coach-agent.md` | Task-by-task plan for the foundation and the coach |
| `docs/superpowers/plans/2026-11-17-nutritionist-agent.md` | Task-by-task plan for the nutritionist (builds on the coach plan) |
| `docs/security.md` | Threats and controls (where each lives, how to verify it), known gaps, and the manual Discord checklist |
| `docs/nas-runbook.md` | Checklist to verify the Docker stack on the NAS, with the expected result of each check |
| `.github/` | CI workflow (`workflows/ci.yml`), image publishing (`workflows/publish.yml`) and Dependabot configuration (`dependabot.yml`) |
| `history/month1.md`, `history/month2.md` | The coaching history that seeds the profile and the weekly structure |

To understand the code, start with `app/runtime.py` (`Agent`, `run_agent`), then `app/coach.py` and `app/nutritionist.py`, then `app/bot.py`.
