window.authPanel = {
    activate() { this._renderState(); },
    deactivate() {},

    _renderState() {
        const token = localStorage.getItem('fluctara_token');
        document.getElementById('auth-logged-out').classList.toggle('hidden', !!token);
        document.getElementById('auth-logged-in').classList.toggle('hidden', !token);
        if (token) this._loadProfile();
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
            localStorage.setItem('fluctara_token', d.token);
            toast('Logged in', 'success');
            this._renderState();
        } catch (e) { toast(e.message, 'error'); }
    },

    logout() {
        localStorage.removeItem('fluctara_token');
        toast('Logged out', 'info');
        this._renderState();
    },

    async _loadProfile() {
        try {
            const d = await api.get('/api/v1/auth/me');
            document.getElementById('auth-profile-name').textContent = d.display_name || d.email;
            document.getElementById('auth-profile-email').textContent = d.email;
        } catch {
            localStorage.removeItem('fluctara_token');
            this._renderState();
        }
    }
};
