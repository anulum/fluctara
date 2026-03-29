window.webxrPanel = {
    async activate() { await this.loadEnvironments(); },
    deactivate() {},

    async loadEnvironments() {
        try {
            const d = await api.get('/api/v1/webxr/environments');
            const el = document.getElementById('xr-environments');
            if (!d.environments.length) { el.innerHTML = '<p class="text-muted">No environments available</p>'; return; }
            el.innerHTML = d.environments.map(e => `<div class="card">
                <div class="flex-between"><h4>${e.environment}</h4><span class="badge badge-blue">${e.id}</span></div>
                <div class="text-sm text-muted">Reverb: ${e.audio_reverb} · Particles: ${e.particle_count}</div>
                <div class="text-sm mono" style="margin-top:4px">Ambient: ${e.ambient_intensity} · Fog: ${e.fog_density}</div>
            </div>`).join('');
        } catch (e) { toast(e.message, 'error'); }
    },

    async createSession() {
        const session_type = document.getElementById('xr-type').value;
        const environment = document.getElementById('xr-environments').dataset.selected;
        const visualization = document.getElementById('xr-viz').value;
        if (!session_type) { toast('Session type required', 'warn'); return; }
        try {
            const d = await api.post('/api/v1/webxr/sessions', { session_type, environment, visualization });
            const el = document.getElementById('xr-session');
            el.innerHTML = `<div class="card">
                <div class="flex-between"><h4>Session ${d.session_id}</h4><span class="badge badge-green">${d.state}</span></div>
                <div class="grid-2" style="margin-top:var(--space-sm)">
                    <div><span class="text-sm text-muted">Type:</span> <span class="mono">${d.session_type}</span></div>
                    <div><span class="text-sm text-muted">Viz:</span> <span class="mono">${d.visualization}</span></div>
                </div>
                ${d.audio_sources ? `<div class="text-sm" style="margin-top:4px">Audio: ${d.audio_sources.map(s => s.name).join(', ')}</div>` : ''}
            </div>`;
            toast('XR session created', 'success');
        } catch (e) { toast(e.message, 'error'); }
    }
};
