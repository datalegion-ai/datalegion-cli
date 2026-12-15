"""Tests for config management — encryption, load/save, env overrides."""

from __future__ import annotations

import pytest


class TestConfigEncryption:
    """API key encryption round-trip."""

    def test_encrypt_decrypt_round_trip(self, tmp_config_dir):
        from datalegion_cli.config import _decrypt, _encrypt

        original = "legion_abc123secret"
        token = _encrypt(original)
        assert token != original  # must be different on disk
        assert _decrypt(token) == original

    def test_decrypt_invalid_token_returns_empty(self, tmp_config_dir):
        from datalegion_cli.config import _decrypt

        assert _decrypt("not-a-valid-fernet-token") == ""

    def test_decrypt_empty_string_returns_empty(self, tmp_config_dir):
        from datalegion_cli.config import _decrypt

        assert _decrypt("") == ""


class TestSaveAndLoad:
    """Config persistence with encryption."""

    def test_save_encrypts_api_key_on_disk(self, tmp_config_dir):
        from datalegion_cli.config import CONFIG_FILE, save_config

        save_config({"api_key": "legion_mysecretkey", "api_base_url": "https://test.local"})

        raw = CONFIG_FILE.read_text()
        assert "legion_mysecretkey" not in raw  # must not appear in plaintext
        assert "gAAAAA" in raw  # Fernet token prefix

    def test_load_decrypts_api_key(self, tmp_config_dir, monkeypatch):
        from datalegion_cli.config import load_config, save_config

        # Clear env override so file value is used
        monkeypatch.delenv("LEGION_API_KEY", raising=False)

        save_config({"api_key": "legion_roundtrip", "api_base_url": "https://test.local"})
        cfg = load_config()
        assert cfg["api_key"] == "legion_roundtrip"

    def test_api_key_is_trimmed(self, tmp_config_dir, monkeypatch):
        from datalegion_cli.config import get_api_key, save_config

        monkeypatch.setenv("LEGION_API_KEY", "legion_fromenv\n")
        assert get_api_key() == "legion_fromenv"
        monkeypatch.delenv("LEGION_API_KEY")
        save_config({"api_key": "  legion_fromfile  "})
        assert get_api_key() == "legion_fromfile"

    def test_whitespace_only_api_key_is_missing(self, tmp_config_dir, monkeypatch):
        from datalegion_cli.config import get_api_key

        monkeypatch.setenv("LEGION_API_KEY", " \n")
        with pytest.raises(SystemExit):
            get_api_key()

    def test_save_sets_file_permissions_600(self, tmp_config_dir):
        from datalegion_cli.config import CONFIG_FILE, save_config

        save_config({"api_key": "legion_permtest"})
        mode = CONFIG_FILE.stat().st_mode & 0o777
        assert mode == 0o600

    def test_save_and_load_non_sensitive_fields(self, tmp_config_dir, monkeypatch):
        from datalegion_cli.config import load_config, save_config

        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        monkeypatch.delenv("LEGION_API_URL", raising=False)

        save_config(
            {
                "api_key": "legion_test",
                "api_base_url": "https://custom.api",
            }
        )
        cfg = load_config()
        assert cfg["api_base_url"] == "https://custom.api"

    def test_load_returns_defaults_when_no_file(self, tmp_config_dir, monkeypatch):
        from datalegion_cli.config import load_config

        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        monkeypatch.delenv("LEGION_API_URL", raising=False)

        cfg = load_config()
        assert cfg["api_base_url"] == "https://api.datalegion.ai"
        assert cfg["api_key"] == ""


class TestEnvOverrides:
    """Environment variables take precedence over file config."""

    def test_env_api_key_overrides_file(self, tmp_config_dir, monkeypatch):
        from datalegion_cli.config import load_config, save_config

        save_config({"api_key": "legion_fromfile"})
        monkeypatch.setenv("LEGION_API_KEY", "legion_fromenv")

        cfg = load_config()
        assert cfg["api_key"] == "legion_fromenv"

    def test_env_api_url_overrides_file(self, tmp_config_dir, monkeypatch):
        from datalegion_cli.config import load_config, save_config

        save_config({"api_base_url": "https://file.local"})
        monkeypatch.setenv("LEGION_API_URL", "https://env.local")

        cfg = load_config()
        assert cfg["api_base_url"] == "https://env.local"


class TestAccessors:
    """get_api_key, get_base_url."""

    def test_get_api_key_raises_when_empty(self, tmp_config_dir, monkeypatch):
        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        from datalegion_cli.config import get_api_key

        with pytest.raises(SystemExit):
            get_api_key()

    def test_get_api_key_returns_key(self, tmp_config_dir, monkeypatch):
        monkeypatch.setenv("LEGION_API_KEY", "legion_test123")
        from datalegion_cli.config import get_api_key

        assert get_api_key() == "legion_test123"

    def test_get_base_url_default(self, tmp_config_dir, monkeypatch):
        monkeypatch.delenv("LEGION_API_URL", raising=False)
        from datalegion_cli.config import get_base_url

        assert get_base_url() == "https://api.datalegion.ai"


class TestTheKeySurvivesARename:
    """Sealed with a random secret beside the config, not with the computer's name."""

    def test_a_renamed_computer_keeps_its_key(self, tmp_config_dir, monkeypatch):
        from datalegion_cli import config

        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        config.save_config({"api_key": "legion_kept"})
        monkeypatch.setattr(config.platform, "node", lambda: "renamed-laptop")
        assert config.load_config()["api_key"] == "legion_kept"

    def test_the_secret_is_owner_only_and_the_sealed_copy_is_never_shown(
        self, tmp_config_dir, monkeypatch
    ):
        from datalegion_cli import config

        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        config.save_config({"api_key": "legion_kept"})
        assert config._secret_file().stat().st_mode & 0o777 == 0o600
        assert "api_key_sealed" not in config.load_config()
        assert "legion_kept" not in config.CONFIG_FILE.read_text()

    def test_an_older_cli_still_reads_the_key(self, tmp_config_dir, monkeypatch):
        """For one release the key is also written the old way."""
        import tomllib

        from datalegion_cli import config

        config.save_config({"api_key": "legion_kept"})
        raw = tomllib.loads(config.CONFIG_FILE.read_text())
        assert config._decrypt(raw["api_key"]) == "legion_kept"

    def test_a_config_from_before_still_reads(self, tmp_config_dir, monkeypatch):
        """No secret yet and no sealed copy: the old way."""
        import tomli_w

        from datalegion_cli import config

        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        config.CONFIG_FILE.write_text(tomli_w.dumps({"api_key": config._encrypt("legion_old")}))
        assert config.load_config()["api_key"] == "legion_old"


@pytest.mark.parametrize(
    ("legion", "saved", "datalegion", "used"),
    [
        ("legion_a", "legion_b", "legion_c", "legion_a"),
        (None, "legion_b", "legion_c", "legion_b"),
        (None, None, "legion_c", "legion_c"),
    ],
)
def test_which_key_is_used(legion, saved, datalegion, used, tmp_config_dir, monkeypatch):
    """The SDKs' variable comes last: setting it never moves the CLI to another account."""
    from datalegion_cli import config

    for name, value in (("LEGION_API_KEY", legion), ("DATALEGION_API_KEY", datalegion)):
        if value:
            monkeypatch.setenv(name, value)
        else:
            monkeypatch.delenv(name, raising=False)
    if saved:
        config.save_config({"api_key": saved})
    assert config.get_api_key() == used


class TestTheSecretBesideTheKey:
    def test_an_older_clis_new_key_wins(self, tmp_config_dir, monkeypatch):
        """An older CLI saves only the old form and leaves the sealed copy as it was."""
        import tomllib

        import tomli_w

        from datalegion_cli import config

        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        config.save_config({"api_key": "legion_AAAA"})
        raw = tomllib.loads(config.CONFIG_FILE.read_text())
        raw["api_key"] = config._encrypt("legion_BBBB")
        config.CONFIG_FILE.write_text(tomli_w.dumps(raw))
        assert config.load_config()["api_key"] == "legion_BBBB"

    @pytest.mark.parametrize("damage", [b"", b"not a key"])
    def test_a_damaged_secret_reads_the_old_way_and_is_replaced(
        self, damage, tmp_config_dir, monkeypatch
    ):
        from datalegion_cli import config

        monkeypatch.delenv("LEGION_API_KEY", raising=False)
        config.save_config({"api_key": "legion_kept"})
        config._secret_file().write_bytes(damage)
        assert config.load_config()["api_key"] == "legion_kept"
        config.save_config({"api_key": "legion_kept"})
        assert config._read_secret() is not None
        monkeypatch.setattr(config.platform, "node", lambda: "renamed-laptop")
        assert config.load_config()["api_key"] == "legion_kept"

    def test_saves_at_once_agree_on_one_secret(self, tmp_config_dir):
        from concurrent.futures import ThreadPoolExecutor

        from datalegion_cli import config

        with ThreadPoolExecutor(8) as pool:
            made = list(pool.map(lambda _: config._secret_fernet(create=True), range(8)))
        fernets = [f for f in made if f is not None]
        assert len(fernets) == 8
        sealed = fernets[0].encrypt(b"x")
        assert all(f.decrypt(sealed) == b"x" for f in fernets)
        assert [p.name for p in tmp_config_dir.iterdir() if p.name.startswith(".secret-")] == []


def test_a_key_from_the_environment_is_never_saved(tmp_config_dir, monkeypatch):
    import tomllib

    from datalegion_cli import config

    monkeypatch.delenv("LEGION_API_KEY", raising=False)
    config.save_config({"api_key": "legion_saved"})
    monkeypatch.setenv("LEGION_API_KEY", "legion_just_this_run")
    monkeypatch.setenv("LEGION_RETRIES", "4")
    cfg = config.load_config()
    cfg["sandbox"] = True
    config.save_config(cfg)
    raw = tomllib.loads(config.CONFIG_FILE.read_text())
    assert config._decrypt(raw["api_key"]) == "legion_saved"
    assert "retries" not in raw or raw["retries"] != "4"
    assert raw["sandbox"] is True


def test_a_folder_without_hard_links_still_saves(tmp_config_dir, monkeypatch):
    """exFAT, some network and synced drives refuse a hard link."""
    from datalegion_cli import config

    def refuse(*_args):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(config.os, "link", refuse)
    monkeypatch.delenv("LEGION_API_KEY", raising=False)
    config.save_config({"api_key": "legion_kept"})
    assert config.load_config()["api_key"] == "legion_kept"
    assert config._secret_file().stat().st_mode & 0o777 == 0o600


def test_config_set_saves_the_key_given_even_when_the_environment_has_it(
    tmp_config_dir, monkeypatch
):
    from typer.testing import CliRunner

    from datalegion_cli import config
    from datalegion_cli.main import app

    monkeypatch.setenv("LEGION_API_KEY", "legion_same")
    assert CliRunner().invoke(app, ["config", "set", "api_key", "legion_same"]).exit_code == 0
    monkeypatch.delenv("LEGION_API_KEY")
    assert config.load_config()["api_key"] == "legion_same"
