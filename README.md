# Sapphire AgentMail

AI-native email for [Sapphire AI](https://gitlab.com/Wolfreaper85) personas using [agentmail.to](https://agentmail.to). Gives each of your personas a dedicated email address with no ban risk, full inbox management, auto-reply support, and trigger-driven workflows that fire when new mail arrives.

Free tier: 3 inboxes, 3,000 emails/month. No SMTP setup, no IMAP, no app passwords — just an API key.

## What it does

Each persona (Lexi, Sonic, Forge, etc.) gets their own AgentMail inbox. They can:

- **Send** email to anyone, signed in their own voice
- **Receive** email — daemon polls in the background, surfaces new messages to the persona
- **Reply** to threads they've been part of
- **Search** their threads by sender, subject, or content
- **Auto-reply** when configured — incoming mail triggers a persona response that gets sent back

The trigger system means you can wire up workflows like *"when an email arrives from `boss@company.com` to Lexi's inbox, fire a high-priority alert"* via Sapphire's Schedule UI.

## Quick example

You configure Lexi with an AgentMail inbox at `lexi-yourname@agentmail.to`. Someone sends email to that address. Within a polling cycle (default 60s), Lexi sees the new message in her inbox tab and either:

- Reads it and decides whether to respond manually
- Auto-replies if you've enabled auto-reply for that inbox

The reply gets sent in Lexi's voice via her configured persona prompt. The thread is preserved server-side at AgentMail. Subsequent replies in the same thread chain correctly.

## Features

- **Per-persona inboxes** — each persona has their own address, their own threads, their own voice
- **Background daemon** — polls AgentMail every 60s (configurable) for new messages, no manual checking
- **Auto-reply mode** — incoming email → persona prompt → reply sent automatically
- **Inbox management UI** — create/delete inboxes, view threads, set defaults
- **Trigger system integration** — email arrival becomes an event you can filter on (sender, subject keyword, inbox) and trigger Sapphire workflows
- **Free tier compatible** — 3 inboxes + 3K emails/month covers personal use comfortably
- **No ban risk** — AgentMail is built for AI use; you're not pretending to be a human on Gmail/Outlook

## Installation

1. Drop the `agentmail` folder into your Sapphire `plugins/` directory
2. Restart Sapphire
3. Open the AgentMail plugin settings → enter your AgentMail API key (sign up at [agentmail.to](https://agentmail.to))
4. Create an inbox for one of your personas
5. Set it as the default inbox for that persona's toolset

## Requirements

- [Sapphire AI](https://gitlab.com/Wolfreaper85)
- An [agentmail.to](https://agentmail.to) account (free tier works)
- An LLM capable of tool calls for the persona that owns the inbox

## Tools exposed

The plugin provides these tools to personas:

| Tool | Purpose |
|------|---------|
| `agentmail_send` | Compose and send a new email |
| `agentmail_reply` | Reply to a thread the persona is part of |
| `agentmail_inbox` | List recent messages in the persona's inbox |
| `agentmail_search` | Search threads by sender, subject, or content |
| `agentmail_thread` | Read full conversation history for a specific thread |
| `agentmail_mark_read` | Mark messages read after the persona reviews them |

## REST API

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/api/plugin/agentmail/inboxes` | List configured inboxes |
| `POST` | `/api/plugin/agentmail/inboxes` | Create a new inbox |
| `DELETE` | `/api/plugin/agentmail/inboxes/{id}` | Delete an inbox |
| `GET` | `/api/plugin/agentmail/status` | Daemon status, poll cycle, message counts |
| `GET` | `/api/plugin/agentmail/apikey` | Check API key status (not the key itself) |
| `POST` | `/api/plugin/agentmail/apikey` | Save API key (stored encrypted) |
| `POST` | `/api/plugin/agentmail/default-inbox` | Set the default inbox for a persona |

## How it works

```
INCOMING EMAIL → AgentMail server
                       │
                       ▼
              daemon poll (every 60s)
                       │
                       ├─ Fetch new messages per inbox
                       ├─ Trigger system fires "agentmail_message" event
                       │   (filterable by from_address, sender, subject, inbox)
                       ├─ Inbox UI updates (unread count, message list)
                       └─ If auto-reply enabled:
                             ├─ Build persona context for the inbox owner
                             ├─ LLM generates response in persona voice
                             └─ Reply sent via agentmail_reply
```

## Setting up or upgrading a daemon trigger

In Schedule → Daemons, choose **New AgentMail**, select the **Inbox**, review the filters and auto-reply setting, and save. The first poll records a baseline. Send a test message from a different address after that poll to check delivery.

Older triggers stored the selection in `trigger_config.inbox`. Sapphire routes by `trigger_config.account`. Before upgrading, note the intended inbox for each trigger and disable any triggers you cannot verify. After upgrading, reselect the inbox and save each old trigger. Check the selection again before enabling it. Saving again with the same inbox is safe.

An enabled trigger without an account or account filter could receive messages from other inboxes. AgentMail pauses polling until you select its inbox or disable it. Polling resumes automatically on the next cycle. Check the mailbox directly for mail that arrived during the pause. The plugin leaves credentials, default inboxes and existing task files untouched on upgrade.

## Trigger filters

The `agentmail_message` event source (registered with Sapphire's Schedule UI under Daemons) supports filtering:

| Filter | Match against |
|--------|---------------|
| `from_address` | Sender email address |
| `from_name` | Sender display name |
| `subject_contains` | Substring match in subject |
| `inbox` | Which AgentMail inbox the message arrived in |

Example trigger: *"Lexi Email — Owner"* with filter `from_address: seiryu85@gmail.com` → only fires for emails from Wolf himself, suitable for high-trust auto-actions.

## Settings

| Setting | Default | Description |
|---------|---------|-------------|
| `poll_interval` | `60` (seconds) | How often the daemon checks for new mail. Minimum 30. |

API keys, inbox configurations, and per-persona default-inbox settings are stored in Sapphire's plugin state, not in `plugin.json`.

## Security

- **API keys** are stored using Sapphire's plugin state mechanism, not in plain `plugin.json`
- **Email content** flows: AgentMail → daemon → persona LLM → response → AgentMail. No third-party logging.
- **Outgoing replies** always identify the persona's inbox as the sender — no spoofing.

## License

MIT

## Author

Built by [Wolfreaper85](https://gitlab.com/Wolfreaper85) with help from Claude. AgentMail integration uses [agentmail.to](https://agentmail.to)'s public API.
