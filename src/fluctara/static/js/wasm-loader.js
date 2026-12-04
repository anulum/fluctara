// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Browser WASM Loader

export const DEFAULT_SAMPLE_RATE = 48000;
export const MIN_SAMPLE_RATE = 8000;
export const MAX_SAMPLE_RATE = 192000;

function _normaliseSampleRate(rate) {
    if (typeof rate !== 'number' || !Number.isFinite(rate)) {
        return null;
    }
    const rounded = Math.round(rate);
    if (rounded < MIN_SAMPLE_RATE || rounded > MAX_SAMPLE_RATE) {
        return null;
    }
    return rounded;
}

export function detectAudioContextSampleRate(host = globalThis) {
    const activeRate = _normaliseSampleRate(host?.audioPanel?._audioCtx?.sampleRate);
    if (activeRate !== null) {
        return activeRate;
    }
    const Ctor = host?.AudioContext || host?.webkitAudioContext;
    if (typeof Ctor === 'function') {
        let ctx = null;
        try {
            ctx = new Ctor();
            const probed = _normaliseSampleRate(ctx?.sampleRate);
            if (probed !== null) {
                return probed;
            }
        } catch (_err) {
            // Headless or policy-restricted context construction falls back cleanly.
        } finally {
            if (ctx && typeof ctx.close === 'function') {
                Promise.resolve(ctx.close()).catch(() => {});
            }
        }
    }
    return DEFAULT_SAMPLE_RATE;
}

export function createWasmLoader(options = {}) {
    const importModule = options.importModule
        || (() => import('/static/wasm/fluctara_wasm.js'));
    const wasmUrl = options.wasmUrl || '/static/wasm/fluctara_wasm_bg.wasm';
    const host = options.host || globalThis;
    const warn = options.warn || ((...args) => console.warn(...args));

    let _wasmModule = null;
    let _engine = null;
    let _initPromise = null;
    let _configuredSampleRate = options.sampleRate !== undefined
        ? _normaliseSampleRate(options.sampleRate)
        : null;

    if (options.sampleRate !== undefined && _configuredSampleRate === null) {
        throw new RangeError(
            `sampleRate must be finite within [${MIN_SAMPLE_RATE}, ${MAX_SAMPLE_RATE}] Hz`,
        );
    }

    function _resolveSampleRate() {
        return _configuredSampleRate ?? detectAudioContextSampleRate(host);
    }

    async function _loadEngine() {
        const targetRate = _resolveSampleRate();
        if (_engine && _engine.sample_rate() === targetRate) {
            return _engine;
        }
        if (_wasmModule) {
            _engine = new _wasmModule.WasmAudioSynthesizer(targetRate);
            return _engine;
        }
        if (_initPromise) {
            return _initPromise;
        }
        const pending = (async () => {
            try {
                const mod = await importModule();
                await mod.default(wasmUrl);
                _wasmModule = mod;
                _engine = new mod.WasmAudioSynthesizer(_resolveSampleRate());
                return _engine;
            } catch (e) {
                warn('[fluctara-wasm] init failed, will fall back to API:', e);
                _wasmModule = null;
                _engine = null;
                return null;
            } finally {
                if (_initPromise === pending) {
                    _initPromise = null;
                }
            }
        })();
        _initPromise = pending;
        return pending;
    }

    return {
        async ready(sampleRate) {
            if (sampleRate !== undefined) {
                this.setSampleRate(sampleRate);
            }
            const engine = await _loadEngine();
            return engine !== null;
        },

        setSampleRate(rate) {
            const normalised = _normaliseSampleRate(rate);
            if (normalised === null) {
                throw new RangeError(
                    `sampleRate must be finite within [${MIN_SAMPLE_RATE}, ${MAX_SAMPLE_RATE}] Hz`,
                );
            }
            _configuredSampleRate = normalised;
            if (_engine && _engine.sample_rate() !== normalised) {
                _engine = _wasmModule
                    ? new _wasmModule.WasmAudioSynthesizer(normalised)
                    : null;
            }
            return normalised;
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
            return _engine ? _engine.sample_rate() : _resolveSampleRate();
        },

        reset() {
            _wasmModule = null;
            _engine = null;
            _initPromise = null;
        },
    };
}

if (typeof window !== 'undefined') {
    window.fluctaraWasm = createWasmLoader({ host: window });
}
