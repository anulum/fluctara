// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Sign-in and session termination in the dashboard

window.authPanel = {
    signingOut: false,
    activate() { this._renderState(); },
    deactivate() {},

    _renderState() {
        const token = localStorage.getItem('fluctara_token');
        document.getElementById('auth-logged-out').classList.toggle('hidden', !!token);
        document.getElementById('auth-logged-in').classList.toggle('hidden', !token);
        if (token && !this.signingOut) {
            document.getElementById('auth-sign-out-warning')?.remove();
            this._loadProfile();
        }
    },

    async register() {
        const email = document.getElementById('auth-email').value.trim();
        const password = document.getElementById('auth-password').value;
        const name = document.getElementById('auth-name').value.trim();
        if (!email || !password) { toast('Email and password required', 'warn'); return; }
        try {
            await api.post('/api/v1/auth/register', { email, password, display_name: name || email.split('@')[0] });
            localStorage.removeItem('fluctara_token');
            toast('Check your email to verify this account, then sign in.', 'success');
            this._renderState();
        } catch (e) { toast(e.message, 'error'); }
    },

    async login() {
        const email = document.getElementById('auth-email').value.trim();
        const password = document.getElementById('auth-password').value;
        try {
            const d = await api.post('/api/v1/auth/login', { email, password });
            document.getElementById('auth-password').value = '';
            localStorage.setItem('fluctara_token', d.token);
            toast('Logged in', 'success');
            this._renderState();
        } catch (e) { toast(e.message, 'error'); }
    },

    async logout() {
        if (this.signingOut) return;
        this.signingOut = true;
        const account = localStorage.getItem('fluctara_token');
        let confirmed = false;
        try {
            const result = await request('POST', '/api/v1/auth/logout', undefined, {
                signal: AbortSignal.timeout(15000),
            });
            confirmed = result.status === 'logged_out';
        } catch {
            // Even with no connection, clear the details on this device.
        } finally {
            this.signingOut = false;
        }
        const current = localStorage.getItem('fluctara_token');
        if (current && current !== account) return this._renderState();
        localStorage.removeItem('fluctara_token');
        document.getElementById('auth-sign-out-warning')?.remove();
        this._clearProfile();
        window.dispatchEvent(new CustomEvent('auth-expired'));
        if (confirmed) {
            toast('Logged out', 'info');
            document.getElementById('auth-email').focus();
            return;
        }
        const warning = document.createElement('div');
        warning.id = 'auth-sign-out-warning';
        warning.setAttribute('role', 'alert');
        const message = document.createElement('p');
        message.textContent = 'Sign-out not confirmed. The browser session may still be active. Reconnect and try again.';
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'btn btn-danger';
        retry.textContent = 'Retry sign-out';
        retry.addEventListener('click', () => this.logout());
        warning.append(message, retry);
        document.getElementById('auth-logged-out').prepend(warning);
        retry.focus();
    },

    _clearProfile() {
        for (const id of ['auth-email', 'auth-name', 'auth-password']) {
            document.getElementById(id).value = '';
        }
        document.getElementById('auth-profile-name').textContent = '';
        document.getElementById('auth-profile-email').textContent = '';
        this._renderState();
    },

    async _loadProfile() {
        const account = localStorage.getItem('fluctara_token');
        try {
            const d = await api.get('/api/v1/auth/me');
            if (this.signingOut || account !== localStorage.getItem('fluctara_token')) return;
            document.getElementById('auth-profile-name').textContent = d.display_name || d.email;
            document.getElementById('auth-profile-email').textContent = d.email;
        } catch {
            const current = localStorage.getItem('fluctara_token');
            if (this.signingOut || (current && current !== account)) return;
            localStorage.removeItem('fluctara_token');
            this._clearProfile();
        }
    }
};

window.addEventListener('storage', event => {
    if (event.key !== 'fluctara_token' && event.key !== null) return;
    if (!localStorage.getItem('fluctara_token')) window.authPanel._clearProfile();
});
