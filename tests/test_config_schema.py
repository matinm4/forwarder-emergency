from pathlib import Path
import json
import pytest

from src.config_schema import (
    ConfigError,
    load_config,
    redact_sensitive,
    resolve_source_target,
    save_config,
    validate_config,
)


def test_default_repo_config_loads_and_validates():
    cfg = load_config(Path("config/channels.json"))
    assert len(cfg["channels"]) == 5
    usernames = [c["username"] for c in cfg["channels"]]
    assert usernames == [
        "@DigiPashm",
        "@PersiTweet",
        "@GameGlitchIR",
        "@CryptoNabze",
        "@Matin_Work",
    ]
    assert cfg["settings"]["quiet_hours_start"] == 1
    assert cfg["settings"]["quiet_hours_end"] == 8
    assert cfg["settings"]["inactivity_hours"] == 4.0


def test_rejects_plaintext_private_invite_link_in_public_config():
    cfg = load_config(Path("config/channels.json"))
    cfg["channels"][0]["sources"][0]["target"] = "https://t.me/+AbCdEfGh123456"
    with pytest.raises(ConfigError, match="SECRET"):
        validate_config(cfg)


def test_rejects_raw_plus_invite_hash_in_public_config():
    cfg = load_config(Path("config/channels.json"))
    cfg["channels"][0]["sources"][0]["target"] = "+AbCdEfGh123456"
    with pytest.raises(ConfigError, match="SECRET"):
        validate_config(cfg)


def test_rejects_duplicate_destination_usernames():
    cfg = load_config(Path("config/channels.json"))
    cfg["channels"][1]["username"] = "@digipashm"
    with pytest.raises(ConfigError, match="تکراری"):
        validate_config(cfg)


def test_rejects_footer_missing_or_duplicating_destination_username():
    cfg = load_config(Path("config/channels.json"))
    cfg["channels"][0]["footers"] = ["بدون آیدی مقصد"]
    with pytest.raises(ConfigError, match="@DigiPashm"):
        validate_config(cfg)

    cfg["channels"][0]["footers"] = ["@DigiPashm متن @DigiPashm"]
    with pytest.raises(ConfigError, match="دوبار|یک‌بار"):
        validate_config(cfg)


def test_resolve_source_target_from_secret_env(monkeypatch):
    monkeypatch.setenv("SOURCE_DARKOOB", "\ufeffhttps://t.me/+FakeHash999\n")
    assert resolve_source_target("$SECRET:SOURCE_DARKOOB") == "https://t.me/+FakeHash999"
    assert resolve_source_target("@badgram") == "@badgram"
    monkeypatch.delenv("SOURCE_DARKOOB", raising=False)
    assert resolve_source_target("$SECRET:SOURCE_DARKOOB") is None


def test_redact_sensitive_masks_invite_links_and_env_secrets():
    text = "failed on https://t.me/+SecretHash123 and +AnotherHash999 and my_tok_val"
    cleaned = redact_sensitive(text, secrets=["my_tok_val"])
    assert "SecretHash123" not in cleaned
    assert "AnotherHash999" not in cleaned
    assert "my_tok_val" not in cleaned
    assert "[REDACTED" in cleaned


def test_save_config_roundtrip(tmp_path):
    cfg = load_config(Path("config/channels.json"))
    out = tmp_path / "channels.json"
    save_config(cfg, out)
    reloaded = load_config(out)
    assert reloaded == cfg
