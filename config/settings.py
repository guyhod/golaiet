"""Django settings. Everything that differs between machines comes from the
environment (.env at the repo root via python-dotenv), so the same tree runs
as host processes on the Mac, in docker compose there, and in docker compose
on a host. What .env holds, by name, is in .env.template and docs/ops/HOST.md."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-insecure-key")
DEBUG = os.getenv("DJANGO_DEBUG", "true").lower() == "true"
ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
# The HTTPS address the dashboard is reached at from outside. Cloudflare ends TLS and the request reaches
# Django over plain HTTP, so a form posted from that page (the admin's login) has an origin Django does not
# take for its own, and is refused as a forgery unless the address is named here.
CSRF_TRUSTED_ORIGINS = [origin for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if origin]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "scheduler",
    "chat",
    "agent",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "golaiet"),
        "USER": os.getenv("DB_USER", "golaiet"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "5435"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

# A login lasts this long after the last day it was used (api/access.py renews it), on the dashboard and in the admin.
SESSION_COOKIE_AGE = 30 * 24 * 3600

LANGUAGE_CODE = "en-us"
# Guy's clock: cron schedules and admin display. DB timestamps are stored UTC.
TIME_ZONE = os.getenv("DJANGO_TIME_ZONE", "Asia/Jerusalem")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Where dumps of the database are written (backup_db, the nightly job). In docker compose this is
# the mounted backup folder; empty, the command asks for a folder and the job fails saying so.
BACKUP_DIR = os.getenv("BACKUP_DIR", "")
# The secret two machines of Guy's share so that one can hand the other its whole database
# (api/dump.py serves, pull_db fetches). Unset, this side serves no dump and pulls from no address.
DUMP_TOKEN = os.getenv("DUMP_TOKEN", "")
# An address outside the stack that the heartbeat calls every half hour, so that a service there can
# tell Guy when the calls stop. Whoever holds it can keep that alarm quiet: it is never logged.
HEARTBEAT_PING_URL = os.getenv("HEARTBEAT_PING_URL", "")

# The HTTPS address other agents reach the door at (chat/door.py), with no path. Set, an agent can sign in
# through the browser (chat/signin.py); empty, it is let in by a code or by a token made by hand.
DOOR_URL = os.getenv("DOOR_URL", "").rstrip("/")

# --- Telegram (the presence of both values is the switch; no separate flag) ---
# Where the Bot API lives. The end-to-end stack points it at tests/e2e/fake_telegram.py.
TELEGRAM_API_BASE = os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# --- Claude headless agent ---
CLAUDE_BIN = os.getenv("CLAUDE_BIN", "claude")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "sonnet")
# The conversation can run on a stronger model than the collectors: it dates and files what Guy
# reports about his own life, where a wrong day is a wrong record.
CLAUDE_REPLY_MODEL = os.getenv("CLAUDE_REPLY_MODEL", CLAUDE_MODEL)
# Guy's Obsidian vault, for the one tool that writes there (add_note). Empty: the tool refuses.
VAULT_DIR = os.getenv("VAULT_DIR", "")
AGENT_TIMEOUT_SEC = int(os.getenv("AGENT_TIMEOUT_SEC", "900"))
# Where the CLI keeps its own state (session store, settings). Pointed at a
# directory of our own so a session never loads this machine's user-level
# plugins, hooks and MCP servers: measured 2026-10-09, the same tool-calling
# probe took 27 s and 67k input tokens with the host config, 4 s and 50k with
# an empty one. In docker compose this is the claude_state volume.
CLAUDE_CONFIG_DIR = os.getenv("CLAUDE_CONFIG_DIR", str(BASE_DIR / ".claude-state"))
# Per-run MCP config files land here (gitignored).
AGENT_RUNS_DIR = BASE_DIR / "agent" / "runs"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "apscheduler": {"level": "WARNING"},
        # httpx logs full request URLs at INFO, and the Telegram URL carries the bot token.
        "httpx": {"level": "WARNING"},
    },
}
