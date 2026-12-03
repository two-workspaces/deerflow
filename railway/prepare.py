"""Gets DeerFlow's Gateway ready on Railway before it starts, on every boot:

1. checks the template's variables (admin login, model key, secrets);
2. writes config.yaml from upstream's config.example.yaml (pinned with the image) and those
   variables: one OpenAI-compatible model entry per LLM_MODEL, the bash tool removed, host
   bash off, local sign-up closed unless ALLOW_SIGNUP=true, Tavily search when its key is set;
3. asks the model provider whether the key is accepted;
4. creates the first admin from ADMIN_EMAIL/ADMIN_PASSWORD (only while there is none), or
   resets that admin's password when ADMIN_PASSWORD_RESET=true.

Any problem the deployer has to fix is written to /tmp/railway-notice.txt and the script
exits 3; the entrypoint then serves that text as a notice page instead of crash-looping."""
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

NOTICE = Path("/tmp/railway-notice.txt")
HOME = Path(os.environ["DEER_FLOW_HOME"])
CONFIG = Path(os.environ["DEER_FLOW_CONFIG_PATH"])
EXTENSIONS = Path(os.environ["DEER_FLOW_EXTENSIONS_CONFIG_PATH"])
EXAMPLE = Path("/app/railway/config.example.yaml")
OPENROUTER = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"


def stop(msg: str) -> None:
    NOTICE.write_text(msg.strip() + "\n")
    print(f"railway: {msg.strip()}", file=sys.stderr, flush=True)
    sys.exit(3)


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def truthy(name: str) -> bool:
    return env(name).lower() in ("1", "true", "yes", "on")


# ── 0. memory ───────────────────────────────────────────────────────────────
MIN_MEMORY = 900_000_000  # the 1 GB setting, with room for how Railway reports it


def check_memory() -> None:
    # A research run reads pages through Node (Readability.js), on top of a ~400 MB Gateway:
    # at 0.5 GB the kernel kills it mid-run. Say so up front instead.
    try:
        raw = Path("/sys/fs/cgroup/memory.max").read_text().strip()
    except OSError:
        return
    if raw.isdigit() and int(raw) < MIN_MEMORY:
        stop(f"The Gateway has {int(raw) // 1_048_576} MB of memory and needs 1 GB: a research run "
             "goes past 0.5 GB and gets killed. Raise the Gateway service's memory limit to 1 GB or "
             "more (Settings, Resource limits), then redeploy.")


# ── 1. variables ────────────────────────────────────────────────────────────
def check_variables() -> tuple[str, str]:
    from email_validator import EmailNotValidError, validate_email

    email, password = env("ADMIN_EMAIL"), env("ADMIN_PASSWORD")
    try:
        email = validate_email(email, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        stop(f"ADMIN_EMAIL {email!r} is not an email address DeerFlow accepts ({exc}). "
             "Set ADMIN_EMAIL on the Gateway service to the address you will sign in with, then redeploy.")
    if len(password) < 12:
        stop("ADMIN_PASSWORD is shorter than 12 characters. Set a longer one on the Gateway "
             "service (or restore the generated value), then redeploy.")
    if len(env("AUTH_JWT_SECRET")) < 32:
        stop("AUTH_JWT_SECRET is missing or shorter than 32 characters. Restore the generated value "
             "on the Gateway service, then redeploy.")
    if not env("LLM_API_KEY"):
        stop("LLM_API_KEY is empty. DeerFlow needs a model to think with: paste an OpenRouter key "
             "(https://openrouter.ai/keys) into LLM_API_KEY on the Gateway service, or set "
             "LLM_BASE_URL and LLM_MODEL for another OpenAI-compatible provider, then redeploy.")
    return email, password


# ── 2. config.yaml ──────────────────────────────────────────────────────────
def model_ids() -> list[str]:
    ids = [m.strip() for m in env("LLM_MODEL", DEFAULT_MODEL).split(",") if m.strip()]
    return ids or [DEFAULT_MODEL]


def write_config() -> None:
    cfg = yaml.safe_load(EXAMPLE.read_text())
    base = env("LLM_BASE_URL", OPENROUTER).rstrip("/")
    models = []
    for i, mid in enumerate(model_ids()):
        models.append({
            "name": "default" if i == 0 else f"model-{i + 1}",
            "display_name": mid,
            "use": "langchain_openai:ChatOpenAI",
            "model": mid,
            "api_key": "$LLM_API_KEY",
            "base_url": base,
            "request_timeout": 600.0,
            "max_retries": 2,
            "max_tokens": int(env("LLM_MAX_TOKENS", "8192")),
            "supports_vision": truthy("LLM_SUPPORTS_VISION"),
        })
    cfg["models"] = models

    # No shell for the agent: LocalSandboxProvider is not an isolation boundary, so upstream
    # keeps host bash off by default. The tool entry is removed too, so nothing can turn it on.
    cfg["tools"] = [t for t in cfg.get("tools") or [] if t.get("group") != "bash" and t.get("name") != "bash"]
    cfg["tool_groups"] = [g for g in cfg.get("tool_groups") or [] if g.get("name") != "bash"]
    cfg.setdefault("sandbox", {})["allow_host_bash"] = False
    cfg["sandbox"]["use"] = "deerflow.sandbox.local:LocalSandboxProvider"

    if env("TAVILY_API_KEY"):
        for t in cfg["tools"]:
            if t.get("name") == "web_search":
                t["use"] = "deerflow.community.tavily.tools:web_search_tool"

    cfg.setdefault("auth", {}).setdefault("local", {})["allow_registration"] = truthy("ALLOW_SIGNUP")
    cfg.setdefault("deployment", {})["multi_instance"] = False

    CONFIG.write_text("# Written by /app/railway/prepare.py on every boot; edit the Railway variables instead.\n"
                      + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True))

    if not EXTENSIONS.exists():
        # MCP servers and skills state, edited from the UI; kept on the volume.
        EXTENSIONS.write_text(json.dumps({"mcpServers": {}, "skills": {}}, indent=2) + "\n")


# ── 3. model key ────────────────────────────────────────────────────────────
def get(url: str, key: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "User-Agent": "deerflow-railway"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def check_key() -> None:
    base = env("LLM_BASE_URL", OPENROUTER).rstrip("/")
    key = env("LLM_API_KEY")
    try:
        if "openrouter.ai" in base:
            status, _ = get(f"{base}/key", key)
            if status in (401, 403):
                stop(f"OpenRouter refused LLM_API_KEY (HTTP {status}). Paste a working key from "
                     "https://openrouter.ai/keys into LLM_API_KEY on the Gateway service, then redeploy.")
            status, body = get(f"{base}/models", key)
            if status == 200:
                known = {m["id"] for m in json.loads(body).get("data", [])}
                missing = [m for m in model_ids() if m not in known]
                if missing:
                    stop(f"OpenRouter has no model called {', '.join(missing)}. Set LLM_MODEL on the "
                         "Gateway service to model ids from https://openrouter.ai/models (comma-separated, "
                         "the first is the default), then redeploy.")
        else:
            status, _ = get(f"{base}/models", key)
            if status in (401, 403):
                stop(f"{base} refused LLM_API_KEY (HTTP {status}). Check LLM_API_KEY and LLM_BASE_URL on the "
                     "Gateway service, then redeploy.")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        # The provider being unreachable for a moment must not take the app down.
        print(f"railway: could not check the model key against {base} ({exc}); starting anyway", flush=True)


# ── 4. admin ────────────────────────────────────────────────────────────────
async def ensure_admin(email: str, password: str) -> None:
    from app.gateway.auth.password import hash_password
    from app.gateway.auth.repositories.sqlite import SQLiteUserRepository
    from deerflow.config import get_app_config
    from deerflow.persistence.engine import close_engine, get_session_factory, init_engine_from_config
    from deerflow.persistence.user.model import UserRow
    from sqlalchemy import select

    from app.gateway.auth.local_provider import LocalAuthProvider

    await init_engine_from_config(get_app_config().database)
    try:
        repo = SQLiteUserRepository(get_session_factory())
        provider = LocalAuthProvider(repo)
        if await provider.count_admin_users() == 0:
            if await repo.get_user_by_email(email) is not None:
                stop(f"{email} is already a regular user, so it can't become the first admin. Set ADMIN_EMAIL "
                     "on the Gateway service to another address, then redeploy.")
            user = await provider.create_first_admin(email=email, password=password)
            print(f"railway: created the admin account {user.email if user else email}", flush=True)
            return
        if truthy("ADMIN_PASSWORD_RESET"):
            async with get_session_factory()() as session:
                row = (await session.execute(select(UserRow).where(UserRow.system_role == "admin").limit(1))).scalar_one()
            admin = await repo.get_user_by_id(row.id)
            admin.password_hash = hash_password(password)
            admin.token_version += 1
            admin.needs_setup = False
            await repo.update_user(admin)
            print(f"railway: ADMIN_PASSWORD_RESET is on: {admin.email} now signs in with ADMIN_PASSWORD "
                  "(turn ADMIN_PASSWORD_RESET off again)", flush=True)
        else:
            print("railway: an admin already exists; ADMIN_EMAIL/ADMIN_PASSWORD were only used on the first boot", flush=True)
    finally:
        await close_engine()


def main() -> None:
    NOTICE.unlink(missing_ok=True)
    HOME.mkdir(parents=True, exist_ok=True)
    check_memory()
    email, password = check_variables()
    write_config()
    check_key()
    asyncio.run(ensure_admin(email, password))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # anything unexpected: show it instead of crash-looping
        import traceback
        traceback.print_exc()
        stop(f"DeerFlow could not get ready: {type(exc).__name__}: {exc}. The Gateway deploy logs have the details.")
