window.cymaticsPanel = {
    _canvas: null,
    activate() {
        if (!this._canvas) {
            this._canvas = document.getElementById('cym-canvas');
            this._ctx = this._canvas.getContext('2d');
        }
    },
    deactivate() {},

    async generateChladni() {
        const m = parseInt(document.getElementById('cym-m').value) || 3;
        const n = parseInt(document.getElementById('cym-n').value) || 5;
        const res = parseInt(document.getElementById('cym-res').value) || 64;
        try {
            const d = await api.post('/api/v1/cymatics/chladni', { m, n, resolution: res });
            this._renderHeatmap(d.data);
            document.getElementById('cym-info').textContent = `Chladni (${m},${n}) — nodal fraction: ${(d.nodal_fraction * 100).toFixed(1)}%`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateLissajous() {
        const fx = parseFloat(document.getElementById('cym-fx').value) || 3;
        const fy = parseFloat(document.getElementById('cym-fy').value) || 4;
        const phase = parseFloat(document.getElementById('cym-phase').value) || 0;
        try {
            const d = await api.post('/api/v1/cymatics/lissajous', { freq_x: fx, freq_y: fy, phase });
            this._renderLissajous(d.x, d.y);
            document.getElementById('cym-info').textContent = `Lissajous (${fx}:${fy}), phase=${phase.toFixed(2)}`;
        } catch (e) { toast(e.message, 'error'); }
    },

    async generateSCPN() {
        const layer = parseInt(document.getElementById('cym-layer').value) || 7;
        try {
            const d = await api.get(`/api/v1/cymatics/scpn/${layer}`);
            this._renderHeatmap(d.data);
            document.getElementById('cym-info').textContent = `SCPN Layer ${layer} — nodal: ${(d.nodal_fraction * 100).toFixed(1)}%`;
        } catch (e) { toast(e.message, 'error'); }
    },

    _renderHeatmap(data) {
        const c = this._canvas;
        const ctx = this._ctx;
        const size = data.length;
        c.width = c.height = 280;
        const px = c.width / size;
        for (let i = 0; i < size; i++) {
            for (let j = 0; j < size; j++) {
                const v = (data[i][j] + 1) / 2;
                const r = Math.round(v * 40 + 10);
                const g = Math.round(v * 200 + 30);
                const b = Math.round(v * 255);
                ctx.fillStyle = `rgb(${r},${g},${b})`;
                ctx.fillRect(j * px, i * px, px + 0.5, px + 0.5);
            }
        }
    },

    _renderLissajous(xs, ys) {
        const c = this._canvas;
        const ctx = this._ctx;
        c.width = c.height = 280;
        ctx.clearRect(0, 0, 280, 280);
        ctx.strokeStyle = '#00d4ff';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        for (let i = 0; i < xs.length; i++) {
            const x = (xs[i] + 1) * 130 + 10;
            const y = (ys[i] + 1) * 130 + 10;
            if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.stroke();
    }
};
