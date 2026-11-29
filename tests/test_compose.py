"""Static guards on compose.yaml, the Squid config and the secret handling.

There is no Docker in CI: these tests only read the files. They cannot prove the stack
starts, which is checked on the NAS.
"""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SECRET_NAMES = [
    "ANTHROPIC_API_KEY",
    "DISCORD_TOKEN",
    "MEALIE_READ_TOKEN",
    "MEALIE_WRITE_TOKEN",
    "MEALIE_API_TOKEN",
]
COMPOSE_SECRETS = [
    "ANTHROPIC_API_KEY",
    "DISCORD_TOKEN",
    "MEALIE_READ_TOKEN",
    "MEALIE_WRITE_TOKEN",
]


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((ROOT / "compose.yaml").read_text())


@pytest.fixture(scope="module")
def agents(compose):
    return compose["services"]["agents"]


@pytest.fixture(scope="module")
def squid_conf(compose):
    return compose["configs"]["squid_conf"]["content"]


@pytest.fixture(scope="module")
def allowed_domains(compose):
    return compose["configs"]["allowed_domains"]["content"]


def directives(text):
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


@pytest.fixture(scope="module")
def egress(compose):
    return compose["services"]["egress"]


def test_agents_is_locked_down(agents):
    assert agents["read_only"] is True
    assert agents["cap_drop"] == ["ALL"]
    assert "cap_add" not in agents
    assert "no-new-privileges:true" in agents["security_opt"]
    assert agents["pids_limit"]
    assert agents["mem_limit"]
    assert agents["cpus"]


def test_agents_runs_as_a_numeric_non_root_user(agents):
    uid, _, gid = str(agents["user"]).partition(":")
    assert uid.isdigit() and uid != "0"
    assert gid.isdigit() and gid != "0"


def test_agents_writes_only_to_data_and_tmpfs(agents):
    assert "/tmp" in agents["tmpfs"]
    assert "./data:/data" in agents["volumes"]


def test_agents_publishes_no_port_and_sits_on_the_internal_network_only(agents):
    assert "ports" not in agents
    assert agents["networks"] == ["internal"]


def test_agents_reaches_the_internet_only_through_egress(agents):
    env = agents["environment"]
    assert env["HTTPS_PROXY"] == "http://egress:3128"
    assert env["HTTP_PROXY"] == "http://egress:3128"
    assert env["NO_PROXY"] == "egress,localhost"
    assert "egress" in agents["depends_on"]


def test_agents_gets_secrets_from_env_by_interpolation(agents, compose):
    env = agents["environment"]
    # Compose cannot mount `.env` values as secret files on a read-only service (it
    # refuses to create the container), so they are plain variables read from `.env`.
    assert "secrets" not in agents
    assert "secrets" not in compose
    assert env["ANTHROPIC_API_KEY"].startswith("${ANTHROPIC_API_KEY:?")
    assert env["DISCORD_TOKEN"].startswith("${DISCORD_TOKEN:?")
    assert env["MEALIE_READ_TOKEN"] == "${MEALIE_READ_TOKEN:-}"
    assert env["MEALIE_WRITE_TOKEN"] == "${MEALIE_WRITE_TOKEN:-}"
    assert not [key for key in env if key.endswith("_FILE")]
    assert "MEALIE_API_TOKEN" not in env


def test_no_secret_value_is_written_in_compose(compose):
    text = (ROOT / "compose.yaml").read_text()
    for name in SECRET_NAMES:
        for line in text.splitlines():
            if line.strip().startswith(f"{name}:"):
                assert "${" + name in line


def test_agents_does_not_load_the_whole_env_file(agents):
    # Only the variables the bot reads are passed, not everything that is in `.env`.
    assert "env_file" not in agents


def test_agents_settings_come_from_env_by_interpolation(agents):
    env = agents["environment"]
    for name in ("ALLOWED_USER_ID", "COACH_CHANNEL_ID"):
        assert env[name].startswith("${" + name + ":?")
    for name in (
        "NUTRITION_CHANNEL_ID",
        "MEALIE_URL",
        "CLAUDE_MODEL",
        "PROGRESS_AUTO_DAYS",
        "PROGRESS_HOUR",
        "NUTRITION_WEEKLY_HOUR",
    ):
        assert env[name] == "${" + name + ":-}"


def test_internal_network_has_no_route_out(compose):
    assert compose["networks"]["internal"]["internal"] is True
    assert not compose["networks"]["external"].get("internal")


def test_egress_is_pinned_and_locked_down(egress):
    assert re.fullmatch(r"ubuntu/squid:[\w.\-]+@sha256:[0-9a-f]{64}", egress["image"])
    assert "ports" not in egress
    assert "no-new-privileges:true" in egress["security_opt"]
    assert egress["cap_drop"] == ["ALL"]
    assert egress["pids_limit"]
    assert egress["mem_limit"]
    assert egress["restart"] == "unless-stopped"


def test_egress_capabilities_are_the_minimum_squid_needs(egress):
    # Verified by running the stack: Squid needs these to drop to `proxy`, and its root
    # `tail` needs DAC_READ_SEARCH to read the 640 logs. Anything more needs a reason.
    assert sorted(egress["cap_add"]) == ["CHOWN", "DAC_READ_SEARCH", "SETGID", "SETUID"]


def test_agents_image_is_published_to_ghcr(agents):
    assert re.fullmatch(
        r"ghcr\.io/strattist/equipage:\$\{EQUIPAGE_TAG:-latest\}", agents["image"]
    )
    assert agents["build"] == "."


def test_squid_logs_to_files_not_dev_stdout(squid_conf):
    # The proxy user cannot open /dev/stdout: Squid refuses to start.
    assert not [line for line in directives(squid_conf) if "/dev/std" in line]


def test_egress_is_recreated_when_the_mealie_address_changes(egress):
    # Compose does not recreate a container when only a config's content changes.
    assert egress["environment"]["CONFIG_REVISION"].endswith("${MEALIE_URL:-}")


def test_egress_bridges_both_networks(egress):
    assert sorted(egress["networks"]) == ["external", "internal"]


def test_egress_config_comes_from_inline_configs(egress, compose):
    targets = {c["source"]: c["target"] for c in egress["configs"]}
    assert targets == {
        "squid_conf": "/etc/squid/squid.conf",
        "allowed_domains": "/etc/squid/allowed-domains.txt",
    }
    assert "volumes" not in egress  # no file next to compose.yaml is needed
    for name in targets:
        assert compose["configs"][name]["content"].strip()


def test_squid_config_ends_with_deny_all(squid_conf):
    lines = directives(squid_conf)
    http_access = [line for line in lines if line.startswith("http_access")]
    assert http_access[-1] == "http_access deny all"
    assert "http_access allow all" not in lines


def test_squid_domain_acl_disables_reverse_lookups(squid_conf):
    # Without -n, a CONNECT to a raw IP is matched on the IP's PTR record, which
    # the owner of that IP controls: it could be made to read like x.discord.com.
    acls = [
        line
        for line in directives(squid_conf)
        if line.startswith("acl allowed_domains ")
    ]
    assert acls == ['acl allowed_domains dstdomain -n "/etc/squid/allowed-domains.txt"']


def test_squid_only_allows_urls_starting_with_mealie_url(squid_conf):
    lines = directives(squid_conf)
    # `$$` is a literal `$` for Compose. The boundary after the URL stops
    # http://host:9000@evil.example/ and http://host:90001/ from matching.
    assert (
        "acl mealie url_regex -i ^${MEALIE_URL:-http://mealie.invalid}(/|$$)" in lines
    )
    allows = [line for line in lines if line.startswith("http_access allow")]
    assert allows == [
        "http_access allow CONNECT allowed_domains",
        "http_access allow mealie",
    ]


def test_squid_allowlist_names_only_the_known_domains(allowed_domains):
    assert directives(allowed_domains) == [
        ".discord.com",
        ".discord.gg",
        "api.anthropic.com",
    ]


def test_gitignore_ignores_env_and_secret_files():
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in lines
    assert "secrets/*" in lines


def test_env_example_lists_every_setting_compose_reads():
    active = {
        line.split("=", 1)[0].strip()
        for line in (ROOT / ".env.example").read_text().splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }
    assert {
        "ALLOWED_USER_ID",
        "COACH_CHANNEL_ID",
        "NUTRITION_CHANNEL_ID",
        "MEALIE_URL",
        *COMPOSE_SECRETS,
    } <= active


def _env_example_names():
    active, commented = set(), set()
    for line in (ROOT / ".env.example").read_text().splitlines():
        match = re.match(r"(#\s*)?([A-Z][A-Z0-9_]*)=", line)
        if match:
            (commented if match.group(1) else active).add(match.group(2))
    return active, commented


def test_env_example_matches_what_compose_reads():
    text = (ROOT / "compose.yaml").read_text()
    used = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", text))
    active, commented = _env_example_names()
    # Every variable compose takes from `.env` is documented (active or commented out)...
    assert used <= active | commented, sorted(used - active - commented)
    # ...and nothing active in the example is ignored by compose.
    assert active <= used, sorted(active - used)


def test_env_example_holds_no_secret_value():
    for line in (ROOT / ".env.example").read_text().splitlines():
        name, _, value = line.partition("=")
        if name.strip() in SECRET_NAMES:
            assert value.strip() == ""
