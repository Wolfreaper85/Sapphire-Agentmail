# AgentMail tool — plugin tool
"""
AgentMail — AI-native email for Sapphire personas.
Uses the AgentMail REST API (agentmail.to) instead of IMAP/SMTP.
No ban risk, built for AI agents, free tier: 3 inboxes / 3K emails per month.
"""

import json
import time
import logging
import requests as http_requests

logger = logging.getLogger(__name__)

ENABLED = True
EMOJI = '\U0001f4e8'
AVAILABLE_FUNCTIONS = [
    'am_get_inbox',
    'am_read_email',
    'am_send_email',
    'am_reply_email',
    'am_list_inboxes',
    'am_search_threads',
]

API_BASE = 'https://api.agentmail.to/v0'
_REQUEST_TIMEOUT = 30  # seconds

# ─── Tool Definitions ───────────────────────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "is_local": True,
        "function": {
            "name": "am_get_inbox",
            "description": "Fetch recent emails from the team's AgentMail inbox. Returns sender, subject, date, and preview. Use am_read_email(message_id) to read full content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "count": {
                        "type": "integer",
                        "description": "Number of recent emails to fetch (default 15, max 50)"
                    },
                    "unread_only": {
                        "type": "boolean",
                        "description": "Only show unread messages (default false)"
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "is_local": True,
        "function": {
            "name": "am_read_email",
            "description": "Read the full content of an email by its message ID (from am_get_inbox results).",
            "parameters": {
                "type": "object",
                "properties": {
                    "message_id": {
                        "type": "string",
                        "description": "Message ID from am_get_inbox() results"
                    }
                },
                "required": ["message_id"]
            }
        }
    },
    {
        "type": "function",
        "is_local": True,
        "function": {
            "name": "am_send_email",
            "description": "Send an email from the team's AgentMail address. Can send to any address.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {
                        "type": "string",
                        "description": "Recipient email address (or comma-separated for multiple)"
                    },
                    "subject": {
                        "type": "string",
                        "description": "Email subject line"
                    },
                    "body": {
                        "type": "string",
                        "description": "Email body text"
                    }
                },
                "required": ["to", "body"]
            }
        }
    },
    {
        "type": "function",
        "is_local": True,
        "function": {
            "name": "am_reply_email",
            "description": "Reply to an email by its message ID. Automatically threads the conversation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message_id": {
                        "type": "string",
                        "description": "Message ID to reply to (from am_get_inbox or am_read_email)"
                    },
                    "body": {
                        "type": "string",
                        "description": "Reply body text"
                    },
                    "reply_all": {
                        "type": "boolean",
                        "description": "Reply to all recipients (default false)"
                    }
                },
                "required": ["message_id", "body"]
            }
        }
    },
    {
        "type": "function",
        "is_local": True,
        "function": {
            "name": "am_list_inboxes",
            "description": "List all AgentMail inboxes available to the team.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "is_local": True,
        "function": {
            "name": "am_search_threads",
            "description": "List email threads/conversations in the inbox, showing the latest message in each thread.",
            "parameters": {
                "type": "object",
                "properties": {
                    "count": {
                        "type": "integer",
                        "description": "Number of threads to fetch (default 10, max 25)"
                    }
                },
                "required": []
            }
        }
    },
]


# ─── Settings / API Key ─────────────────────────────────────────────────────

def _get_settings():
    """Get plugin settings (api_key, default_inbox_id, etc.)."""
    try:
        from core.plugin_loader import plugin_loader
        return plugin_loader.get_plugin_settings("agentmail") or {}
    except Exception:
        return {}


def _get_api_key():
    """Get the AgentMail API key from secure credentials store, fallback to plugin settings."""
    # Primary: credentials manager (AppData/Roaming/Sapphire/credentials.json)
    try:
        from core.credentials_manager import credentials
        key = credentials.get_service_api_key("agentmail")
        if key:
            return key
    except Exception:
        pass
    # Fallback: plugin settings (legacy)
    return (_get_settings().get("api_key") or "").strip()


def _get_default_inbox_id():
    """Get the default inbox UUID from credentials store, fallback to plugin settings."""
    try:
        from core.credentials_manager import credentials
        entry = credentials._credentials.get('services', {}).get('agentmail', {})
        inbox_id = (entry.get('default_inbox_id') or "").strip()
        if inbox_id:
            return inbox_id
    except Exception:
        pass
    return (_get_settings().get("default_inbox_id") or "").strip()


def _headers():
    """Build request headers with auth."""
    key = _get_api_key()
    if not key:
        return None
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def _api_get(path, params=None):
    """Make a GET request to the AgentMail API."""
    hdrs = _headers()
    if not hdrs:
        return None, "AgentMail API key not configured. Go to Settings \u2192 Plugins \u2192 AgentMail and enter your API key."
    try:
        resp = http_requests.get(f"{API_BASE}{path}", headers=hdrs, params=params, timeout=_REQUEST_TIMEOUT)
        if resp.status_code == 401:
            return None, "AgentMail API key is invalid. Check your key in Settings \u2192 Plugins \u2192 AgentMail."
        if resp.status_code == 404:
            return None, f"Not found: {path}"
        resp.raise_for_status()
        return resp.json(), None
    except http_requests.exceptions.Timeout:
        return None, "AgentMail API request timed out. Try again."
    except http_requests.exceptions.RequestException as e:
        return None, f"AgentMail API error: {e}"


def _api_post(path, body=None):
    """Make a POST request to the AgentMail API."""
    hdrs = _headers()
    if not hdrs:
        return None, "AgentMail API key not configured. Go to Settings \u2192 Plugins \u2192 AgentMail and enter your API key."
    try:
        resp = http_requests.post(f"{API_BASE}{path}", headers=hdrs, json=body or {}, timeout=_REQUEST_TIMEOUT)
        if resp.status_code == 401:
            return None, "AgentMail API key is invalid."
        resp.raise_for_status()
        return resp.json(), None
    except http_requests.exceptions.Timeout:
        return None, "AgentMail API request timed out."
    except http_requests.exceptions.RequestException as e:
        return None, f"AgentMail API error: {e}"


def _api_delete(path):
    """Make a DELETE request to the AgentMail API."""
    hdrs = _headers()
    if not hdrs:
        return None, "AgentMail API key not configured."
    try:
        resp = http_requests.delete(f"{API_BASE}{path}", headers=hdrs, timeout=_REQUEST_TIMEOUT)
        resp.raise_for_status()
        return True, None
    except http_requests.exceptions.RequestException as e:
        return None, f"AgentMail API error: {e}"


# ─── Tool Dispatch ──────────────────────────────────────────────────────────

def execute(function_name, arguments, config):
    try:
        if function_name == "am_get_inbox":
            return _get_inbox(
                count=arguments.get("count", 15),
                unread_only=arguments.get("unread_only", False),
            )
        elif function_name == "am_read_email":
            msg_id = arguments.get("message_id", "").strip()
            if not msg_id:
                return "message_id is required.", False
            return _read_email(msg_id)
        elif function_name == "am_send_email":
            to = arguments.get("to", "").strip()
            body = arguments.get("body", "").strip()
            subject = arguments.get("subject", "")
            if not to:
                return "'to' address is required.", False
            if not body:
                return "'body' is required.", False
            return _send_email(to, subject, body)
        elif function_name == "am_reply_email":
            msg_id = arguments.get("message_id", "").strip()
            body = arguments.get("body", "").strip()
            reply_all = arguments.get("reply_all", False)
            if not msg_id:
                return "message_id is required.", False
            if not body:
                return "'body' is required.", False
            return _reply_email(msg_id, body, reply_all)
        elif function_name == "am_list_inboxes":
            return _list_inboxes()
        elif function_name == "am_search_threads":
            return _search_threads(count=arguments.get("count", 10))
        else:
            return f"Unknown agentmail function '{function_name}'.", False
    except Exception as e:
        logger.error(f"[AGENTMAIL] Tool error in {function_name}: {e}", exc_info=True)
        return f"AgentMail error: {e}", False


# ─── Tool Implementations ───────────────────────────────────────────────────

def _get_inbox(count=15, unread_only=False):
    """Fetch recent emails from the default inbox."""
    inbox_id = _get_default_inbox_id()
    if not inbox_id:
        return "No default inbox configured. Create one in Settings \u2192 Plugins \u2192 AgentMail, or use am_list_inboxes to see available inboxes.", False

    count = max(1, min(count, 50))
    params = {"limit": count}
    if unread_only:
        params["labels"] = "unread"

    data, err = _api_get(f"/inboxes/{inbox_id}/messages", params=params)
    if err:
        return err, False

    messages = data.get("messages", [])
    if not messages:
        return "Inbox is empty \u2014 no messages yet.", True

    # Format message list
    lines = [f"AgentMail Inbox \u2014 {len(messages)} message(s)\n"]
    for msg in messages:
        sender = msg.get("from", {}) if isinstance(msg.get("from"), dict) else {}
        from_addr = sender.get("address", msg.get("from", "unknown"))
        from_name = sender.get("name", "")
        display = f"{from_name} <{from_addr}>" if from_name else from_addr
        subject = msg.get("subject", "(no subject)")
        preview = (msg.get("preview") or "")[:80]
        ts = msg.get("timestamp", "")[:16].replace("T", " ")
        msg_id = msg.get("message_id", "?")

        lines.append(f"  [{msg_id[:8]}] {ts} \u2014 {display}")
        lines.append(f"    Subject: {subject}")
        if preview:
            lines.append(f"    Preview: {preview}")
        lines.append("")

    lines.append("Use am_read_email(message_id) to read full content.")
    lines.append("Use am_reply_email(message_id, body) to reply.")
    return "\n".join(lines), True


def _read_email(message_id):
    """Read the full content of an email."""
    inbox_id = _get_default_inbox_id()
    if not inbox_id:
        return "No default inbox configured.", False

    data, err = _api_get(f"/inboxes/{inbox_id}/messages/{message_id}")
    if err:
        return err, False

    sender = data.get("from", {}) if isinstance(data.get("from"), dict) else {}
    from_addr = sender.get("address", data.get("from", "unknown"))
    from_name = sender.get("name", "")
    display = f"{from_name} <{from_addr}>" if from_name else from_addr

    to_list = data.get("to", [])
    to_str = ", ".join(
        (r.get("name", "") + " <" + r.get("address", "") + ">").strip(" <>")
        if isinstance(r, dict) else str(r)
        for r in to_list
    ) if to_list else "unknown"

    cc_list = data.get("cc", [])
    cc_str = ", ".join(
        (r.get("name", "") + " <" + r.get("address", "") + ">").strip(" <>")
        if isinstance(r, dict) else str(r)
        for r in cc_list
    ) if cc_list else ""

    subject = data.get("subject", "(no subject)")
    ts = data.get("timestamp", "")[:19].replace("T", " ")
    # Prefer extracted_text (reply only, no quoted history), fall back to text, then html
    body = data.get("extracted_text") or data.get("text") or data.get("html") or "(empty)"

    # Attachments
    attachments = data.get("attachments", [])
    attach_str = ""
    if attachments:
        attach_lines = [f"  \u2022 {a.get('filename', '?')} ({a.get('content_type', '?')}, {a.get('size', 0)} bytes)" for a in attachments]
        attach_str = "\nAttachments:\n" + "\n".join(attach_lines)

    result = (
        f"Message ID: {data.get('message_id', message_id)}\n"
        f"Thread ID: {data.get('thread_id', '?')}\n"
        f"From: {display}\n"
        f"To: {to_str}\n"
        + (f"CC: {cc_str}\n" if cc_str else "")
        + f"Subject: {subject}\n"
        f"Date: {ts}\n"
        f"{attach_str}\n"
        f"\n{body}"
    )
    return result, True


def _send_email(to, subject, body):
    """Send an email from the default inbox."""
    inbox_id = _get_default_inbox_id()
    if not inbox_id:
        return "No default inbox configured.", False

    # Support comma-separated recipients
    recipients = [addr.strip() for addr in to.split(",") if addr.strip()]
    if not recipients:
        return "No valid recipient address.", False

    payload = {
        "to": recipients,
        "subject": subject or "(no subject)",
        "text": body,
    }

    data, err = _api_post(f"/inboxes/{inbox_id}/messages/send", payload)
    if err:
        return err, False

    msg_id = data.get("message_id", "?")
    return f"Email sent successfully to {', '.join(recipients)}.\nSubject: {subject or '(no subject)'}\nMessage ID: {msg_id}", True


def _reply_email(message_id, body, reply_all=False):
    """Reply to an email."""
    inbox_id = _get_default_inbox_id()
    if not inbox_id:
        return "No default inbox configured.", False

    endpoint = f"/inboxes/{inbox_id}/messages/{message_id}/reply"
    if reply_all:
        endpoint = f"/inboxes/{inbox_id}/messages/{message_id}/reply-all"

    payload = {"text": body}

    data, err = _api_post(endpoint, payload)
    if err:
        return err, False

    msg_id = data.get("message_id", "?")
    mode = "reply-all" if reply_all else "reply"
    return f"Email {mode} sent successfully.\nMessage ID: {msg_id}", True


def _list_inboxes():
    """List all AgentMail inboxes."""
    data, err = _api_get("/inboxes", params={"limit": 25})
    if err:
        return err, False

    inboxes = data.get("inboxes", [])
    if not inboxes:
        return "No inboxes found. Create one in Settings \u2192 Plugins \u2192 AgentMail.", True

    default_id = _get_default_inbox_id()
    lines = [f"AgentMail Inboxes ({len(inboxes)})\n"]
    for ib in inboxes:
        iid = ib.get("inbox_id", "?")
        email = ib.get("email", "?")
        name = ib.get("display_name", "")
        is_default = " \u2b50 DEFAULT" if iid == default_id else ""
        lines.append(f"  \u2022 {email}{' (' + name + ')' if name else ''}{is_default}")
        lines.append(f"    ID: {iid}")
    return "\n".join(lines), True


def _search_threads(count=10):
    """List recent email threads."""
    inbox_id = _get_default_inbox_id()
    if not inbox_id:
        return "No default inbox configured.", False

    count = max(1, min(count, 25))
    data, err = _api_get(f"/inboxes/{inbox_id}/threads", params={"limit": count})
    if err:
        return err, False

    threads = data.get("threads", [])
    if not threads:
        return "No threads found.", True

    lines = [f"Email Threads ({len(threads)})\n"]
    for t in threads:
        tid = t.get("thread_id", "?")
        subject = t.get("subject", "(no subject)")
        preview = (t.get("preview") or "")[:60]
        msg_count = t.get("message_count", 0)
        senders = t.get("senders", [])
        sender_str = ", ".join(
            s.get("name") or s.get("address", "?") if isinstance(s, dict) else str(s)
            for s in senders[:3]
        )
        last_id = t.get("last_message_id", "")

        lines.append(f"  Thread: {subject} ({msg_count} message{'s' if msg_count != 1 else ''})")
        lines.append(f"    From: {sender_str}")
        if preview:
            lines.append(f"    Preview: {preview}")
        lines.append(f"    Thread ID: {tid[:8]}  |  Last Message: {last_id[:8] if last_id else '?'}")
        lines.append("")

    return "\n".join(lines), True
