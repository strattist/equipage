# Secrets

Docker mounts each file in this folder under `/run/secrets/` in the `agents` container,
and the bot reads them through the `*_FILE` variables set in `compose.yaml`. The files
themselves are git-ignored; only this README is tracked.

Create one file per secret. Each holds the bare value: no `NAME=` prefix, no quotes, no
trailing spaces (a final newline is fine).

| File                 | Content                                              |
| -------------------- | ---------------------------------------------------- |
| `anthropic_api_key`  | the Anthropic API key                                |
| `discord_token`      | the Discord bot token                                |
| `mealie_read_token`  | the Mealie token of the read-only user               |
| `mealie_write_token` | the Mealie token of the user that may write recipes  |

Make them private and readable by the container. Docker mounts each file with the host
owner and mode, and the container runs as uid 1000: a `600` file owned by your login user
(usually not uid 1000, for example on TrueNAS) cannot be read by the bot, which then exits
with `Cannot read ..._FILE (...): Permission denied`. So give the files to uid 1000 and
keep them private:

```sh
chmod 600 secrets/anthropic_api_key secrets/discord_token \
          secrets/mealie_read_token secrets/mealie_write_token
sudo chown 1000:1000 secrets/anthropic_api_key secrets/discord_token \
                     secrets/mealie_read_token secrets/mealie_write_token
```

Do not also put these values in `.env`: the bot refuses to start when a secret is set both
directly and through its `*_FILE` variable.
