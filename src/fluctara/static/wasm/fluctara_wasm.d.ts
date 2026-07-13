/* tslint:disable */
/* eslint-disable */

export class WasmAudioSynthesizer {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Generate a block of binaural audio. Returns interleaved stereo Float32Array.
     */
    generate_binaural(carrier_hz: number, beat_hz: number, amplitude: number, num_samples: number): Float32Array;
    /**
     * Generate a block of isochronic audio. Returns mono Float32Array.
     */
    generate_isochronic(carrier_hz: number, pulse_hz: number, amplitude: number, duty_cycle: number, num_samples: number): Float32Array;
    constructor(sample_rate: number);
    sample_rate(): number;
}

export type InitInput = RequestInfo | URL | Response | BufferSource | WebAssembly.Module;

export interface InitOutput {
    readonly memory: WebAssembly.Memory;
    readonly __wbg_wasmaudiosynthesizer_free: (a: number, b: number) => void;
    readonly wasmaudiosynthesizer_generate_binaural: (a: number, b: number, c: number, d: number, e: number) => number;
    readonly wasmaudiosynthesizer_generate_isochronic: (a: number, b: number, c: number, d: number, e: number, f: number) => number;
    readonly wasmaudiosynthesizer_new: (a: number) => number;
    readonly wasmaudiosynthesizer_sample_rate: (a: number) => number;
    readonly __wbindgen_export: (a: number, b: number, c: number) => void;
    readonly __wbindgen_export2: (a: number, b: number) => number;
    readonly __wbindgen_export3: (a: number, b: number, c: number, d: number) => number;
}

export type SyncInitInput = BufferSource | WebAssembly.Module;

/**
 * Instantiates the given `module`, which can either be bytes or
 * a precompiled `WebAssembly.Module`.
 *
 * @param {{ module: SyncInitInput }} module - Passing `SyncInitInput` directly is deprecated.
 *
 * @returns {InitOutput}
 */
export function initSync(module: { module: SyncInitInput } | SyncInitInput): InitOutput;

/**
 * If `module_or_path` is {RequestInfo} or {URL}, makes a request and
 * for everything else, calls `WebAssembly.instantiate` directly.
 *
 * @param {{ module_or_path: InitInput | Promise<InitInput> }} module_or_path - Passing `InitInput` directly is deprecated.
 *
 * @returns {Promise<InitOutput>}
 */
export default function __wbg_init (module_or_path?: { module_or_path: InitInput | Promise<InitInput> } | InitInput | Promise<InitInput>): Promise<InitOutput>;
