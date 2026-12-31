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
    _file: null,
    _source: null,
    _gain: null,
    _frame: null,
    _playback: null,
    _policy: null,
    _request: null,

    activate() {
        this._switchSub('binaural');
    },

    /** Stop playback and release the previous file before leaving the view. */
    deactivate() {
        this._request = null;
        this._clearPlayer();
    },

    /** Never let a late render replace the file for a different tab. */
    _switchSub(name) {
        if (name !== this._currentSub) {
            this._request = null;
            this._clearPlayer();
        }
        this._currentSub = name;
        document.querySelectorAll('#panel-audio .sub-tab').forEach(tab => {
            const current = tab.dataset.sub === name;
            tab.classList.toggle('active', current);
            tab.setAttribute('aria-pressed', String(current));
        });
        document.querySelectorAll('#panel-audio .sub-panel').forEach(p => p.classList.toggle('hidden', p.id !== `audio-${name}`));
    },

    /** A standalone static copy may support local synthesis. The server forbids compilation. */
    async _localSynthesis() {
        this._policy ??= fetch(location.pathname, { method: 'HEAD' })
            .then(response => response.ok && !response.headers.has('Content-Security-Policy'))
            .catch(() => false);
        return await this._policy && window.fluctaraWasm && window.fluctaraWasm.ready();
    },

    async generate(type) {
        const form = document.getElementById(`audio-${type}`);
        const body = {};
        for (const field of form.querySelectorAll('[data-param]')) {
            if (!field.reportValidity()) return;
            body[field.dataset.param] = field.type === 'select-one' ? field.value : field.valueAsNumber;
        }
        const request = {};
        this._request = request;
        this._clearPlayer();
        const btn = form.querySelector('.btn-primary');
        btn.disabled = true;
        btn.textContent = 'Generating...';

        try {
            let samples;
            let sampleRate;
            const binaural = type === 'binaural';
            if (type !== 'noise' && await this._localSynthesis()) {
                sampleRate = window.fluctaraWasm.sampleRate();
                const frames = Math.floor(sampleRate * body.duration_s);
                samples = binaural
                    ? await window.fluctaraWasm.generateBinaural(
                        body.carrier_hz, body.beat_hz, body.amplitude, frames)
                    : await window.fluctaraWasm.generateIsochronic(
                        body.carrier_hz, body.pulse_hz, body.amplitude, 0.5, frames);
            }
            if (request !== this._request) return;
            const file = samples
                ? this._samplesToWavBlob(samples, sampleRate, binaural ? 2 : 1)
                : await api.binary(`/api/v1/audio/${type}`, body);
            if (request !== this._request) return;
            this._showFile(file, type, body.duration_s);
            toast('Audio generated', 'success');
        } catch (e) {
            if (request === this._request) toast(e.message, 'error');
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

    /** End the current source, including a decode which is still in progress. */
    _halt(state, position) {
        this._playback = null;
        cancelAnimationFrame(this._frame);
        if (this._source) {
            const source = this._source;
            this._source = null;
            source.stop();
            source.disconnect();
        }
        this._time(position);
        document.getElementById('audio-play').disabled = false;
        document.getElementById('audio-play').textContent = 'Play';
        document.getElementById('audio-stop').disabled = position === 0;
        document.getElementById('audio-status').textContent = state;
    },

    _time(position) {
        const seek = document.getElementById('audio-position');
        seek.value = position;
        document.getElementById('audio-time').textContent = `${seek.value} / ${seek.max} s`;
    },

    /** Start only on a user gesture. Feed the downloaded bytes directly to Web Audio. */
    async togglePlayback() {
        const seek = document.getElementById('audio-position');
        if (this._source) {
            this._halt('Paused', seek.valueAsNumber);
            return;
        }
        const play = document.getElementById('audio-play');
        const status = document.getElementById('audio-status');
        const file = this._file;
        const playback = {};
        this._playback = playback;
        const current = apply => {
            if (playback === this._playback) apply();
        };
        play.disabled = true;
        document.getElementById('audio-stop').disabled = false;
        status.textContent = 'Loading…';
        try {
            const ctx = this._audioCtx ??= new AudioContext();
            await ctx.resume();
            file.buffer ??= await ctx.decodeAudioData(await file.blob.arrayBuffer());
            current(() => this._beginPlayback(ctx, file.buffer));
        } catch {
            current(() => {
                this._halt('Playback unavailable. Download the WAV instead.', 0);
            });
        }
    },

    /** Only a still-current decode may attach an output source or start its clock. */
    _beginPlayback(ctx, buffer) {
        const seek = document.getElementById('audio-position');
        const play = document.getElementById('audio-play');
        const status = document.getElementById('audio-status');
        if (!this._gain) {
            this._gain = ctx.createGain();
            this._gain.connect(ctx.destination);
        }
        this._gain.gain.value = document.getElementById('audio-volume').valueAsNumber / 100;
        const source = ctx.createBufferSource();
        source.buffer = buffer;
        source.connect(this._gain);
        const offset = seek.valueAsNumber >= buffer.duration ? 0 : seek.valueAsNumber;
        const start = ctx.currentTime - offset;
        source.addEventListener('ended', () => {
            if (source === this._source) this._halt('Finished', 0);
        });
        source.start(0, offset);
        this._source = source;
        const tick = () => {
            this._time(ctx.currentTime - start);
            this._frame = requestAnimationFrame(tick);
        };
        tick();
        status.textContent = 'Playing';
        play.disabled = false;
        play.textContent = 'Pause';
    },

    /** Remove a superseded WAV from both the transport and the download link. */
    _clearPlayer() {
        if (!this._file) return;
        this._halt('', 0);
        this._audioCtx?.close();
        this._audioCtx = null;
        this._gain = null;
        document.getElementById('audio-player').classList.add('hidden');
        const link = document.getElementById('audio-download');
        link.removeAttribute('href');
        link.classList.add('hidden');
        URL.revokeObjectURL(this._file.url);
        this._file = null;
    },

    /** Generating a file and choosing to listen are separate actions. */
    _showFile(blob, label, duration) {
        this._file = { blob, url: URL.createObjectURL(blob) };
        document.getElementById('audio-position').max = duration;
        this._halt('Ready', 0);
        document.getElementById('audio-player').classList.remove('hidden');
        const dl = document.getElementById('audio-download');
        dl.href = this._file.url;
        dl.download = `fluctara_${label}_${Date.now()}.wav`;
        dl.classList.remove('hidden');
    }
};

for (const tab of document.querySelectorAll('#panel-audio .sub-tab')) {
    tab.addEventListener('click', () => window.audioPanel._switchSub(tab.dataset.sub));
}
for (const slider of document.querySelectorAll('#panel-audio .sub-panel input[type="range"]')) {
    const output = document.getElementById(slider.id + '-value');
    slider.addEventListener('input', () => { output.value = slider.value; });
}

document.getElementById('audio-play').addEventListener('click', () => window.audioPanel.togglePlayback());
document.getElementById('audio-stop').addEventListener('click', () => window.audioPanel._halt('Stopped', 0));
document.getElementById('audio-position').addEventListener('input', event => {
    window.audioPanel._halt('Paused', event.target.valueAsNumber);
});
document.getElementById('audio-volume').addEventListener('input', event => {
    document.getElementById('audio-volume-value').value = event.target.value;
    const gain = window.audioPanel._gain;
    if (gain) gain.gain.setTargetAtTime(event.target.valueAsNumber / 100, gain.context.currentTime, 0.01);
});
window.addEventListener('pagehide', window.audioPanel.deactivate.bind(window.audioPanel));
