"""Helpers with no model of their own don't run on the chat's model unless the host allows it (notifier#1476)."""
import importlib
import sys
import types

import pytest
import yaml

from test_work import ROOT, work

helper_settings = importlib.import_module(work.__package__ + ".helper_settings")
room_settings = importlib.import_module(work.__package__ + ".room_settings")


@pytest.fixture
def host(monkeypatch, tmp_path):
    # The file as written, whatever Hermes this runs beside.
    monkeypatch.setitem(sys.modules, "hermes_cli.config_effective", None)
    room_settings._clear()
    helper_settings._clear()
    config = {"auxiliary": {}}
    hermes_cli = types.ModuleType("hermes_cli")
    hermes_config = types.ModuleType("hermes_cli.config")
    hermes_config.load_config = lambda: config
    monkeypatch.setitem(sys.modules, "hermes_cli", hermes_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", hermes_config)

    def settings(text):
        (tmp_path / "config.yaml").write_text(
            "plugins:\n  entries:\n    conduit_push:\n      settings:\n" + text, encoding="utf-8")
        room_settings._clear()

    yield types.SimpleNamespace(root=tmp_path, config=config, settings=settings)
    room_settings._clear()
    helper_settings._clear()


def test_by_default_a_helper_with_no_model_doesnt_run(host, caplog):
    assert helper_settings.chat_model_allowed(host.root) is False
    assert helper_settings.may_run("conduit_work_watch", host.root) is False
    assert helper_settings.may_run("conduit_work_watch", host.root) is False
    assert caplog.text.count("auxiliary.conduit_work_watch names no model") == 1


@pytest.mark.parametrize("entry, configured", [
    ({}, False), ({"provider": "auto", "model": ""}, False), ({"provider": "AUTO"}, False),
    ({"model": "glm-flash"}, True), ({"provider": "openrouter"}, True), ("not a dict", False)])
def test_a_task_counts_as_picked_with_a_model_or_a_provider(host, entry, configured):
    host.config["auxiliary"]["conduit_reply_check"] = entry
    assert helper_settings.task_configured("conduit_reply_check") is configured
    assert helper_settings.may_run("conduit_reply_check", host.root) is configured


def test_the_host_can_let_the_chats_model_answer(host):
    host.settings("        helpers_on_chat_model: true\n")
    assert helper_settings.may_run("conduit_work_watch", host.root) is True


def test_a_misspelt_setting_is_the_default(host, caplog):
    host.settings("        helpers_on_chat_model: sure\n")
    assert helper_settings.chat_model_allowed(host.root) is False
    assert "helpers_on_chat_model is 'sure'" in caplog.text


def test_a_config_that_cant_be_read_runs_nothing(host, monkeypatch):
    def broken():
        raise OSError("gone")

    monkeypatch.setattr(sys.modules["hermes_cli.config"], "load_config", broken)
    assert helper_settings.task_configured("conduit_work_watch") is False
    assert helper_settings.may_run("conduit_work_watch", host.root) is False


def test_the_reply_check_fails_closed_without_a_model(host, monkeypatch):
    called = []
    monkeypatch.setattr(work.work_claims, "_ctx", types.SimpleNamespace(
        llm=types.SimpleNamespace(complete_structured=lambda **kwargs: called.append(kwargs))))
    monkeypatch.setattr(work.work_watch, "_profile_scope", lambda where: __import__("contextlib").nullcontext())
    assert work.work_claims.claims_start(host.root, "ask", "reply", ["- W1"]) is None
    assert called == []


def test_the_manifest_declares_the_setting():
    schema = yaml.safe_load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))["config_schema"]
    assert schema["helpers_on_chat_model"]["type"] == "bool"
    assert schema["helpers_on_chat_model"]["default"] is False


def test_the_task_descriptions_say_unset_doesnt_run():
    for module in (work.work_watch, work.work_claims):
        assert "helpers_on_chat_model" in module.TASK_DESCRIPTION
        assert "Unset, the bot's own model" not in module.TASK_DESCRIPTION


@pytest.mark.parametrize("text, cap", [("", 0), ("        daily_predictions: 25\n", 25),
                                       ("        daily_predictions: 0\n", 0),
                                       ("        daily_predictions: -3\n", 0),
                                       ("        daily_predictions: true\n", 0),
                                       ("        daily_predictions: lots\n", 0)])
def test_a_daily_cap_is_a_whole_number_or_none(host, text, cap):
    host.settings(text or "        other: 1\n")
    assert helper_settings.daily_cap("daily_predictions", host.root) == cap


def test_the_manifest_declares_every_daily_cap():
    schema = yaml.safe_load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))["config_schema"]
    for key in helper_settings.DAILY_KEYS:
        assert schema[key]["type"] == "int" and schema[key]["default"] == 0
