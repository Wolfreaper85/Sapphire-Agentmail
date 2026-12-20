# AgentMail daemon — polls for new emails via REST API
"""
Background polling daemon for AgentMail inboxes.
Checks for new messages and emits events for the scheduler/automation system.
"""

import json
import time
import logging
import threading
import requests as http_requests

logger = logging.getLogger(__name__)

API_BASE = 'https://api.agentmail.to/v0'
_REQUEST_TIMEOUT = 20

_plugin_loader = None
_poll_thread = None
_stop_event = threading.Event()
_poll_interval = 60
_warned_unscoped = False
_last_seen = {}  # inbox_id -> set of message_ids


def start(plugin_loader, settings):
    """Called by plugin_loader on load."""
    global _plugin_loader, _poll_thread, _poll_interval

    _plugin_loader = plugin_loader
    _poll_interval = max(30, settings.get("poll_interval", 60))
    _stop_event.clear()

    _poll_thread = threading.Thread(target=_poll_loop, daemon=True, name="agentmail-daemon")
    _poll_thread.start()

    # Register reply handler for auto-reply feature
    try:
        plugin_loader.register_reply_handler("agentmail", _reply_handler)
    except Exception as e:
        logger.warning(f"[AGENTMAIL] Could not register reply handler: {e}")

    logger.info(f"[AGENTMAIL] Daemon started (poll every {_poll_interval}s)")


def stop():
    """Called by plugin_loader on unload."""
    _stop_event.set()
    if _poll_thread and _poll_thread.is_alive():
        _poll_thread.join(timeout=5)
    logger.info("[AGENTMAIL] Daemon stopped")


def _poll_loop():
    """Main polling loop — checks inboxes for new messages."""
    # Boot delay — let the system settle
    for _ in range(10):
        if _stop_event.is_set():
            return
        time.sleep(1)

    while not _stop_event.is_set():
        try:
            _check_inboxes()
        except Exception as e:
            logger.error(f"[AGENTMAIL] Poll error: {e}", exc_info=True)

        # Sleep in 1-second increments so stop is responsive
        for _ in range(_poll_interval):
            if _stop_event.is_set():
                return
            time.sleep(1)


def _get_api_key():
    """Get the API key from secure credentials store, fallback to plugin settings."""
    # Primary: credentials manager (AppData/Roaming/Sapphire/credentials.json)
    try:
        from core.credentials_manager import credentials
        key = credentials.get_service_api_key("agentmail")
        if key:
            return key
    except Exception:
        pass
    # Fallback: plugin settings (legacy)
    try:
        settings = _plugin_loader.get_plugin_settings("agentmail") or {}
        return (settings.get("api_key") or "").strip()
    except Exception:
        return ""


def _has_unscoped_tasks():
    """An enabled task with no account can receive events from every inbox."""
    global _warned_unscoped
    for task in _plugin_loader.tasks_for_source("agentmail_message"):
        config = task.get("trigger_config") or {}
        filters = config.get("filter") or {}
        account = config.get("account") or filters.get("account")
        if isinstance(account, str) and account.strip():
            continue
        if not _warned_unscoped:
            logger.warning(
                "[AGENTMAIL] Polling paused. Select an Inbox on each enabled "
                "New AgentMail trigger or disable triggers without an inbox."
            )
            _warned_unscoped = True
        return True
    _warned_unscoped = False
    return False


def _check_inboxes():
    """Check all monitored inboxes for new messages."""
    api_key = _get_api_key()
    if not api_key:
        return

    # Older tasks saved "inbox", which Sapphire does not use for routing.
    if _has_unscoped_tasks():
        return

    # Sapphire returns the distinct account IDs selected on enabled tasks.
    active_accounts = _plugin_loader.active_daemon_accounts("agentmail_message")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    for inbox_id in active_accounts:
        if not isinstance(inbox_id, str) or not inbox_id.strip():
            continue

        try:
            _check_inbox(inbox_id, headers)
        except Exception as e:
            logger.error(f"[AGENTMAIL] Error checking inbox {inbox_id[:8]}: {e}")


def _check_inbox(inbox_id, headers):
    """Check a single inbox for new messages."""
    try:
        resp = http_requests.get(
            f"{API_BASE}/inboxes/{inbox_id}/messages",
            headers=headers,
            params={"limit": 20},
            timeout=_REQUEST_TIMEOUT,
        )
        if resp.status_code != 200:
            logger.warning(f"[AGENTMAIL] Inbox check failed: {resp.status_code}")
            return
        data = resp.json()
    except Exception as e:
        logger.error(f"[AGENTMAIL] API request failed: {e}")
        return

    messages = data.get("messages", [])
    current_ids = {m.get("message_id") for m in messages if m.get("message_id")}

    # First run — snapshot without firing events
    if inbox_id not in _last_seen:
        _last_seen[inbox_id] = current_ids
        logger.info(f"[AGENTMAIL] Initial snapshot for inbox {inbox_id[:8]}: {len(current_ids)} messages")
        return

    # Find new messages
    new_ids = current_ids - _last_seen[inbox_id]
    # A trigger may have been edited during the network request. Leave the
    # snapshot intact so new mail can be processed once routing is safe.
    if new_ids and _has_unscoped_tasks():
        return
    _last_seen[inbox_id] = current_ids

    if not new_ids:
        return

    logger.info(f"[AGENTMAIL] {len(new_ids)} new message(s) in inbox {inbox_id[:8]}")

    for msg in messages:
        if msg.get("message_id") not in new_ids:
            continue

        # Parse the 'from' field. The AgentMail API returns this as a formatted
        # string like "Display Name <user@domain.com>" (not a dict), which
        # caused filter matching to compare against the full string instead of
        # just the email address. Extract the bare email so filters like
        # {"from_address": "user@domain.com"} work correctly.
        raw_from = msg.get("from", "unknown")
        if isinstance(raw_from, dict):
            # Defensive: handle the hypothetical dict shape if the API ever
            # returns it that way.
            from_addr = str(raw_from.get("address", "unknown")).strip().lower()
            from_name = str(raw_from.get("name", "")).strip().strip('"')
        else:
            import re as _re
            raw_str = str(raw_from).strip()
            email_match = _re.search(r'<([^>]+)>', raw_str)
            if email_match:
                from_addr = email_match.group(1).strip().lower()
                from_name = raw_str[:email_match.start()].strip().strip('"')
            else:
                from_addr = raw_str.lower()
                from_name = ""

        # Skip messages that the inbox sent to itself (our own outbound).
        # AgentMail's /inboxes/{id}/messages endpoint returns both inbound
        # and outbound messages; without this guard, replies we just sent
        # would re-trigger the daemon, creating a cascade where the agent
        # keeps "responding" to its own emails.
        if from_addr and inbox_id and from_addr == inbox_id.lower():
            logger.debug(
                f"[AGENTMAIL] Skipping own outbound message from {from_addr}: "
                f"{msg.get('message_id', '')[:40]}"
            )
            continue

        subject = msg.get("subject", "(no subject)")
        preview = (msg.get("preview") or "")[:200]

        payload = {
            "account": inbox_id,  # Sapphire routes events by account.
            "inbox": inbox_id,
            "message_id": msg.get("message_id", ""),
            "from_address": from_addr,
            "from_name": from_name,
            "subject": subject,
            "subject_contains": subject,  # For filter matching
            "snippet": preview,
        }

        try:
            _plugin_loader.emit_daemon_event("agentmail_message", json.dumps(payload))
            logger.info(f"[AGENTMAIL] Event emitted: {from_name or from_addr} -- {subject[:50]}")
        except Exception as e:
            logger.error(f"[AGENTMAIL] Failed to emit event: {e}")


def _reply_handler(task, event_data, response_text):
    """Handle auto-reply when AI responds to a daemon-triggered email.

    Called by the continuity scheduler after an event-triggered task completes.
    Signature matches plugin_loader's contract: (task, event_data, response_text).

    Args:
        task: The full task dict (trigger_config lives at task['trigger_config'])
        event_data: Dict payload emitted by the daemon (already JSON-decoded)
        response_text: The LLM's final response text
    """
    trigger_config = task.get("trigger_config", {}) if isinstance(task, dict) else {}
    if not trigger_config.get("auto_reply"):
        return

    api_key = _get_api_key()
    if not api_key:
        logger.warning("[AGENTMAIL] Auto-reply: no API key available")
        return

    # event_data may arrive as dict (normal path) or string (defensive)
    if isinstance(event_data, str):
        try:
            data = json.loads(event_data)
        except Exception:
            logger.warning("[AGENTMAIL] Auto-reply: could not parse event_data")
            return
    else:
        data = event_data or {}

    inbox_id = data.get("inbox", "")
    message_id = data.get("message_id", "")
    if not inbox_id or not message_id:
        logger.warning(
            f"[AGENTMAIL] Auto-reply: missing inbox/message_id "
            f"(inbox={bool(inbox_id)}, message_id={bool(message_id)})"
        )
        return

    # Strip thinking tags from AI response
    import re
    clean = re.sub(r'<think>[\s\S]*?</think>\s*', '', response_text or '').strip()
    clean = re.sub(r'<\|channel>thought[\s\S]*?(?=<\|channel>|$)', '', clean).strip()
    if not clean:
        logger.warning("[AGENTMAIL] Auto-reply: empty response after stripping")
        return

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        resp = http_requests.post(
            f"{API_BASE}/inboxes/{inbox_id}/messages/{message_id}/reply",
            headers=headers,
            json={"text": clean},
            timeout=_REQUEST_TIMEOUT,
        )
        if resp.status_code in (200, 201):
            logger.info(f"[AGENTMAIL] Auto-reply sent for message {message_id[:8]}")
        else:
            logger.warning(f"[AGENTMAIL] Auto-reply failed: {resp.status_code} {resp.text[:200]}")
    except Exception as e:
        logger.error(f"[AGENTMAIL] Auto-reply error: {e}")
