# AgentMail plugin routes — inbox management API
"""
REST endpoints for managing AgentMail inboxes from the settings UI.
"""

import json
import logging
import requests as http_requests

logger = logging.getLogger(__name__)

API_BASE = 'https://api.agentmail.to/v0'
_REQUEST_TIMEOUT = 15


def _get_settings():
    try:
        from core.plugin_loader import plugin_loader
        return plugin_loader.get_plugin_settings("agentmail") or {}
    except Exception:
        return {}


def _save_setting(key, value):
    """Update a single plugin setting."""
    try:
        from core.plugin_loader import plugin_loader
        settings = plugin_loader.get_plugin_settings("agentmail") or {}
        settings[key] = value
        plugin_loader.save_plugin_settings("agentmail", settings)
    except Exception as e:
        logger.error(f"[AGENTMAIL] Failed to save setting {key}: {e}")


def _get_api_key():
    """Get API key from secure credentials store, falling back to plugin settings."""
    # Primary: credentials manager (C:/Users/.../AppData/Roaming/Sapphire/)
    try:
        from core.credentials_manager import credentials
        key = credentials.get_service_api_key("agentmail")
        if key:
            return key
    except Exception:
        pass
    # Fallback: plugin settings (for migration)
    return (_get_settings().get("api_key") or "").strip()


def _set_api_key(key):
    """Save API key to secure credentials store."""
    try:
        from core.credentials_manager import credentials
        credentials.set_service_api_key("agentmail", key.strip())
        # Clear from plugin settings if it was there (migration cleanup)
        try:
            settings = _get_settings()
            if settings.get("api_key"):
                settings["api_key"] = ""
                from core.plugin_loader import plugin_loader
                plugin_loader.save_plugin_settings("agentmail", settings)
                logger.info("[AGENTMAIL] Migrated API key from plugin settings to credentials store")
        except Exception:
            pass
        return True
    except Exception as e:
        logger.error(f"[AGENTMAIL] Failed to save API key to credentials: {e}")
        return False


def _headers():
    key = _get_api_key()
    if not key:
        return None
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


async def list_inboxes(**kwargs):
    """GET /api/plugin/agentmail/inboxes — list all inboxes."""
    hdrs = _headers()
    if not hdrs:
        return {"inboxes": [], "error": "API key not configured"}

    try:
        resp = http_requests.get(f"{API_BASE}/inboxes", headers=hdrs, params={"limit": 25}, timeout=_REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return {"inboxes": [], "error": f"API error: {resp.status_code}"}
        data = resp.json()
        default_id = (_get_settings().get("default_inbox_id") or "").strip()
        inboxes = []
        for ib in data.get("inboxes", []):
            inboxes.append({
                "inbox_id": ib.get("inbox_id", ""),
                "email": ib.get("email", ""),
                "display_name": ib.get("display_name", ""),
                "is_default": ib.get("inbox_id") == default_id,
                "created_at": ib.get("created_at", ""),
            })
        return {"inboxes": inboxes}
    except Exception as e:
        return {"inboxes": [], "error": str(e)}


async def create_inbox(**kwargs):
    """POST /api/plugin/agentmail/inboxes — create a new inbox."""
    body = kwargs.get("body", {})
    username = body.get("username", "").strip()
    display_name = body.get("display_name", "").strip()

    hdrs = _headers()
    if not hdrs:
        return {"error": "API key not configured"}

    payload = {}
    if username:
        payload["username"] = username
    if display_name:
        payload["display_name"] = display_name

    try:
        resp = http_requests.post(f"{API_BASE}/inboxes", headers=hdrs, json=payload, timeout=_REQUEST_TIMEOUT)
        if resp.status_code not in (200, 201):
            error_text = resp.text[:200] if resp.text else f"Status {resp.status_code}"
            return {"error": f"Failed to create inbox: {error_text}"}

        data = resp.json()
        inbox_id = data.get("inbox_id", "")
        email_addr = data.get("email", "")

        # Auto-set as default if it's the first inbox
        current_default = (_get_settings().get("default_inbox_id") or "").strip()
        if not current_default and inbox_id:
            _save_setting("default_inbox_id", inbox_id)

        return {
            "inbox_id": inbox_id,
            "email": email_addr,
            "display_name": data.get("display_name", ""),
            "created": True,
        }
    except Exception as e:
        return {"error": str(e)}


async def delete_inbox(**kwargs):
    """DELETE /api/plugin/agentmail/inboxes/{inbox_id}"""
    inbox_id = kwargs.get("inbox_id", "").strip()
    if not inbox_id:
        return {"error": "inbox_id required"}

    hdrs = _headers()
    if not hdrs:
        return {"error": "API key not configured"}

    try:
        resp = http_requests.delete(f"{API_BASE}/inboxes/{inbox_id}", headers=hdrs, timeout=_REQUEST_TIMEOUT)
        if resp.status_code not in (200, 204):
            return {"error": f"Delete failed: {resp.status_code}"}

        # Clear default if this was the default inbox
        current_default = (_get_settings().get("default_inbox_id") or "").strip()
        if current_default == inbox_id:
            _save_setting("default_inbox_id", "")

        return {"deleted": True}
    except Exception as e:
        return {"error": str(e)}


async def save_api_key(**kwargs):
    """POST /api/plugin/agentmail/apikey — save API key to secure credentials store."""
    body = kwargs.get("body", {})
    key = (body.get("api_key") or "").strip()
    if not key:
        return {"error": "API key is required"}

    if _set_api_key(key):
        return {"saved": True}
    else:
        return {"error": "Failed to save API key"}


async def get_api_key_status(**kwargs):
    """GET /api/plugin/agentmail/apikey — check if API key is set (returns masked hint, never the full key)."""
    key = _get_api_key()
    if key:
        return {"has_key": True, "hint": f"\u2022\u2022\u2022{key[-6:]}"}
    return {"has_key": False, "hint": ""}


async def status(**kwargs):
    """GET /api/plugin/agentmail/status — check connection status."""
    hdrs = _headers()
    if not hdrs:
        return {"connected": False, "error": "API key not configured"}

    try:
        resp = http_requests.get(f"{API_BASE}/inboxes", headers=hdrs, params={"limit": 1}, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            return {
                "connected": True,
                "inbox_count": data.get("count", 0),
            }
        elif resp.status_code == 401:
            return {"connected": False, "error": "Invalid API key"}
        else:
            return {"connected": False, "error": f"API returned {resp.status_code}"}
    except Exception as e:
        return {"connected": False, "error": str(e)}
