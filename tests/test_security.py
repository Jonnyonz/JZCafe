import pytest

from app.config import load_settings
from app.security import RateLimiter, hash_table_token, new_table_token


def test_rate_limiter_blocks_after_limit_per_key():
    limiter = RateLimiter(limit=2, window_seconds=60)
    assert limiter.hit("10.0.0.1")
    assert limiter.hit("10.0.0.1")
    assert not limiter.hit("10.0.0.1")
    assert limiter.hit("10.0.0.2")


def test_table_tokens_are_random_and_stored_hashed():
    token = new_table_token()
    assert len(token) >= 32
    assert token != new_table_token()
    assert hash_table_token(token) != token
    assert hash_table_token(token) == hash_table_token(token)


def test_settings_require_database_and_long_secret():
    with pytest.raises(RuntimeError):
        load_settings({"SECRET_KEY": "x" * 40})
    with pytest.raises(RuntimeError):
        load_settings({"DATABASE_URL": "postgresql://u:p@h/db", "SECRET_KEY": "corta"})


def test_settings_defaults_are_secure():
    settings = load_settings({"DATABASE_URL": "postgresql://u:p@h/db", "SECRET_KEY": "x" * 40})
    assert settings.cookie_secure is True
    assert settings.setup_token == ""
    assert [str(n) for n in settings.trusted_proxies] == ["127.0.0.1/32", "::1/128"]
