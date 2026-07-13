// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser WASM Loader

let _engine = null;
let _initPromise = null;

async function _loadEngine() {
    if (_engine) return _engine;
    if (_initPromise) return _initPromise;
    _initPromise = (async () => {
        try {
            const mod = await import('/static/wasm/fluctara_wasm.js');
            await mod.default('/static/wasm/fluctara_wasm_bg.wasm');
            _engine = new mod.WasmAudioSynthesizer(44100);
            return _engine;
        } catch (e) {
            console.warn('[fluctara-wasm] init failed, will fall back to API:', e);
            _engine = null;
            return null;
        }
    })();
    return _initPromise;
}

window.fluctaraWasm = {
    async ready() {
        await _loadEngine();
        return _engine !== null;
    },

    async generateBinaural(carrierHz, beatHz, amplitude, numSamples) {
        const engine = await _loadEngine();
        if (!engine) return null;
        return engine.generate_binaural(carrierHz, beatHz, amplitude, numSamples);
    },

    async generateIsochronic(carrierHz, pulseHz, amplitude, dutyCycle, numSamples) {
        const engine = await _loadEngine();
        if (!engine) return null;
        return engine.generate_isochronic(carrierHz, pulseHz, amplitude, dutyCycle, numSamples);
    },

    sampleRate() {
        return _engine ? _engine.sample_rate() : 44100;
    },
};
