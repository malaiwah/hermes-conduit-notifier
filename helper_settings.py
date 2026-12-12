"""Which of the plugin's background helpers may run on the chat's own model,
and the optional daily caps on its model-backed routes (notifier#1476).

The work watch (work_watch, ``auxiliary.conduit_work_watch``), the reply
check (work_claims, ``auxiliary.conduit_reply_check``) and a prediction that
asks for the fast model (dashboard/api/chats.py, ``auxiliary.conduit_predict``)
each have a Hermes auxiliary task, so a host picks a fast, cheap model for
them in Hermes' settings. Left unset, Hermes answers a task with the chat's
own model: the bot's frontier model reading every workstream report, every
Bot Chat reply that shows a workstream card, every fast prediction, without
anyone having chosen that. So a helper whose task names no model is skipped
(the watch keeps its lines on the board, the reply check fails closed, a fast
prediction is refused with a reason) unless the host turns on
``helpers_on_chat_model``.

Daily caps (``daily_predictions``, ``daily_side_questions``,
``daily_grok_live_sessions``, ``daily_gemini_qwen_live_sessions``) are off
(0) unless set: each counts a host's calls in a UTC day, across restarts and
dashboard workers (core.PersistentDailyLimiter).

All of them are read from the root profile's config.yaml under
``plugins.entries.conduit_push.settings``, as the room settings are
(room_settings), and the file is read again when it changes. Anything
unreadable or misspelt is the default, logged once.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from . import room_settings

logger = logging.getLogger("hermes.plugins.conduit_push")

CHAT_MODEL_KEY = "helpers_on_chat_model"
DAILY_KEYS = ("daily_predictions", "daily_side_questions", "daily_grok_live_sessions",
              "daily_gemini_qwen_live_sessions")
# Hermes' word for "pick for me" in an auxiliary task's provider.
AUTO_PROVIDERS = frozenset({"", "auto"})

_lock = threading.Lock()
_logged: set[str] = set()


def chat_model_allowed(home: Any = None) -> bool:
    """Whether a helper with no model of its own may run on the chat's model."""
    value = room_settings.plugin_settings(home).get(CHAT_MODEL_KEY, False)
    if isinstance(value, bool):
        return value
    _once(f"chat {value!r}", "conduit_push: %s is %r, not true or false; helpers with no model of their own stay "
          "off as by default", CHAT_MODEL_KEY, value)
    return False


def task_model(task: str) -> dict[str, Any]:
    """``auxiliary.<task>`` from the current profile's config, or {}."""
    try:
        from hermes_cli.config import load_config

        config = load_config()
    except Exception:  # noqa: BLE001 — no config to read: no model of its own
        return {}
    auxiliary = config.get("auxiliary") if isinstance(config, dict) else None
    entry = auxiliary.get(task) if isinstance(auxiliary, dict) else None
    return dict(entry) if isinstance(entry, dict) else {}


def task_configured(task: str) -> bool:
    """Whether the profile picked a model or a provider for *task*: anything
    but Hermes' auto, which answers with the chat's own model."""
    entry = task_model(task)
    provider = str(entry.get("provider") or "").strip().lower()
    model = str(entry.get("model") or "").strip()
    return bool(model) or provider not in AUTO_PROVIDERS


def may_run(task: str, home: Any = None) -> bool:
    """Whether the helper behind *task* runs: on its own model, or on the
    chat's when the host allows it. Logged once per task when it doesn't."""
    try:
        if task_configured(task) or chat_model_allowed(home):
            return True
    except Exception:  # noqa: BLE001 — the safe side is not to spend the chat's model
        logger.debug("conduit_push: couldn't read the helper settings for %s", task, exc_info=True)
        return False
    _once(f"skip {task}", "conduit_push: auxiliary.%s names no model, so this helper doesn't run on the chat's "
          "own model; pick a model for it in Hermes' auxiliary settings, or set %s: true in the plugin's settings",
          task, CHAT_MODEL_KEY)
    return False


def daily_cap(key: str, home: Any = None) -> int:
    """A daily cap from the settings: 0 when it's unset (no cap)."""
    value = room_settings.plugin_settings(home).get(key, 0)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        if value not in (None, 0):
            _once(f"cap {key} {value!r}", "conduit_push: %s is %r, not a whole number of 0 or more; no cap",
                  key, value)
        return 0
    return value


def _once(what: str, message: str, *args: Any) -> None:
    with _lock:
        if what in _logged:
            return
        _logged.add(what)
    logger.warning(message, *args)


def _clear() -> None:
    """Forgets what was logged (tests)."""
    with _lock:
        _logged.clear()
