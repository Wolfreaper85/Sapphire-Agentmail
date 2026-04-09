// AgentMail settings plugin
// Manages API key, inbox creation, and default inbox selection.

import { registerPluginSettings } from '/static/shared/plugin-registry.js';

const CSRF = () => document.querySelector('meta[name="csrf-token"]')?.content || '';
const API = '/api/plugin/agentmail';

function esc(s) {
    const d = document.createElement('div');
    d.textContent = s || '';
    return d.innerHTML;
}

export default {
    name: 'agentmail',

    init(container) {
        registerPluginSettings({
            id: 'agentmail',
            name: 'AgentMail',
            icon: '\u{1F4E8}',
            helpText: 'AI-native email for your personas via agentmail.to. Free tier: 3 inboxes, 3K emails/month.',
            render: (c) => _render(c),
            load: async () => ({}),
            save: async () => ({ success: true }),
            getSettings: () => ({}),
        });
    },

    destroy() {}
};


async function _render(container) {
    container.innerHTML = `
        <div class="am-section">
            <h3>\u{1F511} Connection</h3>
            <div id="am-status" class="am-status">Checking...</div>
        </div>

        <div class="am-section">
            <h3>\u{1F4EC} Inboxes</h3>
            <div id="am-inbox-list" class="am-inbox-list">Loading...</div>
            <div class="am-create-row" id="am-create-row">
                <input type="text" id="am-new-username" placeholder="username (e.g. lexi.sapphire)" class="am-input">
                <input type="text" id="am-new-display" placeholder="Display Name (e.g. Lexi Sapphire)" class="am-input">
                <button id="am-create-btn" class="am-btn am-btn-primary">\u{2795} Create Inbox</button>
            </div>
        </div>

        <div class="am-section">
            <h3>\u{1F4A1} Quick Start</h3>
            <ol class="am-steps">
                <li>Sign up at <strong>agentmail.to</strong> and grab your API key</li>
                <li>Enter the API key in Settings \u2192 AgentMail plugin settings</li>
                <li>Create an inbox above (e.g. <code>lexi.sapphire@agentmail.to</code>)</li>
                <li>Add <code>am_get_inbox</code>, <code>am_send_email</code>, etc. to your persona's toolset</li>
                <li>Your agents can now send and receive email!</li>
            </ol>
        </div>
    `;

    // Bind create button
    container.querySelector('#am-create-btn').addEventListener('click', () => _createInbox(container));

    // Load status and inboxes
    _loadStatus(container);
    _loadInboxes(container);
}


async function _loadStatus(container) {
    const el = container.querySelector('#am-status');
    if (!el) return;

    try {
        const resp = await fetch(`${API}/status`, { headers: { 'X-CSRF-Token': CSRF() } });
        const data = await resp.json();

        if (data.connected) {
            el.innerHTML = `<span class="am-connected">\u{2705} Connected</span> \u2014 ${data.inbox_count || 0} inbox(es)`;
        } else {
            el.innerHTML = `<span class="am-disconnected">\u{274C} Not connected</span> \u2014 ${esc(data.error || 'Check API key')}`;
        }
    } catch (e) {
        el.innerHTML = `<span class="am-disconnected">\u{274C} Error</span> \u2014 ${esc(String(e))}`;
    }
}


async function _loadInboxes(container) {
    const el = container.querySelector('#am-inbox-list');
    if (!el) return;

    try {
        const resp = await fetch(`${API}/inboxes`, { headers: { 'X-CSRF-Token': CSRF() } });
        const data = await resp.json();

        if (data.error) {
            el.innerHTML = `<div class="am-empty">${esc(data.error)}</div>`;
            return;
        }

        const inboxes = data.inboxes || [];
        if (!inboxes.length) {
            el.innerHTML = '<div class="am-empty">No inboxes yet. Create one below.</div>';
            return;
        }

        el.innerHTML = inboxes.map(ib => `
            <div class="am-inbox-card${ib.is_default ? ' am-inbox-default' : ''}">
                <div class="am-inbox-info">
                    <span class="am-inbox-email">${esc(ib.email)}</span>
                    ${ib.display_name ? `<span class="am-inbox-name">${esc(ib.display_name)}</span>` : ''}
                    ${ib.is_default ? '<span class="am-inbox-badge">\u{2B50} DEFAULT</span>' : ''}
                </div>
                <div class="am-inbox-actions">
                    ${!ib.is_default ? `<button class="am-btn am-btn-sm am-set-default" data-id="${esc(ib.inbox_id)}">Set Default</button>` : ''}
                    <button class="am-btn am-btn-sm am-btn-danger am-delete-inbox" data-id="${esc(ib.inbox_id)}">Delete</button>
                </div>
            </div>
        `).join('');

        // Bind set-default buttons
        el.querySelectorAll('.am-set-default').forEach(btn => {
            btn.addEventListener('click', async () => {
                const id = btn.dataset.id;
                try {
                    await fetch('/api/webui/plugins/agentmail/settings', {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': CSRF() },
                        body: JSON.stringify({ default_inbox_id: id }),
                    });
                    _loadInboxes(container);
                    _loadStatus(container);
                } catch (e) {
                    alert('Failed to set default: ' + e);
                }
            });
        });

        // Bind delete buttons
        el.querySelectorAll('.am-delete-inbox').forEach(btn => {
            btn.addEventListener('click', async () => {
                const id = btn.dataset.id;
                if (!confirm('Delete this inbox? All emails in it will be lost.')) return;
                try {
                    await fetch(`${API}/inboxes/${encodeURIComponent(id)}`, {
                        method: 'DELETE',
                        headers: { 'X-CSRF-Token': CSRF() },
                    });
                    _loadInboxes(container);
                    _loadStatus(container);
                } catch (e) {
                    alert('Delete failed: ' + e);
                }
            });
        });
    } catch (e) {
        el.innerHTML = `<div class="am-empty">Error loading inboxes: ${esc(String(e))}</div>`;
    }
}


async function _createInbox(container) {
    const usernameInput = container.querySelector('#am-new-username');
    const displayInput = container.querySelector('#am-new-display');
    const btn = container.querySelector('#am-create-btn');

    const username = (usernameInput?.value || '').trim();
    const displayName = (displayInput?.value || '').trim();

    btn.disabled = true;
    btn.textContent = 'Creating...';

    try {
        const resp = await fetch(`${API}/inboxes`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': CSRF() },
            body: JSON.stringify({ username, display_name: displayName }),
        });
        const data = await resp.json();

        if (data.error) {
            alert('Failed: ' + data.error);
        } else {
            usernameInput.value = '';
            displayInput.value = '';
            _loadInboxes(container);
            _loadStatus(container);
        }
    } catch (e) {
        alert('Create failed: ' + e);
    } finally {
        btn.disabled = false;
        btn.textContent = '\u{2795} Create Inbox';
    }
}
