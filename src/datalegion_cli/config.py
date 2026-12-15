"""Configuration management — stores API key encrypted in ~/.datalegion/.

The key is sealed with a random secret kept beside the config, owner-only, so it survives a
renamed computer. For one release it is also written the old way, with a secret derived from the
computer's name and user, so an older copy of the CLI stays signed in.
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import os
import platform
import sys
import tempfile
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
# The key sealed with the random secret; read first, never shown
_SEALED = "api_key_sealed"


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


def _secret_file() -> Path:
    return CONFIG_DIR / "secret"


def _read_secret() -> Fernet | None:
    """The random secret beside the config; None when missing, empty or damaged."""
    try:
        return Fernet(_secret_file().read_bytes().strip())
    except (OSError, ValueError):
        return None


def _secret_fernet(*, create: bool) -> Fernet | None:
    """The random secret beside the config, made owner-only when ``create`` and none is usable.

    Written whole to a file of its own, then linked into place, so another CLI saving at the
    same moment reads either no secret or a complete one; the one linked first wins.
    """
    fernet = _read_secret()
    if fernet or not create:
        return fernet
    _ensure_dir()
    path = _secret_file()
    fd, temp = tempfile.mkstemp(dir=CONFIG_DIR, prefix=".secret-")  # owner-only
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(Fernet.generate_key())
        try:
            os.link(temp, path)
        except OSError:
            # Another CLI linked its secret first; or the one there is damaged (a key sealed with
            # it can't be read anyway); or the folder has no hard links (exFAT, some network and
            # synced drives). Only a secret that can't be read is replaced
            if _read_secret() is None:
                os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return _read_secret()


def _seal(value: str) -> str | None:
    """Encrypt with the random secret, which no rename of the computer changes; None if unmade."""
    fernet = _secret_fernet(create=True)
    return fernet.encrypt(value.encode()).decode() if fernet else None


def _unseal(token: str) -> str:
    """Decrypt a sealed value; empty when there is no secret or the token is not its."""
    fernet = _read_secret()
    try:
        return fernet.decrypt(token.encode()).decode() if fernet else ""
    except InvalidToken:
        return ""


def _encrypt(value: str) -> str:
    """Encrypt a plaintext value, returning a base64 token string."""
    return _get_fernet().encrypt(value.encode()).decode()


def _decrypt(token: str, *, quiet: bool = False) -> str:
    """Decrypt a token back to plaintext. Returns empty string on failure."""
    try:
        return _get_fernet().decrypt(token.encode()).decode()
    except (InvalidToken, Exception) as exc:
        if quiet:
            return ""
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
        cfg.update(_from_disk(raw))
    cfg.update(_from_environment())
    return cfg


def _from_disk(raw: dict[str, object]) -> dict[str, object]:
    """The saved settings, the key decrypted.

    The old form wins when both read and differ: only an older CLI writes it alone (a new key it
    saved), and it leaves the sealed copy as it was. The sealed copy is read when the old form
    can't be, as after the computer is renamed.
    """
    sealed = _unseal(str(raw.pop(_SEALED, "") or ""))
    for field in _ENCRYPTED_FIELDS:
        if raw.get(field):
            raw[field] = _decrypt(str(raw[field]), quiet=bool(sealed)) or sealed
    return raw


def _from_environment() -> dict[str, object]:
    """Settings the environment gives for this run, never saved."""
    found: dict[str, object] = {}
    if env_key := os.environ.get("LEGION_API_KEY"):
        found["api_key"] = env_key
    if env_url := os.environ.get("LEGION_API_URL"):
        found["api_base_url"] = env_url
    if env_retries := os.environ.get("LEGION_RETRIES"):
        found["retries"] = env_retries
    if env_sandbox := os.environ.get("LEGION_SANDBOX"):
        found["sandbox"] = env_sandbox.strip().lower() in ("1", "true", "yes")
    return found


def save_config(cfg: dict[str, object], *, given: frozenset[str] = frozenset()) -> None:
    """Persist config to disk, encrypting sensitive fields.

    A value the environment gave this run is not saved, unless its name is in ``given``: set on
    purpose (``config set``), it is saved even when the environment holds the same value.
    """
    _ensure_dir()
    to_write = dict(cfg)
    to_write.pop(_SEALED, None)
    # A value the environment gave this run stays out; the saved one is kept
    saved: dict[str, object] = {}
    if CONFIG_FILE.exists():
        with CONFIG_FILE.open("rb") as f:
            saved = _from_disk(tomllib.load(f))
    for name, value in _from_environment().items():
        if name not in given and to_write.get(name) == value:
            if name in saved:
                to_write[name] = saved[name]
            else:
                to_write.pop(name, None)
    for field in _ENCRYPTED_FIELDS:
        if to_write.get(field):
            sealed = _seal(str(to_write[field]))
            if sealed:
                to_write[_SEALED] = sealed
            to_write[field] = _encrypt(str(to_write[field]))
    with CONFIG_FILE.open("wb") as f:
        tomli_w.dump(to_write, f)
    CONFIG_FILE.chmod(0o600)


def get_api_key() -> str:
    """The key to use: ``LEGION_API_KEY``, else the saved key, else ``DATALEGION_API_KEY``.

    The SDKs' variable comes last, so setting it for them never moves the CLI's calls to another
    account.
    """
    # Trimmed: a key from a file or a paste with a trailing newline is otherwise refused by httpx.
    key = str(load_config().get("api_key", "")).strip()
    key = key or os.environ.get("DATALEGION_API_KEY", "").strip()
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
