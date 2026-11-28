"""Security, privacy, and configuration default tests."""

from __future__ import annotations

import subprocess
from pathlib import Path

from touchline.config import REPO_ROOT, Settings


def test_dotenv_and_exports_are_gitignored() -> None:
    for path in (".env", "data/exports/sample.json"):
        res = subprocess.run(
            ["git", "check-ignore", "-q", path],
            cwd=str(REPO_ROOT),
            check=False,
        )
        assert res.returncode == 0, f"{path} MUST be matched by .gitignore!"


def test_optional_shot_providers_disabled_by_default(monkeypatch: object) -> None:
    import pytest

    mp = monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)
    mp.delenv("ENABLE_FOTMOB", raising=False)
    mp.delenv("ENABLE_UNDERSTAT", raising=False)
    settings = Settings.from_env()
    assert settings.enable_fotmob is False
    assert settings.enable_understat is False


def test_settings_repr_never_leaks_secrets(tmp_path: Path) -> None:
    secret_fd = "super-secret-fdorg-token-12345"
    secret_af = "super-secret-apifootball-99999"
    secret_llm = "AIzaSySuperSecretGeminiKey123456"
    settings = Settings(
        db_path=tmp_path / "test.sqlite",
        raw_cache_dir=tmp_path / "raw",
        user_agent="TestUA/1.0",
        football_data_org_key=secret_fd,
        api_football_key=secret_af,
        enable_fotmob=False,
        enable_understat=False,
        llm_provider="gemini",
        llm_model="gemini-2.5-flash",
        llm_api_key=secret_llm,
    )
    rendered = repr(settings)
    assert secret_fd not in rendered
    assert secret_af not in rendered
    assert secret_llm not in rendered
    assert "<SET>" in rendered
