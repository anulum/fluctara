window.audioPanel = {
    _audioCtx: null,
    _currentSub: 'binaural',

    activate() {
        document.querySelectorAll('#panel-audio .sub-tab').forEach(t => {
            t.onclick = () => this._switchSub(t.dataset.sub);
        });
        this._switchSub('binaural');
    },

    deactivate() {},

    _switchSub(name) {
        this._currentSub = name;
        document.querySelectorAll('#panel-audio .sub-tab').forEach(t => t.classList.toggle('active', t.dataset.sub === name));
        document.querySelectorAll('#panel-audio .sub-panel').forEach(p => p.classList.toggle('hidden', p.id !== `audio-${name}`));
    },

    async generate(type) {
        const form = document.getElementById(`audio-${type}`);
        const body = {};
        form.querySelectorAll('[data-param]').forEach(el => {
            const v = el.type === 'number' || el.type === 'range' ? parseFloat(el.value) : el.value;
            body[el.dataset.param] = v;
        });

        const btn = form.querySelector('.btn-primary');
        btn.disabled = true;
        btn.textContent = 'Generating...';

        try {
            const blob = await api.binary(`/api/v1/audio/${type}`, body);
            this._playBlob(blob, type);
            toast('Audio generated', 'success');
        } catch (e) {
            toast(e.message, 'error');
        } finally {
            btn.disabled = false;
            btn.textContent = 'Generate';
        }
    },

    _playBlob(blob, label) {
        const url = URL.createObjectURL(blob);
        const player = document.getElementById('audio-player');
        const dl = document.getElementById('audio-download');
        player.src = url;
        player.style.display = 'block';
        player.play().catch(() => {});
        dl.href = url;
        dl.download = `fluctara_${label}_${Date.now()}.wav`;
        dl.classList.remove('hidden');
    }
};
