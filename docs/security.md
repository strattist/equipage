# Security

What this project defends against, which control does it, where that control lives, and
how to check it. It also lists what is **not** done yet, so you do not trust a control
that does not exist.

The design is in `docs/superpowers/specs/2026-11-23-structured-interface-and-hardening-design.md`;
the checks on the NAS are in `docs/nas-runbook.md`.

## Status

| Phase | What | State |
| --- | --- | --- |
| 1 | Pull-based coach: no scheduled check-in, progress on demand | Built |
| 2 | Read-only database connection for model reads, Mealie reader/writer split and token split, output validators | Built |
| 3 | Structured interface: slash commands, buttons and selects instead of free chat; single-shot planners; models with no write tools | **Dropped for now** (decision of 2026-11-29): free chat in the two channels stays. The design is kept in the spec and can be revisited |
| 4 | Container and network hardening | Built and checked on the NAS |
| 5 | This document and the Discord checklist | This file |

Phase 3 is not planned, so the two Discord channels take free text from the allowed user,
the Message Content intent is on, and the models have tools that write to SQLite. These are
accepted risks, listed under "Known gaps" with what limits them.

## What the app protects

- **The NAS and the LAN**: a compromised bot must not become a foothold.
- **The secrets**: the Anthropic key, the Discord bot token, the Mealie tokens.
- **Your Mealie data**: recipes, meal plans, shopping lists.
- **Your training and meal data** in SQLite (`data/agents.sqlite3`) and `data/profile.json`.
- **Your Anthropic bill**.

There is one user, set by `ALLOWED_USER_ID`. Everyone else is an attacker or an accident.

## Threats and controls

| Threat | Control | Where | How to verify |
| --- | --- | --- | --- |
| **Prompt injection through a Mealie recipe** (text imported from the web tells the model to do something) | The model reads Mealie with a client that only sends `GET`; nothing is written to Mealie until you press **Confirmer**, which shows the whole table first; stored text is bounded and may not contain links, markdown links or mentions | `app/mealie.py` (`MealieReader`), `app/meals/commit.py`, `app/validate.py`, `app/bot.py` (`ConfirmView`) | `pytest tests/test_mealie.py tests/test_validate.py tests/test_commit.py`; read the table before you press Confirmer |
| **The model changes the database it should only read** | Every model read goes through a read-only SQLite connection (`mode=ro` plus `PRAGMA query_only`) | `app/db.py` (`connect_ro`) | `pytest tests/test_db.py tests/test_read_paths.py` |
| **A leaked Mealie token does more than intended** | Two tokens: the read one is only used by the model's recipe search, the write one only by the Confirmer commit. Mealie cannot give them different rights, so the split is enforced by the bot, not by Mealie | `app/config.py` (`mealie_token`), `app/nutritionist.py` (`mealie_reader`, `mealie_writer`) | `pytest tests/test_nutritionist_tools.py` (reader cannot write); revoke a token in Mealie to test rotation |
| **Someone else drives the bot** (another Discord user, or a hijacked account) | Only `ALLOWED_USER_ID` is answered, and only that user can press **Confirmer**. A hijacked account of yours is not covered (see Known gaps) | `app/bot.py` (`on_message`, `ConfirmView`) | `pytest tests/test_bot_helpers.py`; send a message from another account: the log shows `Ignoring messages from user ...` |
| **Leaked Discord bot token** | Public Bot off, minimal channel permissions, rotation (see the checklist). The token reaches the container as an environment variable | Discord Developer Portal; `compose.yaml` | Portal settings; `docker inspect` shows the variable, so keep Docker access private |
| **Malicious or compromised dependency, or code execution in the container** | Dependencies locked with hashes and installed with `--require-hashes`; base image pinned by digest; `pip-audit` and `hadolint` in CI; Dependabot; read-only root filesystem; no capabilities; `no-new-privileges`; non-root user; pid, memory and CPU limits | `requirements.txt`, `Dockerfile`, `compose.yaml`, `.github/workflows/ci.yml` | `pytest tests/test_requirements.py tests/test_dockerfile.py tests/test_compose.py`; runbook checks 6 and 7 |
| **The container reaches the LAN or sends data out** | `agents` is on an `internal: true` network with no route out. Its only way out is the `egress` Squid proxy, which allows Discord, `api.anthropic.com` and URLs that start with `MEALIE_URL`, and denies everything else. The proxy ignores reverse DNS (`dstdomain -n`). DNS does not resolve outside names (Docker 26+) | `compose.yaml` (the `squid_conf` and `allowed_domains` configs) | Runbook check 5; `docker logs <project>-egress-1` shows `TCP_DENIED` for anything else |
| **A stolen or leaked secret file** | `.env` holds the secrets: `chmod 600`, git-ignored, excluded from the image | `.gitignore`, `.dockerignore` | `git check-ignore .env`; `ls -l .env` |
| **A runaway model loop burns money** | `max_tokens` is capped per call, and the tool loop is capped at 20 model calls per message; when it is reached the bot says so. The Anthropic workspace spend limit (you set it, see the checklist) is the last line | `app/runtime.py` (`MAX_TOKENS`, `MAX_ITERATIONS`) | `pytest tests/test_runtime.py`; Anthropic Console, usage and limits |
| **The bot silently stops** | A heartbeat every 60 seconds while Discord is connected; the Docker healthcheck turns `unhealthy` after the heartbeat is older than 180 seconds. It is only a status: nothing restarts the bot for you | `app/health.py`, `app/bot.py` (`heartbeat_job`), `Dockerfile` | Runbook check 8 |
| **Data loss** | Back up the SQLite file nightly: a ZFS snapshot of the dataset, or `sqlite3 data/agents.sqlite3 ".backup '<path>'"` from a cron job | Your NAS | Restore a copy once and open it |

## Known gaps

Accepted for now. Several would be closed by phase 3 (the structured interface), which is
dropped for now; its design stays in the spec if you want it later.

1. **Free text is accepted.** Anyone who controls your Discord account can type
   instructions to the agents in `#coach` and `#nutrition`. What limits it: only
   `ALLOWED_USER_ID` is answered, the channels are private (see the checklist), and a
   hijacked account still cannot write to Mealie without pressing **Confirmer**.
2. **The models have write tools.** Reads are read-only, but the coach and the
   nutritionist can still call tools that write to SQLite (log a session, update the
   profile, set the fridge, edit the draft). Mealie is different: writes happen only after
   you press **Confirmer**. A prompt injection can therefore still change local data, but not
   Mealie. Keep backups (see the controls table) so local data can be restored.
3. **The Message Content intent is on**, because the bot reads message text. It stays on
   while chat stays.
4. **No daily cap on model calls.** Each message is capped (20 model calls) but the number
   of messages is not. Set a spend limit on your Anthropic workspace. Until then, the cap is
   the prepaid credit balance, with auto-reload off (see the results below). A daily cap was
   considered and not built.
5. **Secrets are environment variables in the container**, not files, so anyone with Docker
   access on the NAS can read them with `docker inspect`. Compose cannot mount `.env` values
   as secret files on a read-only service. The bot also accepts `NAME_FILE` if you want to
   move to Docker secret files later.
6. **Mealie tokens have equal rights.** Mealie cannot restrict a token, so a leaked read token
   can still write. An optional gate in front of Mealie is documented in `docs/mealie-gate.md`
   and not built.
7. **Mealie is reached over plain HTTP** on the LAN.
8. **One SQLite file** holds everything the bot knows.
9. **The `egress` container is not read-only** and adds back a few capabilities Squid needs
   (`SETUID`, `SETGID`, `CHOWN`, `DAC_READ_SEARCH`). It has no published port and an
   allowlist, but it is less locked down than `agents`.

## Discord checklist (manual)

Do this once, then after any change of server or bot. None of it is enforced by the code.

**Server**
- [ ] The server is private: no public invite link, no Discovery, no community features you
      do not use. Only you, and the bot, are in it.
- [ ] The two channels (`#coach`, `#nutrition`) are private to you and the bot. Under the
      channel's *Permissions*, deny `@everyone` *View Channel* and allow only your role and
      the bot. Check *Advanced permissions* for overrides that re-allow someone.
- [ ] You need *Send Messages* there, since you talk to the agents by chat. No one else
      should have it.

**The bot**
- [ ] *Developer Portal → Bot → Public Bot* is **off**, so nobody else can add the bot to
      another server.
- [ ] The bot's role has **no Administrator** permission and none of *Manage Server*,
      *Manage Roles*, *Manage Channels*, *Mention Everyone*. It needs only *View Channels*,
      *Send Messages*, *Read Message History* and *Attach Files*.
- [ ] *Message Content intent* is on (the bot reads your messages). The other privileged
      intents (*Presence*, *Server Members*) stay off.
- [ ] The OAuth2 invite uses only scope `bot` and those four permissions.

**Accounts**
- [ ] Two-factor authentication on your Discord account, on the Anthropic account, and on
      GitHub.
- [ ] A separate Anthropic API key for this app, and a **monthly spend limit** on its
      workspace (Anthropic Console).

**Token rotation** (do it if a token may have leaked, a screenshot, a pasted `.env`, a public
commit)
1. Discord: *Developer Portal → Bot → Reset Token*. The old token stops working at once.
2. Put the new value in the stack's `.env` (`DISCORD_TOKEN=`), keep the file at `chmod 600`.
3. Redeploy the stack so `agents` is recreated. Check `docker logs <project>-agents-1` for
   `Logged in as`.
4. The same steps apply to `ANTHROPIC_API_KEY` (Anthropic Console, create a new key, delete
   the old one) and to the Mealie tokens (Mealie, your profile, API tokens: delete and
   create).

## Checking it yourself

- **Code and config guards**: `.venv/bin/python -m pytest -q`. The compose, Dockerfile and
  lock-file tests read the files; they cannot prove a container behaves a certain way.
- **Behavior on the NAS**: the nine checks of `docs/nas-runbook.md`. Re-run them after any
  change to `compose.yaml`, the Squid config or the image. The results of the last run are at
  the end of that file.
- **Dependencies**: CI runs `pip-audit` on the locked requirements; Dependabot opens pull
  requests for updates. Merge the security ones soon.
- **The proxy**: `docker logs <project>-egress-1 | grep TCP_DENIED` shows what was refused.
  Something legitimate in there means the allowlist needs a domain; something you do not
  recognise deserves a look.

## Learning more

- OWASP Top 10 for LLM Applications: <https://genai.owasp.org/llm-top-10/>. Read the entries on
  *prompt injection*, *excessive agency* and *unbounded consumption*: they are the threats
  behind the first, second and fifth rows above.
- CIS Docker Benchmark: <https://www.cisecurity.org/benchmark/docker>. The container settings
  here (read-only root, dropped capabilities, no new privileges, resource limits, no
  published ports) come from the same ideas.
- Docker's security documentation: <https://docs.docker.com/engine/security/>.
- Squid's access control documentation, for the `acl` and `http_access` rules in
  `compose.yaml`: <http://www.squid-cache.org/Doc/config/acl/>.

## Results of the manual checklist

Reported by the user on 2026-11-29; none of it was verified by the assistant. Update this
table when something changes.

| Item | Result |
| --- | --- |
| Server private | Done |
| Channels private to the user and the bot | Done |
| Public Bot off | Done (the bot is private) |
| Bot has no Administrator permission, only the four listed permissions | Done: the bot has only *View Channels*, *Send Messages*, *Read Message History* and *Attach Files* |
| Message Content intent | On, as the code needs today (the bot connects, so the intent is enabled) |
| Two-factor authentication | Discord: enabled. Anthropic: through the Google account sign-in. GitHub: passkey |
| Anthropic spend limit | **Not set.** Deferred: the default workspace is used for now. Accepted risk: credits are prepaid and auto-reload is off, so the balance is the cap. Later: create a workspace with its own spend limit and its own API key for this bot |
| Token rotation | Discord bot token replaced and the stack redeployed with the new one: the bot logged in and worked (done earlier, about two days after the first test run). Not tested: `ANTHROPIC_API_KEY` and the Mealie tokens |
