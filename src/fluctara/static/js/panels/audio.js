// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Audio Panel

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
            const wasmReady = window.fluctaraWasm && await window.fluctaraWasm.ready();
            if (wasmReady && (type === 'binaural' || type === 'isochronic')) {
                const sampleRate = window.fluctaraWasm.sampleRate();
                const duration = body.duration_seconds || body.duration || 5;
                const numSamples = Math.floor(sampleRate * duration);
                let samples = null;
                let channels = 1;
                if (type === 'binaural') {
                    samples = await window.fluctaraWasm.generateBinaural(
                        body.carrier_frequency || body.carrier_hz || 220,
                        body.beat_frequency || body.beat_hz || 10,
                        body.amplitude || 0.5,
                        numSamples,
                    );
                    channels = 2;
                } else {
                    samples = await window.fluctaraWasm.generateIsochronic(
                        body.carrier_frequency || body.carrier_hz || 220,
                        body.pulse_frequency || body.pulse_hz || 10,
                        body.amplitude || 0.5,
                        body.duty_cycle || 0.5,
                        numSamples,
                    );
                }
                if (samples) {
                    const blob = this._samplesToWavBlob(samples, sampleRate, channels);
                    this._playBlob(blob, type);
                    toast('Audio generated (WASM)', 'success');
                    return;
                }
            }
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

    _samplesToWavBlob(samples, sampleRate, channels) {
        const bytesPerSample = 2;
        const blockAlign = channels * bytesPerSample;
        const byteRate = sampleRate * blockAlign;
        const dataSize = samples.length * bytesPerSample;
        const buffer = new ArrayBuffer(44 + dataSize);
        const view = new DataView(buffer);
        let offset = 0;
        const writeStr = (s) => { for (let i = 0; i < s.length; i++) view.setUint8(offset++, s.charCodeAt(i)); };
        writeStr('RIFF');
        view.setUint32(offset, 36 + dataSize, true); offset += 4;
        writeStr('WAVE');
        writeStr('fmt ');
        view.setUint32(offset, 16, true); offset += 4;
        view.setUint16(offset, 1, true); offset += 2;
        view.setUint16(offset, channels, true); offset += 2;
        view.setUint32(offset, sampleRate, true); offset += 4;
        view.setUint32(offset, byteRate, true); offset += 4;
        view.setUint16(offset, blockAlign, true); offset += 2;
        view.setUint16(offset, 16, true); offset += 2;
        writeStr('data');
        view.setUint32(offset, dataSize, true); offset += 4;
        for (let i = 0; i < samples.length; i++) {
            const s = Math.max(-1, Math.min(1, samples[i]));
            view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
            offset += 2;
        }
        return new Blob([buffer], { type: 'audio/wav' });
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
