"""AgentMail's contract with Sapphire's dynamic select and event scheduler."""
import asyncio
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import daemon
from routes import api


class AgentMailTriggers(unittest.TestCase):
    def test_inbox_options_save_provider_ids_as_accounts(self):
        manifest = json.loads(Path(daemon.__file__).with_name("plugin.json").read_text())
        source, = manifest["capabilities"]["daemon"]["event_sources"]
        field = next(f for f in source["task_fields"] if f["label"] == "Inbox")
        self.assertEqual(field["dynamic"], "/api/plugin/agentmail/inboxes")
        self.assertEqual(field["key"], "account")
        response = Mock(status_code=200)
        response.json.return_value = {"inboxes": [
            {"inbox_id": "id-1", "email": "one@example.org", "display_name": "One"},
            {"inbox_id": "two@example.org"},
            {"display_name": "Missing ID"},
        ]}
        with patch.object(api, "_headers", return_value={"Authorization": "test"}), \
             patch.object(api, "_get_default_inbox", return_value="id-1"), \
             patch.object(api.http_requests, "get", return_value=response):
            data = asyncio.run(api.list_inboxes())
        self.assertTrue(data["inboxes"][0]["is_default"])
        self.assertEqual(data["options"], [
            {"value": "id-1", "label": "One <one@example.org>"},
            {"value": "two@example.org", "label": "two@example.org"},
        ])

    def setUp(self):
        self.loader = Mock()
        self.config = {"account": "b@example.org", "filter": None}
        self.loader.tasks_for_source.return_value = [{"trigger_config": self.config}]
        self.loader.active_daemon_accounts.return_value = {"b@example.org"}
        self.messages = [{"message_id": "existing"}]
        self.get = Mock()
        self.get.return_value.status_code = 200
        self.get.return_value.json.return_value = {"messages": self.messages}
        patches = [
            patch.object(daemon, "_plugin_loader", self.loader),
            patch.object(daemon, "_last_seen", {}),
            patch.object(daemon, "_warned_unscoped", False),
            patch.object(daemon, "_get_api_key", return_value="test"),
            patch.object(daemon.http_requests, "get", self.get),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_poll_selected_inboxes_and_route_new_mail_once(self):
        self.loader.tasks_for_source.return_value.append(
            {"trigger_config": {"account": "a@example.org"}}
        )
        self.loader.active_daemon_accounts.return_value = {"a@example.org", "b@example.org"}
        daemon._check_inboxes()
        self.loader.active_daemon_accounts.assert_called_once_with("agentmail_message")
        self.loader.emit_daemon_event.assert_not_called()
        self.assertCountEqual([call.args[0] for call in self.get.call_args_list], [
            f"{daemon.API_BASE}/inboxes/{account}/messages"
            for account in ("a@example.org", "b@example.org")
        ])

        # The same message is outbound for A and inbound for B.
        self.messages.append({"message_id": "new", "from": "a@example.org", "subject": "Hello"})
        daemon._check_inboxes()
        daemon._check_inboxes()
        self.loader.emit_daemon_event.assert_called_once()
        source, payload = self.loader.emit_daemon_event.call_args.args
        self.assertEqual(source, "agentmail_message")
        event = json.loads(payload)
        self.assertEqual(event["message_id"], "new")
        self.assertEqual(event["inbox"], "b@example.org")
        self.assertEqual(event["account"], event["inbox"])

    def test_legacy_task_pauses_polling_until_reselected(self):
        legacy = {"inbox": "a@example.org", "auto_reply": True}
        self.loader.tasks_for_source.return_value.append({"trigger_config": legacy})
        with self.assertLogs(daemon.logger, level="WARNING") as logs:
            daemon._check_inboxes()
            daemon._check_inboxes()
        self.assertEqual(len(logs.output), 1)
        self.get.assert_not_called()
        self.assertNotIn("account", legacy)

        legacy["account"] = legacy.pop("inbox")
        self.loader.active_daemon_accounts.return_value.add(legacy["account"])
        daemon._check_inboxes()
        self.assertEqual(self.get.call_count, 2)
        self.loader.emit_daemon_event.assert_not_called()

    def test_existing_account_filter_still_works(self):
        self.config.clear()
        self.config["filter"] = {"account": "b@example.org"}
        daemon._check_inboxes()
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.args[0], f"{daemon.API_BASE}/inboxes/b@example.org/messages")

    def test_unscoped_task_added_during_poll_defers_delivery(self):
        daemon._check_inboxes()
        self.messages.append({"message_id": "new", "from": "sender@example.org"})
        self.loader.tasks_for_source.side_effect = [
            [{"trigger_config": self.config}], [{"trigger_config": {"account": ""}}],
        ]
        with self.assertLogs(daemon.logger, level="WARNING"):
            daemon._check_inboxes()
        self.loader.emit_daemon_event.assert_not_called()
        self.loader.tasks_for_source.side_effect = None
        daemon._check_inboxes()
        self.loader.emit_daemon_event.assert_called_once()
