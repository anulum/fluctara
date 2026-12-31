// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Local surface scans and portable calibration profiles.

// Shared local JSON reader
async function localText(file) {
	return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
}

function localJSON(text) {
	// Native parsing verifies syntax but silently overwrites duplicate keys.
	// Walk the original tokens too, skipping large encoded surfaces as strings.
	const result = JSON.parse(text);
	const tokens = /["{}[\]]/g;
	const stack = [];
	let token;
	while ((token = tokens.exec(text)) !== null) {
		const ch = token[0];
		if (ch === '{' || ch === '[') {
			if (stack.length >= 32) throw Error();
			stack.push(ch === '{' ? new Set() : null);
		} else if (ch === '}' || ch === ']') {
			stack.pop();
		} else {
			let end = tokens.lastIndex;
			for (;;) {
				end = text.indexOf('"', end);
				let before = end;
				while (text[before - 1] === '\\') before--;
				if ((end - before) % 2 === 0) break;
				end++;
			}
			tokens.lastIndex = end + 1;
			let next = end + 1;
			while (next < text.length && text.charCodeAt(next) <= 32) next++;
			if (text[next] !== ':') continue;
			const keys = stack[stack.length - 1];
			const key = JSON.parse(text.slice(token.index, end + 1));
			if (keys.has(key)) throw Error();
			keys.add(key);
		}
	}
	return result;
}
// End local JSON reader

/** Read only vertices and triangle indices. Never resolve material or texture paths. */
export async function readScan(file, anchors, normals, pose) {
	if (file.size > 24 * 1024 * 1024) throw Error();
	const data = await file.arrayBuffer();
	const vertices = [],
		indices = [];
	const groups = [];
	let motionPhase;
	const palette = {
		Heart: '#f5695c',
		Liver: '#cc9365',
		LeftKidney: '#bf667d',
		RightKidney: '#bf667d',
		LeftLung: '#79cacc',
		RightLung: '#79cacc',
		Spleen: '#c181fe',
		Brain: '#fca1ad',
		Spine: '#eee4c4',
		Bladder: '#fedb8f',
	};
	const text = new TextDecoder().decode(data);
	// Walk lines without allocating a second array of potentially millions of strings.
	for (let start = 0; start < text.length;) {
		let end = text.indexOf('\n', start);
		if (end < 0) end = text.length;
		if (end - start > 2048) throw Error();
		const row = text.slice(start, end).trimStart();
		start = end + 1;
		if (row.startsWith('o FLUCTARA-')) {
			let name = row.trim().slice(11);
			if (!groups.length && /^Motion[0-9]{2}$/.test(name)) {
				motionPhase = name.slice(6);
				name = 'Region';
			}
			if (
				!groups.length
					? vertices.length || indices.length || !['Region', 'Skin'].includes(name)
					: !Object.hasOwn(palette, name) || groups.some((g) => g.name === name)
			)
				throw Error();
			groups.push({ name, start: indices.length, vertex: vertices.length / 3, area: 0, moment: 0 });
			continue;
		}
		if (!/^[vf]\s/.test(row)) continue;
		const [tag, ...args] = row.split('#', 1)[0].trim().split(/\s+/);
		if (tag === 'v') {
			if (args.length < 3 || vertices.length >= 750000) throw Error();
			const [x, y, z] = args.slice(0, 3).map(Number);
			if (![x, y, z].every((v) => Number.isFinite(v) && Math.abs(v) <= 1e6)) throw Error();
			// Rotate into anatomical left, up, anterior. Preserve handedness.
			if (pose === 'z') vertices.push(x, z, -y);
			else if (pose === 'zy') vertices.push(-x, z, y);
			else if (pose === 'back') vertices.push(-x, y, -z);
			else if (pose === 'down') vertices.push(-x, -y, z);
			else vertices.push(x, y, z);
		} else {
			if (args.length !== 3 || indices.length >= 1500000) throw Error();
			for (const token of args) {
				const raw = token.split('/', 1)[0];
				if (!/^[+-]?\d+$/.test(raw)) throw Error();
				const n = Number(raw),
					id = n < 0 ? vertices.length / 3 + n : n - 1;
				if (!Number.isInteger(id) || id < 0 || id >= 250000) throw Error();
				indices.push(id);
			}
		}
	}
	// Only non-degenerate triangle vertices can define the scan frame.
	const lo = [Infinity, Infinity, Infinity],
		hi = [-Infinity, -Infinity, -Infinity];
	const regional = groups[0]?.name === 'Region';
	let count = 0,
		group = 0;
	if (groups.length && (groups.length < 2 || pose !== 'y')) throw Error('axes');

	for (let i = 0; i < indices.length; i += 3) {
		if (groups[group + 1]?.start === i) groups[++group].start = count;
		const a = indices[i] * 3,
			b = indices[i + 1] * 3,
			c = indices[i + 2] * 3;
		if (
			Math.max(a, b, c) >= (groups[group + 1]?.vertex * 3 || vertices.length) ||
			Math.min(a, b, c) < (groups[group]?.vertex || 0) * 3
		)
			throw Error();
		const x = vertices[b] - vertices[a],
			y = vertices[b + 1] - vertices[a + 1],
			z = vertices[b + 2] - vertices[a + 2];
		const u = vertices[c] - vertices[a],
			v = vertices[c + 1] - vertices[a + 1],
			w = vertices[c + 2] - vertices[a + 2];
		if (x * v === y * u && y * w === z * v && z * u === x * w) continue;
		// Surface centroids ignore unused vertices and uneven triangle density.
		if (group) {
			const surface = groups[group];
			const twiceArea = Math.hypot(y * w - z * v, z * u - x * w, x * v - y * u);
			surface.area += twiceArea;
			surface.moment += twiceArea * ((vertices[a] + vertices[b] + vertices[c]) / 3);
		}
		for (const j of [a, b, c]) {
			indices[count++] = j / 3;
			for (let k = 0; k < 3; k++) {
				if (group) {
					if (vertices[j + k] < lo[k] || vertices[j + k] > hi[k]) throw Error('bounds');
					continue;
				}
				lo[k] = Math.min(lo[k], vertices[j + k]);
				hi[k] = Math.max(hi[k], vertices[j + k]);
			}
		}
	}
	// The registered frame uses +X for anatomical left. Require over one OBJ step
	// plus a 1e-9 mm floating-point margin when comparing translated coordinates.
	for (const organ of ['Kidney', 'Lung']) {
		const left = groups.find((g) => g.name === 'Left' + organ);
		const right = groups.find((g) => g.name === 'Right' + organ);
		if (left && right && !(left.moment / left.area - right.moment / right.area > 1e-5 + 1e-9))
			throw Error('laterality');
	}
	indices.length = count;
	const height = hi[1] - lo[1];
	const unit = groups.length ? 1 : height < 10 ? 1000 : height < 500 ? 10 : 1;
	const [w, h, d] = hi.map((value, i) => ((value - lo[i]) * unit) / 10);
	if (
		!count ||
		h < (regional ? 10 : 90) ||
		h > 250 ||
		w < (regional ? 10 : 20) ||
		w > (regional ? 100 : h) ||
		d < 10 ||
		d > 65
	)
		throw Error('size');
	// Missing vertical bands point to a partial mesh. This is a coarse
	// coverage check, not a classifier for bodies or scan accuracy.
	let bands = 0;
	for (const id of indices.slice(0, groups[1]?.start))
		bands |= 1 << Math.min(11, Math.floor(((vertices[id * 3 + 1] - lo[1]) * 12) / height));
	if (bands !== 4095) throw Error('gaps');
	const positions = new Float32Array(vertices.length);
	const scale = h / 172;
	const center = [(hi[0] + lo[0]) / 2, hi[1] - (415 * scale) / unit, (hi[2] + lo[2]) / 2];
	for (let i = 0; i < vertices.length; i++)
		positions[i] = ((vertices[i] - center[i % 3]) * unit) / (i % 3 === 1 ? -10 : 10);
	if (!groups.length) groups.push({ start: 0, vertex: 0 });
	const meshes = groups.map(({ name, start, vertex }, i) => {
		const next = groups[i + 1];
		const points = positions.subarray(vertex * 3, next ? next.vertex * 3 : undefined);
		const faces = Uint32Array.from(indices.slice(start, next?.start), (id) => id - vertex);
		const normal = normals(points, faces);
		if (!normal.some(Boolean)) throw Error();
		return {
			/** Display metadata for the skin or one segmented structure. */
			layer: {
				/** Layer identifier for visibility and selection. */
				key: i ? 'local-' + name : 'skin',
				/** Origin of the locally loaded geometry. */
				source: "Lokalny plik OBJ",
				/** Structure name or scan label distinguishing predicted skin. */
				title: i ? name : motionPhase ? "Przewidywana powierzchnia skóry" : "Zeskanowana powierzchnia skóry",
				/** Default display colour for this surface. */
				colour: i ? palette[name] : '#69c8dd',
			},
			/** Centred XYZ triples in centimetres, with Y increasing downwards. */
			positions: points,
			/** Triangle indices relative to this layer’s first vertex. */
			faces,
			/** Vertex normals computed from this layer’s triangles. */
			normal,
		};
	});
	const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data))).join('.');
	const seeds = Object.fromEntries(
		Object.entries(anchors).map(([id, a]) => [
			id,
			[(a[0] * w) / 67, a[1] * scale, (a[2] * d) / 29],
		]),
	);
	Object.assign(meshes[0], {
		regional,
		motionPhase,
		seeds: regional ? {} : seeds,
		unit: unit === 1 ? 'mm' : unit === 10 ? 'cm' : 'm',
		hash: pose === 'y' ? hash : pose + '-' + hash,
		w,
		h,
		d,
	});
	return meshes;
}

/** Export only adjusted markers. Import is atomic and tied to the exact surface. */
export function profileControls(panel, identity, seeds, placements, snap, changed) {
	const save = document.createElement('button'),
		load = document.createElement('button'),
		input = document.createElement('input'),
		status = document.createElement('span');
	save.type = load.type = 'button';
	save.textContent = "Zapisz kalibrację";
	load.textContent = "Wczytaj kalibrację";
	status.setAttribute('role', 'status');
	input.type = 'file';
	input.accept = '.json';
	input.hidden = true;
	input.setAttribute('aria-label', "Plik kalibracji");
	panel.append(save, load, input, status);
	save.onclick = () => {
		const sites = Object.fromEntries(
			Object.entries(seeds)
				.filter(([, seed]) => placements.has(seed))
				.map(([id, seed]) => [id, placements.get(seed)]),
		);
		if (!Object.keys(sites).length) {
			status.textContent = "Najpierw umieść czujnik";
			return;
		}
		const a = document.createElement('a');
		a.href = URL.createObjectURL(
			new Blob([JSON.stringify({ version: 1, identity, sites })], { type: 'application/json' }),
		);
		a.download = 'fluctara-calibration.json';
		a.click();
		setTimeout(() => URL.revokeObjectURL(a.href), 10000);
		status.textContent = "Plik prywatny · przechowuj go w bezpiecznym miejscu";
	};
	// Imports compete with manual placement and reset. Only the latest intent
	// may replace this surface's markers or announce an import result.
	let revision = 0;
	load.onclick = () => input.click();
	input.onchange = async () => {
		const file = input.files[0];
		input.value = '';
		if (!file) return;
		const request = ++revision;
		status.textContent = "Wczytywanie kalibracji…";
		try {
			if (file.size > 16384) throw Error();
			const text = await localText(file);
			if (!panel.isConnected || request !== revision) return;
			const data = localJSON(text);
			if (
				data.version !== 1 ||
				Object.keys(data).length !== 3 ||
				data.identity !== identity ||
				!data.sites ||
				typeof data.sites !== 'object' ||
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
			for (const seed of Object.values(seeds)) placements.delete(seed);
			for (const [seed, p] of next) placements.set(seed, p);
			changed();
			status.textContent = "Przywrócone położenia · " + next.size;
		} catch {
			if (panel.isConnected && request === revision)
				status.textContent = "Nieprawidłowa kalibracja lub inny model referencyjny. Niczego nie zmieniono.";
		}
	};
	return () => {
		revision++;
		status.textContent = '';
	};
}
