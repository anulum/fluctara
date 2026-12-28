// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Shared geometry for depth probes and sensor placement

// @ts-check

/**
 * @typedef {object} Mesh A triangle mesh in world coordinates.
 * @property {Float32Array} positions Vertex coordinates in centimetres, three for each vertex.
 * @property {Uint16Array | Uint32Array} faces Vertex numbers, three for each triangle.
 */
/**
 * @typedef {ReadonlyArray<number> | Float32Array} Vector A list of plain numbers, such as a
 * point or the four camera factors.
 */

/**
 * Share a stock pack within one viewer, even while its meshes are decoding.
 * Reserving the entry before the first await lets clear() retire pending reads.
 * A late failure may release only its own entry, never a later retry.
 * @template T
 * @param {Map<string, Promise<T>>} cache
 * @param {string} name
 * @param {() => Promise<T>} decode
 * @returns {Promise<T>}
 */
export function loadMeshPack(cache, name, decode) {
	const cached = cache.get(name);
	if (cached) return cached;
	/** @type {Promise<T>} */
	const pending = decode().catch((error) => {
		if (cache.get(name) === pending) cache.delete(name);
		throw error;
	});
	cache.set(name, pending);
	return pending;
}

// Keep source order. Each block encloses 24 consecutive triangles in object
// space, so rotation, cut depth and specimen comparison never rebuild the index.
const blockSize = 24 * 3;
/** @type {WeakMap<Mesh, Float64Array>} */
const probeIndexes = new WeakMap();

/**
 * Return the bounding box of each block of triangles, computed once per mesh.
 * @param {Mesh} mesh
 */
function probeIndex(mesh) {
	const cached = probeIndexes.get(mesh);
	if (cached) return cached;
	const { positions: v, faces } = mesh;
	const boxes = new Float64Array(Math.ceil(faces.length / blockSize) * 6);
	for (let start = 0, j = 0; start < faces.length; start += blockSize, j += 6) {
		let x0 = Infinity,
			y0 = Infinity,
			z0 = Infinity,
			x1 = -Infinity,
			y1 = -Infinity,
			z1 = -Infinity;
		const end = Math.min(start + blockSize, faces.length);
		for (let k = start; k < end; k++) {
			const i = faces[k] * 3;
			x0 = Math.min(x0, v[i]);
			x1 = Math.max(x1, v[i]);
			y0 = Math.min(y0, v[i + 1]);
			y1 = Math.max(y1, v[i + 1]);
			z0 = Math.min(z0, v[i + 2]);
			z1 = Math.max(z1, v[i + 2]);
		}
		boxes[j] = (x0 + x1) / 2;
		boxes[j + 1] = (y0 + y1) / 2;
		boxes[j + 2] = (z0 + z1) / 2;
		boxes[j + 3] = (x1 - x0) / 2;
		boxes[j + 4] = (y1 - y0) / 2;
		boxes[j + 5] = (z1 - z0) / 2;
	}
	probeIndexes.set(mesh, boxes);
	return boxes;
}

/**
 * Reject degenerate triangles and rays outside the projected face.
 * @param {number} sum
 * @param {number} wa
 * @param {number} wb
 * @param {number} wd
 */
function missesFace(sum, wa, wb, wd) {
	return !sum || wa * sum < 0 || wb * sum < 0 || wd * sum < 0;
}

/**
 * Return the frontmost depth for an orthographic ray, or -Infinity on a miss.
 * With a finite threshold, stop at the first obstruction above it. In that
 * mode only the comparison with the threshold is meaningful.
 * @param {Mesh} mesh
 * @param {Vector} camera Cosine and sine of yaw, then sine and cosine of pitch.
 * @param {Vector} origin World coordinates in centimetres.
 * @param {number} cut Maximum world Z in centimetres.
 * @param {number} x Horizontal offset from the projected origin.
 * @param {number} y Vertical offset from the projected origin.
 * @param {number} [threshold] Depth of the marker including its clearance.
 * @returns {number}
 */
export function rayDepth(mesh, camera, origin, cut, x, y, threshold = Infinity) {
	const [c, s, t, u] = camera;
	const [ox, oy, oz] = origin;
	const projected = new Float32Array(9);
	const absC = Math.abs(c),
		absS = Math.abs(s),
		absT = Math.abs(t),
		absU = Math.abs(u);
	const { positions: v, faces } = mesh;
	const boxes = probeIndex(mesh);

	// Keep the float32 projection and interpolate the section in world space.
	/** @param {number} start */
	function blockDepth(start) {
		let nearest = -Infinity;
		const end = Math.min(start + blockSize, faces.length);
		for (let k = start; k < end; k += 3) {
			for (let h = 0; h < 3; h++) {
				const i = 3 * faces[k + h];
				const vx = v[i] - ox,
					vy = v[i + 1] - oy,
					vz = v[i + 2] - oz;
				const depth = c * vz - s * vx;
				projected[h * 3] = c * vx + s * vz - x;
				projected[h * 3 + 1] = u * vy - t * depth - y;
				projected[h * 3 + 2] = t * vy + u * depth;
			}
			const a = 0,
				b = 3,
				d = 6;
			const ax = projected[a],
				bx = projected[b],
				dx = projected[d];
			if (Math.min(ax, bx, dx) > 0 || Math.max(ax, bx, dx) < 0) continue;
			const ay = projected[a + 1],
				by = projected[b + 1],
				dy = projected[d + 1];
			const wa = bx * dy - dx * by,
				wb = dx * ay - ax * dy,
				wd = ax * by - bx * ay;
			const sum = wa + wb + wd;
			if (missesFace(sum, wa, wb, wd)) continue;
			if (
				(wa * v[3 * faces[k] + 2] + wb * v[3 * faces[k + 1] + 2] + wd * v[3 * faces[k + 2] + 2]) /
					sum >
				cut
			)
				continue;
			nearest = Math.max(
				nearest,
				(wa * projected[a + 2] + wb * projected[b + 2] + wd * projected[d + 2]) / sum,
			);
			if (nearest > threshold) return nearest;
		}
		return nearest;
	}

	let nearest = -Infinity;
	for (let j = 0, start = 0; j < boxes.length; j += 6, start += blockSize) {
		const rx = boxes[j + 3],
			ry = boxes[j + 4],
			rz = boxes[j + 5];
		if (boxes[j + 2] - rz > cut) continue;
		const cx = boxes[j] - ox,
			cy = boxes[j + 1] - oy,
			cz = boxes[j + 2] - oz;
		if (Math.abs(c * cx + s * cz - x) > absC * rx + absS * rz + 1e-6) continue;
		if (
			Math.abs(u * cy - t * (c * cz - s * cx) - y) >
			absU * ry + absT * (absC * rz + absS * rx) + 1e-6
		)
			continue;
		// A marker ray only needs skin in front of its origin. Bound the
		// nearest possible face before projecting any triangle in this block.
		if (threshold !== Infinity) {
			const depth = t * cy + u * (c * cz - s * cx);
			const reach = absT * ry + absU * (absC * rz + absS * rx);
			if (depth + reach < threshold - 1e-6) continue;
		}
		nearest = Math.max(nearest, blockDepth(start));
		if (nearest > threshold) return nearest;
	}
	return nearest;
}

// The same immutable skin serves repeated views, including comparisons.
/** @type {WeakMap<Mesh, WeakMap<Vector, ReadonlyArray<number> | undefined>>} */
const registrations = new WeakMap();

/**
 * Project a landmark onto the nearest triangle. Keep both input and result immutable.
 * @param {Mesh} mesh
 * @param {Vector} seed World coordinates in centimetres.
 * @returns {ReadonlyArray<number> | undefined} The point, or undefined for an empty surface.
 */
export function surfaceSite(mesh, seed) {
	let sites = registrations.get(mesh);
	// An import also probes temporary coordinates, even if a later site fails
	// validation. The loaded mesh must not keep these coordinates alive.
	if (!sites) registrations.set(mesh, (sites = new WeakMap()));
	if (!sites.has(seed)) {
		// Try within 1 mm first, then search the whole surface for coarse meshes.
		const hit = closestPoint(mesh, seed, 0.1) ?? closestPoint(mesh, seed, Infinity);
		sites.set(seed, hit);
	}
	return sites.get(seed);
}

/**
 * Find the point of the surface nearest to the landmark within a radius.
 * @param {Mesh} mesh
 * @param {Vector} seed World coordinates in centimetres.
 * @param {number} radius Distance in centimetres; Infinity searches every block.
 */
function closestPoint(mesh, seed, radius) {
	const boxes = probeIndex(mesh);
	const { positions: v, faces } = mesh;
	const [x, y, z] = seed;
	let best = radius * radius;
	/** @type {number[] | undefined} */
	let hit;
	/**
	 * Keep a candidate when it lies nearer than the best point so far.
	 * @param {number} px
	 * @param {number} py
	 * @param {number} pz
	 */
	function consider(px, py, pz) {
		const d = (px - x) ** 2 + (py - y) ** 2 + (pz - z) ** 2;
		if (d < best) {
			best = d;
			hit = [px, py, pz];
		}
	}
	/**
	 * Consider the nearest point of one edge, its two ends included.
	 * @param {number} a Index of the first coordinate of the start.
	 * @param {number} b Index of the first coordinate of the end.
	 */
	function edge(a, b) {
		const dx = v[b] - v[a],
			dy = v[b + 1] - v[a + 1],
			dz = v[b + 2] - v[a + 2];
		const t = Math.max(
			0,
			Math.min(
				1,
				((x - v[a]) * dx + (y - v[a + 1]) * dy + (z - v[a + 2]) * dz) /
					(dx * dx + dy * dy + dz * dz || 1),
			),
		);
		consider(v[a] + t * dx, v[a + 1] + t * dy, v[a + 2] + t * dz);
	}
	for (let start = 0, j = 0; start < faces.length; start += blockSize, j += 6) {
		const dx = Math.max(0, Math.abs(x - boxes[j]) - boxes[j + 3]);
		const dy = Math.max(0, Math.abs(y - boxes[j + 1]) - boxes[j + 4]);
		const dz = Math.max(0, Math.abs(z - boxes[j + 2]) - boxes[j + 5]);
		if (dx * dx + dy * dy + dz * dz >= best) continue;
		const end = Math.min(start + blockSize, faces.length);
		for (let i = start; i < end; i += 3) {
			const a = 3 * faces[i],
				b = 3 * faces[i + 1],
				c = 3 * faces[i + 2];
			const ux = v[b] - v[a],
				uy = v[b + 1] - v[a + 1],
				uz = v[b + 2] - v[a + 2];
			const vx = v[c] - v[a],
				vy = v[c + 1] - v[a + 1],
				vz = v[c + 2] - v[a + 2];
			const rx = x - v[a],
				ry = y - v[a + 1],
				rz = z - v[a + 2];
			const uu = ux * ux + uy * uy + uz * uz,
				uv = ux * vx + uy * vy + uz * vz,
				vv = vx * vx + vy * vy + vz * vz;
			const ru = rx * ux + ry * uy + rz * uz,
				rv = rx * vx + ry * vy + rz * vz;
			const det = uu * vv - uv * uv;
			const u = ru * vv - rv * uv,
				w = rv * uu - ru * uv;
			if (det > 0 && u >= 0 && w >= 0 && u + w <= det) {
				consider(
					v[a] + (u * ux + w * vx) / det,
					v[a + 1] + (u * uy + w * vy) / det,
					v[a + 2] + (u * uz + w * vz) / det,
				);
			} else {
				edge(a, b);
				edge(b, c);
				edge(c, a);
			}
		}
	}
	return hit;
}
