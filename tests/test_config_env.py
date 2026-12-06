"""RENFE_SEARCH_SPACING: the opt-in that lets a caller start searches closer together."""

from renfe import config


def test_absent_env_keeps_the_polite_default(monkeypatch):
    monkeypatch.delenv("RENFE_SEARCH_SPACING", raising=False)

    assert config._env_spacing() == 1.0


def test_env_overrides_the_seconds(monkeypatch):
    monkeypatch.setenv("RENFE_SEARCH_SPACING", "0.5")

    assert config._env_spacing() == 0.5


def test_zero_means_no_spacing(monkeypatch):
    monkeypatch.setenv("RENFE_SEARCH_SPACING", "0")

    assert config._env_spacing() == 0.0


def test_not_a_number_keeps_the_default(monkeypatch, capsys):
    monkeypatch.setenv("RENFE_SEARCH_SPACING", "fast")

    assert config._env_spacing() == 1.0
    assert "RENFE_SEARCH_SPACING" in capsys.readouterr().err


def test_negative_keeps_the_default(monkeypatch, capsys):
    monkeypatch.setenv("RENFE_SEARCH_SPACING", "-3")

    assert config._env_spacing() == 1.0
    assert "cannot be negative" in capsys.readouterr().err
