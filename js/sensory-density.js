// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Procedural reference anatomy for the sensory atlas

// The model spans 128 × 256 × 48 units at 1.5 samples per unit. Y runs from crown to soles, positive Z is anterior.
// Channels store the surface, airways, circulation and neural field independently.
/** Width, height and depth of the shared RGBA density field in voxels. */
export const dimensions = [192, 384, 72];

const landmarks = {
	'scalp-eeg': [0, 5, 5],
	'forehead-fnirs': [-6, 12, 12],
	'forehead-ppg': [6, 12, 12],
	'head-imu': [10, 12, -6],
	'eyes-gaze': [-5, 18, 13],
	'eyes-visual': [5, 18, 13],
	'ears-audio': [-12, 20, 0],
	'mouth-breath': [0, 26, 13],
	'face-expression': [8, 24, 9],
	'chest-motion': [0, 54, 15],
	'chest-ecg': [8, 72, 15],
	'chest-hr': [-9, 72, 15],
	'chest-breath': [0, 88, 13],
	'body-tactile': [0, 106, 14],
	'surface-emg': [-37, 76, 3],
	'arm-glucose': [37, 76, 3],
	'wrist-emotibit': [-46, 122, 4],
	'wrist-wearables': [46, 122, 4],
	'wrist-apollo': [47, 130, 0],
	'hands-haptics': [-50, 138, 5],
};

const aliases = {
	'head-motion': 'head-imu',
	'mouth-nose-breath': 'mouth-breath',
	'face-body-expression': 'face-expression',
	'thorax-breath': 'chest-breath',
	'torso-tactile': 'body-tactile',
	'wrist-autonomic': 'wrist-emotibit',
};

/** Return an anchor in the same anatomical space as the four density channels. */
export function landmark(id) {
	return landmarks[aliases[id] || id];
}

/** Interpolate elliptical cross sections of each anatomical structure into a local volume. */
export function anatomy() {
	const [width, height, depth] = dimensions;
	const field = new Uint8Array(width * height * depth * 4);
	const skin = skinBands(width, height, depth);
	// Keep double precision when reusing the X term across depth samples.
	const dx = new Float64Array(width);
	function section(channel, y, cx, cz, rx, rz, strength = 1) {
		const x0 = Math.max(0, Math.floor(width / 2 + cx - rx));
		const x1 = Math.min(width, Math.ceil(width / 2 + cx + rx));
		const z0 = Math.max(0, Math.floor(depth / 2 + cz - rz));
		const z1 = Math.min(depth, Math.ceil(depth / 2 + cz + rz));
		if (channel === 0) skin.include(y, x0, x1, z0, z1);
		for (let x = x0; x < x1; x++) dx[x] = ((x + 0.5 - width / 2 - cx) / rx) ** 2;
		const radius = Math.min(rx, rz);
		// Interior voxels saturate at the same value throughout this section.
		const peak = Math.round(strength * 255);
		for (let z = z0; z < z1; z++) {
			const dz = ((z + 0.5 - depth / 2 - cz) / rz) ** 2;
			if (dz >= 1) continue;
			let index = 4 * ((z * height + y) * width + x0) + channel;
			for (let x = x0; x < x1; x++, index += 4) {
				const d = dx[x] + dz;
				if (d < 1) {
					const density = (1 - d) * radius * 0.62;
					const sample = density >= 1 ? peak : Math.round(density * strength * 255);
					field[index] = Math.max(field[index], sample);
				}
			}
		}
	}

	// Each row gives height, lateral centre, depth, half-width and half-depth.
	function loft(channel, side, profile, strength = 1) {
		const rows = profile.map((row) => row.map((value) => value * 1.5));
		for (let i = 1; i < rows.length; i++) {
			const a = rows[i - 1],
				b = rows[i];
			for (let y = Math.floor(a[0]); y < Math.floor(b[0]); y++) {
				const t = (y + 0.5 - a[0]) / (b[0] - a[0]);
				const value = (k) => a[k] + t * (b[k] - a[k]);
				section(channel, y, side * value(1), value(2), value(3), value(4), strength);
			}
		}
	}

	// Spheres along a polyline allow branching vessels and bronchi to turn in depth.
	function tube(channel, side, points) {
		for (let i = 1; i < points.length; i++) {
			const a = points[i - 1],
				b = points[i];
			const steps = Math.ceil(2.5 * Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]));
			const value = (k, j) => 1.5 * (a[k] + ((b[k] - a[k]) * j) / steps);
			for (let j = 0; j <= steps; j++) {
				const x = value(0, j),
					y = value(1, j),
					z = value(2, j),
					r = value(3, j);
				for (let row = Math.floor(y - r); row < y + r; row++) {
					const radius = Math.sqrt(Math.max(0, r * r - (row + 0.5 - y) ** 2));
					if (radius > 0) section(channel, row, side * x, z, radius, radius);
				}
			}
		}
	}

	// Skull, jaw, neck, shoulder girdle, thorax, waist and pelvis.
	loft(0, 1, [
		[3, 0, -1, 2, 3],
		[5, 0, -1, 7, 9],
		[9, 0, -1, 10, 12],
		[15, 0, 0, 11, 13],
		[21, 0, 1, 10, 12],
		[26, 0, 3, 8, 10],
		[30, 0, 6, 6, 7],
		[32, 0, 7, 3, 4],
	]);
	loft(0, 1, [
		[19, 0, -3, 6, 7],
		[32, 0, -2, 7, 8],
		[37, 0, -2, 8, 8],
		[41, 0, -2, 16, 10],
		[44, 0, -1, 26, 12],
		[51, 0, 0, 28, 14],
		[61, 0, 0, 25, 16],
		[72, 0, 0, 22, 15],
		[84, 0, 0, 19, 13],
		[93, 0, 0, 18, 13],
		[105, 0, -1, 22, 15],
		[116, 0, -2, 23, 16],
		[123, 0, -2, 19, 13],
		[129, 0, -1, 5, 6],
		[131, 0, 0, 1, 2],
	]);
	loft(0, 1, [
		[16, 0, 12, 1, 1],
		[22, 0, 13, 2, 3],
		[24, 0, 12, 2, 1],
	]);
	for (const side of [-1, 1]) {
		loft(0, side, [
			[15, 10, 0, 1, 2],
			[19, 11, 0, 2, 3],
			[24, 10, 0, 1, 1],
		]);
		// Deltoid, elbow, forearm, palm and fingers.
		loft(0, side, [
			[43, 25, -1, 3, 5],
			[47, 27, -1, 8, 10],
			[54, 29, -1, 9, 10],
			[62, 31, 0, 7, 9],
			[72, 34, 0, 7, 8],
			[86, 38, -2, 5, 6],
			[93, 39, -2, 6, 7],
			[99, 41, 0, 6, 7],
			[112, 44, 1, 4, 5],
			[122, 46, 2, 3, 4],
			[127, 47, 2, 5, 4],
			[134, 49, 2, 5, 3],
			[136, 49, 2, 4.6, 2],
		]);
		for (const [offset, length] of [
			[-3.6, 9],
			[-1.2, 11],
			[1.2, 10],
			[3.6, 7],
		]) {
			tube(0, side, [
				[49 + offset, 134, 2, 1.4],
				[50 + offset * 1.1, 139, 2, 1.05],
				[51 + offset * 1.22, 135 + length, 1, 0.9],
			]);
		}
		// Brow, cheek, ear rim and collarbone.
		tube(0, side, [
			[1, 15, 12, 1.4],
			[5, 14.5, 11.6, 1.55],
			[8, 16, 8.6, 1.2],
		]);
		tube(0, side, [
			[4, 22, 11, 2],
			[7, 21, 9.2, 2.1],
		]);
		tube(0, side, [
			[10, 17, 1, 1],
			[12, 17, 0, 1],
			[12, 21, 0, 1],
			[11, 23, 1, 0.85],
		]);
		tube(0, side, [
			[1, 46, 11, 1.5],
			[9, 45, 10.9, 1.45],
			[20, 46, 7, 1.3],
		]);
		tube(3, side, [
			[4, 17, 1, 1.1],
			[4, 18, 8, 1],
			[4.6, 18, 10.5, 1.65],
		]);
		// Cerebellum and branches from the spinal column.
		loft(3, side, [
			[16, 4, -7, 2, 2],
			[19, 4, -7, 4, 4],
			[22, 3, -6, 2, 3],
		]);
		for (let level = 46; level < 98; level += 6) {
			const span = level < 78 ? 18 : 13;
			tube(3, side, [
				[0, level, -8, 0.9],
				[6, level - 1, -9, 0.75],
				[span, level + 4, -6, 0.65],
			]);
		}
		tube(2, side, [
			[3, 57, 0, 1.3],
			[10, 61, -2, 1.1],
			[16, 70, -3, 0.8],
		]);
		tube(2, side, [
			[10, 61, -2, 1],
			[11, 53, -4, 0.75],
		]);
		tube(2, side, [
			[11, 61, -2, 1],
			[16, 59, 2, 0.7],
		]);
		tube(2, side, [
			[1, 91, 1, 1.2],
			[9, 94, -2, 1],
			[12, 99, -3, 0.8],
		]);
		tube(2, side, [
			[37, 86, 1, 1],
			[39, 103, 2, 0.95],
			[45, 122, 2, 0.8],
		]);
		tube(2, side, [
			[15, 180, 0, 1],
			[19, 199, -2, 1],
			[16, 231, 0, 0.7],
		]);
		tube(1, side, [
			[0, 50, 3, 1.8],
			[7, 56, 2, 1.65],
			[11, 62, 0, 1.3],
			[13, 72, -2, 1],
		]);
		for (const [x, y, z, dx, dy] of [
			[7, 56, 2, 3, -6],
			[10, 60, 1, 6, -3],
			[11, 62, 0, -4, 5],
			[12, 65, -1, 5, 3],
			[13, 71, -2, 1, 5],
		]) {
			for (const dz of [-1, 1]) {
				tube(1, side, [
					[x, y, z, 1.05],
					[x + dx * 0.7, y + dy * 0.7, z + dz, 1],
					[x + dx + dz * dy * 0.36, y + dy - dz * dx * 0.36, z + dz * 4, 0.76],
				]);
			}
		}
		loft(0, side, [
			[25, 0, 12.5, 3.5, 1.2],
			[26, 0, 12.7, 4, 1.4],
			[27, 0, 12.6, 3, 1],
		]);
		loft(0, side, [
			[125, 45, 3, 2, 2],
			[131, 42, 5, 2, 2],
			[136, 41, 5, 1, 1],
		]);
		loft(0, side, [
			[105, 12, -2, 8, 9],
			[116, 13, -2, 11, 16],
			[130, 13, -1, 12, 15],
			[143, 14, 0, 11, 14],
			[158, 15, 1, 9, 11],
			[174, 15, 2, 7, 8],
			[181, 15, 2, 7, 9],
			[187, 15, 0, 6, 8],
			[196, 16, -2, 8, 9],
			[204, 16, -3, 8, 9],
			[214, 16, -3, 6, 7],
			[229, 16, -2, 4, 5],
			[239, 16, -2, 4, 5],
			[244, 17, 0, 5, 7],
			[248, 18, 4, 6, 12],
			[252, 18, 4, 6, 13],
			[253, 18, 4, 5, 11],
		]);
		// Pulmonary fields and a fine bronchial tree.
		loft(
			1,
			side,
			[
				[46, 9, -1, 2, 3],
				[52, 10, 0, 6, 8],
				[64, 12, 0, 9, 12],
				[73, 12, -2, 9, 10],
				[78, 14, -4, 6, 7],
				[81, 16, -5, 2, 3],
			],
			0.23,
		);
		// Paired hemispheres and peripheral nerve trunks.
		loft(3, side, [
			[5, 4, -2, 1, 2],
			[9, 5, -2, 4, 8],
			[14, 5, -1, 5, 11],
			[18, 5, -2, 4, 10],
			[21, 4, -6, 3, 5],
		]);
		loft(3, side, [
			[21, 2, -7, 2, 1],
			[39, 4, -1, 1, 1],
			[54, 5, 5, 1, 1],
			[68, 7, 5, 1, 1],
			[89, 6, 3, 1, 1],
		]);
		for (const channel of [2, 3]) {
			const z = channel === 2 ? 2 : -4;
			tube(channel, side, [
				[1, 43, z, 1.65],
				[11, 44, z, 1.4],
				[22, 46, z, 1.35],
				[28, 50, z, 1.45],
				[37, 85, z, 1.4],
				[46, 122, 1, 1],
				[50, 139, 2, 1],
			]);
			loft(channel, side, [
				[103, 1, z, 2, 2],
				[124, 12, z, 1.6, 1.6],
				[180, 15, 0, 1.4, 1.4],
				[204, 16, z, 1.2, 1.2],
				[246, 17, 1, 1, 1],
			]);
		}
		loft(2, side, [
			[17, 5, 1, 1, 1],
			[43, 4, 2, 1.6, 1.6],
			[58, 2, 3, 2, 2],
		]);
	}
	loft(1, 1, [
		[27, 0, 4, 2, 2],
		[53, 0, 3, 2, 2],
	]);
	loft(3, 1, [
		[13, 0, -6, 3, 3],
		[40, 0, -7, 2, 2],
		[84, 0, -9, 2, 2],
		[120, 0, -10, 1, 2],
	]);
	loft(2, 1, [
		[61, 4, -1, 1.8, 2],
		[72, 0, 1, 2, 2],
		[106, 0, 2, 2, 2],
	]);
	// Offset atria, ventricles and aortic arch.
	loft(
		2,
		1,
		[
			[55, -1, 5, 1, 2],
			[59, -1, 6, 3.8, 4],
			[63, 0, 6, 3, 3],
			[65, 1, 5, 1, 1],
		],
		0.72,
	);
	loft(
		2,
		1,
		[
			[54, 5, 3, 1, 2],
			[58, 5, 4, 3.6, 4],
			[62, 5, 4, 2, 3],
		],
		0.8,
	);
	loft(
		2,
		1,
		[
			[60, 1, 8, 2, 2],
			[64, 2, 9, 4, 4],
			[69, 4, 9, 3, 3],
			[72, 7, 8, 1, 1],
		],
		0.68,
	);
	loft(
		2,
		1,
		[
			[60, 7, 6, 2, 2],
			[65, 8, 6, 4, 5],
			[70, 9, 6, 3, 4],
			[74, 10, 7, 1, 2],
		],
		0.94,
	);
	tube(2, 1, [
		[7, 63, 5, 1.8],
		[2, 55, 6, 2],
		[2, 50, 4, 1.8],
		[5, 49, 0, 1.75],
		[6, 54, -3, 1.7],
		[1, 75, 0, 1.6],
	]);
	softenSkin(field, skin);
	return field;
}

// The exclusive upper bound of 192 fits in a byte. Share both bounds
// between eight adjacent rows to keep the two tables together at 6.75 KiB.
const rowsPerBand = 8;
const bandOf = (row) => Math.floor(row / rowsPerBand);

// Include the one-voxel reach of the rounded tent filter on each axis.
function skinBands(width, height, depth) {
	const count = Math.ceil((height * depth) / rowsPerBand);
	const start = new Uint8Array(count).fill(width);
	const end = new Uint8Array(count);
	function include(y, x0, x1, z0, z1) {
		const left = Math.max(0, x0 - 1);
		const right = Math.min(width, x1 + 1);
		for (let z = Math.max(0, z0 - 1); z < Math.min(depth, z1 + 1); z++) {
			const first = bandOf(z * height + Math.max(0, y - 1));
			const last = bandOf(z * height + Math.min(height - 1, y + 1));
			for (let b = first; b <= last; b++) {
				start[b] = Math.min(start[b], left);
				end[b] = Math.max(end[b], right);
			}
		}
	}
	return { start, end, include };
}

// The reference has empty borders. Read the original sample before updating
// each voxel so the three passes round exactly once per axis, in X, Y, Z order.
function softenSkin(field, { start, end }) {
	const [width, height, depth] = dimensions;
	for (let row = 0; row < height * depth; row++) {
		const band = bandOf(row);
		const stop = 4 * (row * width + end[band]);
		let left = 0;
		for (let i = 4 * (row * width + start[band]); i < stop; i += 4) {
			const value = field[i];
			field[i] = (left + 2 * value + field[i + 4] + 2) >> 2;
			left = value;
		}
	}

	// Carry just the preceding row down each slice, then back to front at
	// each height. The extra row after every nonzero sample clears its slot
	// before a gap, so later bands never inherit a stale value.
	const previous = new Uint8Array(width);
	function smoothRows(first, step, count) {
		previous.fill(0);
		const stride = 4 * width * step;
		for (let row = first; row < first + step * count; row += step) {
			const base = row * width * 4;
			const band = bandOf(row);
			const stop = end[band];
			for (let x = start[band]; x < stop; x++) {
				const i = base + 4 * x;
				const value = field[i];
				field[i] = (previous[x] + 2 * value + field[i + stride] + 2) >> 2;
				previous[x] = value;
			}
		}
	}
	for (let z = 0; z < depth; z++) smoothRows(z * height, 1, height);
	for (let y = 0; y < height; y++) smoothRows(y, height, depth);
}
