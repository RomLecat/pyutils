"""Config resolution tests: falsy YAML values must be honored, not dropped."""
import pytest

from pyutils.config import Config

CONFIG_YML = """
global:
  shared: from-global
  dry_run: false
my_scope:
  enabled: false
  count: 0
  name: ''
  items: []
  present: value
"""


@pytest.fixture
def config(tmp_path, monkeypatch):
    (tmp_path / 'config.yml').write_text(CONFIG_YML)
    monkeypatch.chdir(tmp_path)
    return Config('MyScope')


def test_bare_false_is_returned(config):
    assert config.get('enabled', 'fallback') is False


def test_zero_is_returned(config):
    assert config.get('count', 42) == 0


def test_empty_string_is_returned(config):
    assert config.get('name', 'fallback') == ''


def test_empty_list_is_returned(config):
    assert config.get('items', ['fallback']) == []


def test_regular_value(config):
    assert config.get('present') == 'value'


def test_global_fallback(config):
    assert config.get('shared') == 'from-global'


def test_missing_key_uses_default(config):
    assert config.get('missing', 'fallback') == 'fallback'


def test_missing_key_without_default_raises(config):
    with pytest.raises(KeyError):
        config.get('missing')


def test_scoped_env_var_wins(config, monkeypatch):
    monkeypatch.setenv('MY_SCOPE_ENABLED', 'yes')
    assert config.get('enabled') == 'yes'


def test_empty_env_var_is_ignored(config, monkeypatch):
    monkeypatch.setenv('MY_SCOPE_PRESENT', '')
    monkeypatch.setenv('PRESENT', '')
    assert config.get('present') == 'value'


def test_dry_run_bare_false(config):
    assert config.dry_run is False


def test_dry_run_env_string(config, monkeypatch):
    monkeypatch.setenv('DRY_RUN', 'true')
    assert config.dry_run is True


def test_global_flag_accepts_quoted_strings(tmp_path, monkeypatch):
    (tmp_path / 'config.yml').write_text("global:\n  dry_run: 'true'\n")
    monkeypatch.chdir(tmp_path)
    assert Config('MyScope').dry_run is True


def test_global_flag_accepts_bare_true(tmp_path, monkeypatch):
    (tmp_path / 'config.yml').write_text("global:\n  dry_run: true\n")
    monkeypatch.chdir(tmp_path)
    assert Config('MyScope').dry_run is True
