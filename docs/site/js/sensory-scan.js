// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Local surface scans and portable calibration profiles.

/** Read only vertices and triangle indices. Never resolve material or texture paths. */
export async function readScan(file, anchors, normals) {
	if (file.size > 24 * 1024 * 1024) throw Error();
	const data = await file.arrayBuffer();
	const vertices = [],
		indices = [],
		lo = [Infinity, Infinity, Infinity],
		hi = [-Infinity, -Infinity, -Infinity];
	for (const row of new TextDecoder().decode(data).split('\n')) {
		if (row.length > 2048) throw Error();
		const [tag, ...args] = row.split('#', 1)[0].trim().split(/\s+/);
		if (tag === 'v') {
			if (args.length < 3 || vertices.length >= 3 * 250000) throw Error();
			for (let i = 0; i < 3; i++) {
				const n = Number(args[i]);
				if (!Number.isFinite(n) || Math.abs(n) > 1e6) throw Error();
				lo[i] = Math.min(n, lo[i]);
				hi[i] = Math.max(n, hi[i]);
				vertices.push(n);
			}
		} else if (tag === 'f') {
			if (args.length !== 3 || indices.length >= 3 * 500000) throw Error();
			for (const token of args) {
				const id = Number(token.split('/', 1)[0]);
				if (!Number.isInteger(id) || id < 1 || id > 250000) throw Error();
				indices.push(id - 1);
			}
		}
	}
	const [w, h, d] = hi.map((v, i) => (v - lo[i]) / 10);
	if (
		!indices.length ||
		indices.some((i) => i >= vertices.length / 3) ||
		h < 90 ||
		h > 250 ||
		w < 20 ||
		w > h ||
		d < 10 ||
		d > 65
	)
		throw Error();
	const positions = new Float32Array(vertices.length);
	const scale = h / 172;
	const center = [(hi[0] + lo[0]) / 2, hi[1] - 415 * scale, (hi[2] + lo[2]) / 2];
	for (let i = 0; i < vertices.length; i++)
		positions[i] = (vertices[i] - center[i % 3]) / (i % 3 === 1 ? -10 : 10);
	const faces = new Uint32Array(indices);
	const normal = normals(positions, faces);
	if (!normal.some(Boolean)) throw Error();
	const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data))).join('.');
	const seeds = Object.fromEntries(
		Object.entries(anchors).map(([id, a]) => [
			id,
			[(a[0] * w) / 67, a[1] * scale, (a[2] * d) / 29],
		]),
	);
	return {
		layer: { key: 'skin', source: 'Local OBJ', title: 'Scanned skin', colour: '#69c8dd' },
		positions,
		faces,
		normal,
		seeds,
		hash,
		w,
		h,
		d,
	};
}

/** Export only adjusted markers. Import is atomic and tied to the exact surface. */
export function profileControls(panel, identity, seeds, placements, snap, changed) {
	const save = document.createElement('button'),
		load = document.createElement('button'),
		input = document.createElement('input'),
		status = document.createElement('span');
	save.type = load.type = 'button';
	save.textContent = 'Save calibration';
	load.textContent = 'Load calibration';
	status.setAttribute('role', 'status');
	input.type = 'file';
	input.accept = '.json';
	input.hidden = true;
	input.setAttribute('aria-label', 'Calibration file');
	panel.append(save, load, input, status);
	save.onclick = () => {
		const sites = Object.fromEntries(
			Object.entries(seeds)
				.filter(([, seed]) => placements.has(seed))
				.map(([id, seed]) => [id, placements.get(seed)]),
		);
		if (!Object.keys(sites).length) {
			status.textContent = 'Place a sensor first';
			return;
		}
		const a = document.createElement('a');
		a.href = URL.createObjectURL(
			new Blob([JSON.stringify({ version: 1, identity, sites })], { type: 'application/json' }),
		);
		a.download = 'fluctara-calibration.json';
		a.click();
		setTimeout(() => URL.revokeObjectURL(a.href), 10000);
		status.textContent = 'Private file · keep it safe';
	};
	load.onclick = () => input.click();
	input.onchange = async () => {
		const file = input.files[0];
		input.value = '';
		if (!file) return;
		try {
			if (file.size > 16384) throw Error();
			const data = JSON.parse(await file.text());
			if (
				data.version !== 1 ||
				data.identity !== identity ||
				!data.sites ||
				Array.isArray(data.sites)
			)
				throw Error();
			const entries = Object.entries(data.sites);
			if (!entries.length || entries.length > Object.keys(seeds).length) throw Error();
			const next = new Map();
			for (const [id, p] of entries) {
				if (
					!Object.hasOwn(seeds, id) ||
					!Array.isArray(p) ||
					p.length !== 3 ||
					!p.every(Number.isFinite)
				)
					throw Error();
				const seed = seeds[id],
					base = snap(seed);
				const distance = (q) => Math.hypot(...p.map((x, i) => x - q[i]));
				if (distance(base) > 5.00001 || distance(snap(p)) > 0.001) throw Error();
				next.set(seed, p);
			}
			if (!panel.isConnected) return;
			for (const seed of Object.values(seeds)) placements.delete(seed);
			for (const [seed, p] of next) placements.set(seed, p);
			changed();
			status.textContent = 'Restored sites · ' + next.size;
		} catch {
			status.textContent = 'Invalid calibration or different reference. No changes.';
		}
	};
}
