"""Configuration management — stores API key encrypted in ~/.datalegion/."""

from __future__ import annotations

import base64
import getpass
import hashlib
import os
import platform
import sys
import tomllib
from pathlib import Path

import tomli_w
from cryptography.fernet import Fernet, InvalidToken
from loguru import logger

CONFIG_DIR = Path(os.environ.get("LEGION_CONFIG_DIR", Path.home() / ".datalegion"))
CONFIG_FILE = CONFIG_DIR / "config.toml"

_DEFAULTS: dict[str, object] = {
    "api_base_url": "https://api.datalegion.ai",
    "api_key": "",
    "default_output": "json",  # json | table | raw
    "install_method": "",  # brew | github | git | pip
    "device_id": "",  # random name for this machine's login key (see login.new_device_id)
    "sandbox": False,  # sample records, no credits (see client.SANDBOX_PATHS)
    "retries": 0,  # tries again after a 429, a 503 or a refused connection (see client._retry_wait)
}

_ENCRYPTED_FIELDS = {"api_key"}


def _derive_key() -> bytes:
    """Derive a Fernet key from machine-specific stable inputs.

    Uses PBKDF2 with a salt composed of hostname + username + a fixed
    application-level pepper. This ties the encrypted config to this
    machine and user — the file is unreadable if copied elsewhere.
    """
    identity = f"{platform.node()}:{getpass.getuser()}:datalegion-cli"
    salt = hashlib.sha256(identity.encode()).digest()
    dk = hashlib.pbkdf2_hmac("sha256", identity.encode(), salt, iterations=480_000)
    return base64.urlsafe_b64encode(dk[:32])


def _get_fernet() -> Fernet:
    return Fernet(_derive_key())


def _encrypt(value: str) -> str:
    """Encrypt a plaintext value, returning a base64 token string."""
    return _get_fernet().encrypt(value.encode()).decode()


def _decrypt(token: str) -> str:
    """Decrypt a token back to plaintext. Returns empty string on failure."""
    try:
        return _get_fernet().decrypt(token.encode()).decode()
    except (InvalidToken, Exception) as exc:
        logger.warning(
            "Failed to decrypt config value (re-set it with `datalegion-cli config set`): {}",
            exc,
        )
        return ""


def _ensure_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict[str, object]:
    """Load config from disk, decrypting sensitive fields."""
    cfg = dict(_DEFAULTS)
    if CONFIG_FILE.exists():
        with CONFIG_FILE.open("rb") as f:
            raw = tomllib.load(f)
        for field in _ENCRYPTED_FIELDS:
            if raw.get(field):
                raw[field] = _decrypt(str(raw[field]))
        cfg.update(raw)
    # Environment overrides, not encrypted
    if env_key := os.environ.get("LEGION_API_KEY"):
        cfg["api_key"] = env_key
    if env_url := os.environ.get("LEGION_API_URL"):
        cfg["api_base_url"] = env_url
    if env_retries := os.environ.get("LEGION_RETRIES"):
        cfg["retries"] = env_retries
    if env_sandbox := os.environ.get("LEGION_SANDBOX"):
        cfg["sandbox"] = env_sandbox.strip().lower() in ("1", "true", "yes")
    return cfg


def save_config(cfg: dict[str, object]) -> None:
    """Persist config to disk, encrypting sensitive fields."""
    _ensure_dir()
    to_write = dict(cfg)
    for field in _ENCRYPTED_FIELDS:
        if to_write.get(field):
            to_write[field] = _encrypt(str(to_write[field]))
    with CONFIG_FILE.open("wb") as f:
        tomli_w.dump(to_write, f)
    CONFIG_FILE.chmod(0o600)


def get_api_key() -> str:
    """Return the configured API key or raise."""
    # Trimmed: a key from a file or a paste with a trailing newline is otherwise refused by httpx.
    key = str(load_config().get("api_key", "")).strip()
    if not key:
        sys.stderr.write(
            "No API key configured. Run `datalegion-cli config set api_key <your-key>` "
            "or set LEGION_API_KEY.\n"
        )
        raise SystemExit(3)  # client.EXIT_SIGN_IN
    return key


def get_base_url() -> str:
    """The configured API base URL, or the default."""
    return str(load_config().get("api_base_url", _DEFAULTS["api_base_url"]))


def get_sandbox() -> bool:
    """Sandbox mode: the --sandbox flag, LEGION_SANDBOX, or `config set sandbox true`."""
    return load_config().get("sandbox") is True


def get_retries() -> int:
    """Times to try again after a 429, a 503 or a refused connection: 0 unless set."""
    value = load_config().get("retries") or 0
    if isinstance(value, bool):  # `config set` stores "1" as true
        return int(value)
    try:
        return max(0, int(str(value)))
    except ValueError:
        return 0
