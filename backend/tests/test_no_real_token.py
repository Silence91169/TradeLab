"""Tests must never see the owner's real Upstox token, whatever .env says."""
from app import config, credentials


def test_tests_run_on_demo_data_with_no_token_from_env():
    assert config.ENV_PROVIDER == "demo" and config.ENV_TOKEN == ""


def test_importing_the_app_does_not_switch_to_a_real_token():
    from app import main  # noqa: F401  (main calls credentials.apply() when imported)
    assert credentials.active() == ("demo", "", None)
    assert config.UPSTOX_TOKEN == ""
