// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — On-demand anatomical atlas. See source credits in each data pack.

import { readScan, profileControls } from './sensory-scan.js';
import { loadMeshPack, rayDepth, surfaceSite } from "/js/sensory-surface.js";

export function scanSurface(file, pose) {
	return readScan(file, anchors, normals, pose);
}
const vertex = `#version 300 es
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
uniform vec4 camera;
uniform vec2 scale;
uniform vec3 origin;
out vec3 n;
out float depth;
vec3 rotate(vec3 v) {
  float z = v.z*camera.x - v.x*camera.y;
  return vec3(v.x*camera.x + v.z*camera.y, v.y*camera.w-z*camera.z, z*camera.w+v.y*camera.z);
}
void main() {
  vec3 p = rotate(position-origin);
  gl_Position = vec4(p.xy*scale,-p.z/220.,1.);
  n = rotate(normal);
  depth = position.z;
}`;

const fragment = `#version 300 es
precision highp float;
uniform vec4 colour;
uniform int surface;
uniform float cut;
in vec3 n;
in float depth;
out vec4 pixel;
void main(){
  if (depth>cut) discard;
  vec3 norm=normalize(n+vec3(0.,0.,.00001));
  if(norm.z<0.) norm=-norm;
  vec3 key=normalize(vec3(-.45,-.7,.66));
  float diff=smoothstep(-.32,1.,dot(norm,key));
  float rim=pow(max(0.,1.-abs(norm.z)),2.6);
  float spec=pow(max(0.,dot(norm,normalize(key+vec3(0,0,1)))),32.);
  float fill=max(0.,dot(norm,normalize(vec3(.85,.35,.4))));
  float edge=max(0.,dot(norm,normalize(vec3(.65,-.4,-.45))));
  // Draw the reference skin behind the nerves. Keep the centre transparent
  // enough to see the grid and let the contour follow the actual mesh.
  if (surface == 2) {
    float contour = 1. - smoothstep(.05, .68, norm.z);
    float a = .07 + .10*diff + .47*contour;
    vec3 ink = mix(vec3(.09,.32,.46), vec3(.44,.86,.94), contour)
             + vec3(.09,.16,.17)*(diff + .45*fill);
    pixel = vec4(ink*a,a);
    return;
  }
  // Keep the tissue hue in shadow and lift the contour against the grid.
  vec3 c=colour.rgb*(vec3(.25,.30,.36)+vec3(.83,.77,.69)*diff+.19*fill)
       +vec3(.20,.36,.41)*rim+vec3(.08,.29,.30)*edge+vec3(.18,.17,.16)*spec;
  // Soft grazing light separates overlapping digits without changing
  // the opacity of the surface or relighting structures beneath it.
  if (surface == 1 && colour.a < 1.) {
    float grazing = 1. - smoothstep(.08,.76,norm.z);
    const vec3 sideLight = vec3(-.55296633,-.12064720,.82442252);
    float sheen = smoothstep(.72,.98,dot(norm,sideLight));
    float reflection = (1.-colour.a) * min(1., 1.18*grazing + .42*sheen);
    c += max(vec3(.74,.98,1.) - c, vec3(0.)) * reflection;
  }
  pixel=vec4(c,colour.a);
}`;

// Area weighted normals for the simplified geometry, independent per OBJ element.
function normals(v, faces) {
	const result = new Float32Array(v.length);
	for (let j = 0; j < faces.length; j += 3) {
		const a = 3 * faces[j],
			b = 3 * faces[j + 1],
			c = 3 * faces[j + 2];
		if (Math.max(a, b, c) >= v.length) throw new Error('Invalid atlas index');
		const x = v[b] - v[a],
			y = v[b + 1] - v[a + 1],
			z = v[b + 2] - v[a + 2];
		const u = v[c] - v[a],
			w = v[c + 1] - v[a + 1],
			t = v[c + 2] - v[a + 2];
		for (let k = j; k < j + 3; k++) {
			const i = 3 * faces[k];
			result[i] += y * t - z * w;
			result[i + 1] += z * u - x * t;
			result[i + 2] += x * w - y * u;
		}
	}
	for (let i = 0; i < v.length; i += 3) {
		const length = Math.hypot(result[i], result[i + 1], result[i + 2]) || 1;
		for (let j = i; j < i + 3; j++) result[j] /= length;
	}
	return result;
}

/** Decode the local asset only after explicit selection. */
async function unpack({ layers, packed }) {
	const binary = atob(packed);
	const bytes = new Uint8Array(binary.length);
	for (let i = 0; i < bytes.length; i++) bytes[i] = binary.charCodeAt(i);
	const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
	const buffer = await new Response(stream).arrayBuffer();
	const expected = layers.reduce((n, layer) => n + layer.vertices * 6 + layer.indices * 2, 0);
	if (buffer.byteLength !== expected) throw new Error('Incomplete anatomy');
	let offset = 0;
	return layers.map((original) => {
		const layer = { ...original, title: meshTitles[original.title] };
		const quantized = new Int16Array(buffer, offset, layer.vertices * 3);
		const positions = new Float32Array(quantized.length);
		for (let i = 0; i < positions.length; i++) positions[i] = quantized[i] / 160;
		offset += layer.vertices * 6;
		const faces = new Uint16Array(buffer, offset, layer.indices);
		offset += layer.indices * 2;
		return { layer, positions, faces, normal: normals(positions, faces) };
	});
}

const packSources = {
	thorax: () => import("/js/sensory-thorax-data.js"),
	head: () => import("/js/sensory-head-data.js"),
	nerves: () => import("/js/sensory-nerves-data.js"),
	body: () => import("/js/sensory-body-data.js"),
	female: () => import("/js/sensory-female-data.js"),
	male: () => import("/js/sensory-male-data.js"),
};

/** All packs share a coordinate system. The small thorax never requires the other packs. */
export async function unpackAtlas(whole, reference, cache) {
	const packs = reference === 'female' || reference === 'male' ? [reference] : ['thorax'];
	if (whole && reference === 'bp3d') packs.push('head', 'nerves', 'body');
	const meshes = await Promise.all(
		packs.map((name) => loadMeshPack(cache, name, async () => unpack(await packSources[name]()))),
	);
	return meshes.flat();
}

function keyOf(layer) {
	return layer.key ?? layer.fma[0];
}

/** Resolve a public structure against the requested stock mesh before changing the view. */
export async function loadStructure(hash, signal, cache) {
	const match = /^#structure\/(female|male)\/([a-z]+)$/.exec(hash);
	if (!match || signal.aborted) return null;
	const [, variant, key] = match;
	const geometry = await unpackAtlas(true, variant, cache);
	if (signal.aborted || !geometry.some(({ layer }) => keyOf(layer) === key)) return null;
	return { geometry, variant, key, signal, mountAtlas };
}

// Bound the stock mesh in model coordinates. A sphere keeps the entire
// structure in frame at any yaw, pitch or viewport aspect ratio.
function addStructureFrame(regions, geometry, view) {
	if (view?.region !== 'structure' || view.keys.length !== 1) return;
	const mesh = geometry.find(({ layer }) => keyOf(layer) === view.keys[0]);
	if (!mesh) return;
	regions.structure = layerFrame(mesh.layer.title, [mesh]);
	return mesh.layer;
}

// Compute on a layer change, never on a camera frame. Keep the source arrays separate.
function layerFrame(title, meshes) {
	const low = [Infinity, Infinity, Infinity];
	const high = [-Infinity, -Infinity, -Infinity];
	for (const { positions } of meshes) {
		for (let i = 0; i < positions.length; i++) {
			const axis = i % 3;
			low[axis] = Math.min(low[axis], positions[i]);
			high[axis] = Math.max(high[axis], positions[i]);
		}
	}
	const [x, y, z] = low.map((v, i) => (v + high[i]) / 2);
	let radiusSquared = 0;
	for (const { positions } of meshes) {
		for (let i = 0; i < positions.length; i += 3) {
			const distance = (positions[i] - x) ** 2 + (positions[i + 1] - y) ** 2 + (positions[i + 2] - z) ** 2;
			radiusSquared = Math.max(radiusSquared, distance);
		}
	}
	const span = Math.sqrt(radiusSquared) * 2.4;
	return [title, x, y, z, span, span];
}

/** Explain a rejected address without loading the other body's geometry. */
export function structureNotice(hash) {
	const [, model, key] = /^#structure\/(female|male)\/([a-z]+)$/.exec(hash) || [];
	const names = {
		uterus: "Macica i szyjka macicy", ovaries: "Jajniki", tubes: "Jajowody",
		prostate: "Gruczoł krokowy", ducts: "Pęcherzyk nasienny i przewody",
	};
	const reason = Object.hasOwn(names, key)
		? "{model} – brak struktury „{structure}”.".replace("{model}", referenceNames[model]).replace("{structure}", names[key])
		: "Link wskazuje na strukturę nieobecną w tym atlasie.";
	const panel = document.querySelector('.sensory-volume');
	if (!panel) return reason + " Wyświetlany jest atlas 2D.";
	const body = panel.querySelector('option[value="bp3d"]').closest('select').value;
	if (!['female', 'male'].includes(body)) return reason + " Widok pozostaje bez zmian.";
	const active = panel.querySelectorAll('.thorax-layers input:checked');
	const layer = active.length === 1 ? active[0].parentElement.textContent + ', ' : '';
	return reason + " Wyświetlono – {layer}{body}.".replace("{layer}", layer).replace("{body}", referenceNames[body]);
}

function structureLink(anchor, reference, layer) {
	anchor.hidden = !layer || !['female', 'male'].includes(reference);
	if (anchor.hidden) {
		anchor.removeAttribute('href');
		anchor.textContent = '';
		return;
	}
	anchor.href = "/pl/human-holonomic-atlas/body.html#structure/" + reference + '/' + keyOf(layer);
	anchor.textContent = layer.title + ' · Human Holonomic Atlas';
}

function depthLayers(geometry, toggles, camera, bounds, cut, point) {
	const x = (point[0] - 0.5) * bounds[0],
		y = (point[1] - 0.5) * bounds[1];
	const hits = [];
	geometry.forEach((mesh, index) => {
		if (!toggles[index].checked) return;
		const nearest = rayDepth(mesh, camera, bounds[4], cut, x, y);
		if (Number.isFinite(nearest)) hits.push({ nearest, title: mesh.layer.title });
	});
	return hits.sort((a, b) => b.nearest - a.nearest).map((hit) => hit.title);
}

function upload(gl, geometry) {
	const program = gl.createProgram();
	const buffers = [],
		arrays = [];
	function dispose() {
		for (const vao of arrays) gl.deleteVertexArray(vao);
		for (const buffer of buffers) gl.deleteBuffer(buffer);
		gl.deleteProgram(program);
	}
	try {
		for (const [kind, code] of [
			[gl.VERTEX_SHADER, vertex],
			[gl.FRAGMENT_SHADER, fragment],
		]) {
			const shader = gl.createShader(kind);
			gl.shaderSource(shader, code);
			gl.compileShader(shader);
			gl.attachShader(program, shader);
			gl.deleteShader(shader);
		}
		gl.linkProgram(program);
		if (!gl.getProgramParameter(program, gl.LINK_STATUS))
			throw new Error('Atlas shader unavailable');
		// Tilt leaves screen X unchanged. The largest XZ radius bounds every
		// yaw, including layers that are hidden when the atlas first opens.
		let radiusSquared = 0;
		const meshes = geometry.map(({ layer, positions, normal, faces }, i) => {
			for (let j = 0; j < positions.length; j += 3) {
				const x = positions[j], z = positions[j + 2];
				radiusSquared = Math.max(radiusSquared, x * x + z * z);
			}
			const vao = gl.createVertexArray();
			arrays.push(vao);
			gl.bindVertexArray(vao);
			for (const [slot, data] of [positions, normal, faces].entries()) {
				const target = slot === 2 ? gl.ELEMENT_ARRAY_BUFFER : gl.ARRAY_BUFFER;
				const buffer = gl.createBuffer();
				buffers.push(buffer);
				gl.bindBuffer(target, buffer);
				gl.bufferData(target, data, gl.STATIC_DRAW);
				if (slot !== 2) {
					gl.enableVertexAttribArray(slot);
					gl.vertexAttribPointer(slot, 3, gl.FLOAT, false, 0, 0);
				}
			}
			const colour = layer.colour
				.slice(1)
				.match(/../g)
				.map((hex) => parseInt(hex, 16) / 255);
			return {
				vao,
				colour,
				count: faces.length,
				type: faces instanceof Uint32Array ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT,
				index: i,
				skin: keyOf(layer) === 'skin' || keyOf(layer) === 'FMA7163',
				translucent: [
					'FMA13295',
					'FMA7485',
					'FMA7857',
					'FMA46565',
					'FMA5018',
					'FMA7163',
					'lungs',
					'skin',
					'pelvis',
					'spine',
				].includes(keyOf(layer)),
			};
		});
		if (gl.getError() !== gl.NO_ERROR) throw new Error('Atlas upload failed');
		// Render all opaque tissues first, then bone and skin without depth writes.
		meshes.sort((a, b) => Number(a.translucent) - Number(b.translucent));
		const loc = (name) => gl.getUniformLocation(program, name);
		const view = loc('camera'),
			scale = loc('scale'),
			origin = loc('origin'),
			cut = loc('cut'),
			surface = loc('surface'),
			colour = loc('colour');
		function paint(mesh, alpha, guide) {
			if (guide || alpha < 1) {
				gl.enable(gl.BLEND);
				// Destination over leaves even the fine nerve edges at their original brightness.
				if (guide) gl.blendFunc(gl.ONE_MINUS_DST_ALPHA, gl.ONE);
				else
					gl.blendFuncSeparate(
						gl.SRC_ALPHA,
						gl.ONE_MINUS_SRC_ALPHA,
						gl.ONE,
						gl.ONE_MINUS_SRC_ALPHA,
					);
				gl.enable(gl.CULL_FACE);
				gl.depthMask(false);
			}
			gl.uniform1i(surface, guide ? 2 : Number(mesh.skin));
			gl.uniform4f(colour, ...mesh.colour, alpha);
			gl.bindVertexArray(mesh.vao);
			gl.drawElements(gl.TRIANGLES, mesh.count, mesh.type, 0);
		}
		return {
			dispose,
			radius: Math.sqrt(radiusSquared),
			draw(camera, bounds, section, enabled, opacity, isolated, margin, outline) {
				gl.useProgram(program);
				const width = gl.drawingBufferWidth;
				const inset = Math.round(margin * width / gl.canvas.width);
				gl.viewport(-inset, 0, width + 2 * inset, gl.drawingBufferHeight);
				gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
				gl.enable(gl.DEPTH_TEST);
				gl.frontFace(gl.CW);
				gl.uniform4fv(view, camera);
				gl.uniform3fv(origin, bounds[4]);
				gl.uniform2f(scale, 2 / bounds[0], -2 / bounds[1]);
				gl.uniform1f(cut, section);
				for (const mesh of meshes) {
					const i = mesh.index;
					const guide = mesh.skin && outline;
					if ((!enabled[i].checked && !guide) || (isolated >= 0 && isolated !== i)) continue;
					const alpha = mesh.translucent && isolated < 0 ? opacity : 1;
					paint(mesh, alpha, guide);
				}
				gl.bindVertexArray(null);
				gl.depthMask(true);
				gl.frontFace(gl.CCW);
				gl.disable(gl.BLEND);
				gl.disable(gl.CULL_FACE);
				gl.disable(gl.DEPTH_TEST);
			},
		};
	} catch (error) {
		dispose();
		throw error;
	} finally {
		gl.bindVertexArray(null);
	}
}

// This outline is a visual guide only. It never joins the list of layers
// used for depth readings, marker occlusion or placement.
function nerveGuide(scene, peripheral, invalidate, previous) {
	if (!peripheral.length) return null;
	let shown = previous?.outline ?? true;
	const sources = {
		peripheral: "Lewa kończyna górna, szyja i tułów · BodyParts3D",
		arm: "Prawa kończyna górna · Z-Anatomy · symetryczny model referencyjny",
		legs: "Kończyny dolne · Z-Anatomy · symetryczny model referencyjny",
		limbs: "Lewa kończyna górna, szyja i tułów · BodyParts3D. Prawa kończyna górna i kończyny dolne · Z-Anatomy · symetryczny model referencyjny.",
	};
	const row = document.createElement('p');
	row.className = 'nerve-guide';
	const name = document.createElement('span');
	const toggle = document.createElement('button');
	toggle.type = 'button';
	toggle.textContent = "Obrys ciała";
	toggle.title = "Pokaż powierzchnię z BodyParts3D dla orientacji. Podczas badania głębokości pozostaje ukryta.";
	row.append(name, toggle);
	scene.before(row);
	function reflect() {
		toggle.setAttribute('aria-pressed', String(shown && !toggle.disabled));
	}
	toggle.onclick = () => {
		shown = !shown;
		reflect();
		invalidate();
	};
	return {
		row,
		get selected() {
			return shown;
		},
		get visible() {
			return !row.hidden && shown && !toggle.disabled;
		},
		update(preset, probing) {
			row.hidden = !Object.hasOwn(sources, preset);
			name.textContent = row.hidden ? '' : sources[preset];
			toggle.disabled = probing;
			reflect();
		},
	};
}

// Keep the visible key and its accessible description tied to the rendered layer.
function layerKey(layer, label, toggle, hra) {
	const paired = layer.group === 'arm' || layer.group === 'legs';
	const origin = paired ? "Symetryczny model referencyjny" : hra ? 'HuBMAP v1.10' : 'BodyParts3D';
	toggle.setAttribute('aria-description', origin + ' · ' + label.title);
	const swatch = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
	swatch.setAttribute('aria-hidden', 'true');
	swatch.setAttribute('viewBox', '0 0 12 12');
	const mark = document.createElementNS(swatch.namespaceURI, 'circle');
	mark.setAttribute('cx', '6');
	mark.setAttribute('cy', '6');
	mark.setAttribute('r', '5');
	mark.setAttribute('fill', layer.colour);
	swatch.append(mark);
	label.append(swatch);
}

// Nearest skin vertices to illustrative device landmarks, in centimetres relative
// to the atlas origin. Channel aliases preserve the public and Devices vocabularies.
const chest = {
	'chest-ecg': [3.2, 2, 13],
	'chest-hr': [-6.4, 2.2, 13.1],
	'chest-motion': [0.1, -7.9, 7.7],
	'chest-breath': [-0.1, 9.7, 12.4],
};
const anchors = {
	...chest,
	'scalp-eeg': [0.3, -41.3, -0.6],
	'forehead-fnirs': [-2.9, -35.1, 8],
	'forehead-ppg': [2.8, -35.4, 7.9],
	'head-imu': [7.7, -32.4, -2.5],
	'eyes-gaze': [-3.1, -29.8, 7.2],
	'eyes-visual': [3.3, -29.8, 7.1],
	'ears-audio': [-6.9, -28.2, -3.1],
	'mouth-breath': [0.1, -24.4, 9.8],
	'face-expression': [4.2, -25.5, 7.8],
	'body-tactile': [0.1, 17.3, 12.2],
	'surface-emg': [-24.6, 8.2, -2.7],
	'arm-glucose': [24.5, 8.2, -2.7],
	'wrist-emotibit': [-25.1, 41.4, 4.7],
	'wrist-wearables': [25.4, 41.1, 4.6],
	'wrist-apollo': [26.7, 44, 5.7],
	'hands-haptics': [-26.3, 48.5, 5.8],
};
const aliases = {
	'head-motion': 'head-imu',
	'mouth-nose-breath': 'mouth-breath',
	'face-body-expression': 'face-expression',
	'thorax-breath': 'chest-breath',
	'torso-tactile': 'body-tactile',
	'wrist-autonomic': 'wrist-emotibit',
};
// Approximate sites snapped independently to each source skin in chest coordinates.
const referenceSites = {
	female: {
		'scalp-eeg': [0.1, -42.4, -0.4],
		'forehead-fnirs': [-2.9, -35.7, 9.2],
		'forehead-ppg': [2.3, -36.0, 9.0],
		'head-imu': [7.7, -32.5, -1.7],
		'eyes-gaze': [-3.9, -33.0, 9.1],
		'eyes-visual': [3.1, -33.2, 9.1],
		'ears-audio': [-9.0, -31.0, -2.0],
		'mouth-breath': [-0.2, -27.6, 11.3],
		'face-expression': [4.2, -28.0, 8.9],
		'chest-ecg': [2.0, -0.0, 10.3],
		'chest-hr': [-5.1, 5.0, 12.0],
		'chest-motion': [0.1, -6.9, 7.1],
		'chest-breath': [-0.0, 11.9, 12.1],
		'body-tactile': [1.2, 18.4, 14.1],
		'surface-emg': [-27.4, 6.2, -4.0],
		'arm-glucose': [26.2, 6.4, -3.8],
		'wrist-emotibit': [-35.1, 31.9, 2.9],
		'wrist-wearables': [34.2, 32.0, 3.0],
		'wrist-apollo': [36.3, 34.8, 3.1],
		'hands-haptics': [-43.2, 40.8, 3.7],
	},
	male: {
		'scalp-eeg': [0.1, -44.0, 0.1],
		'forehead-fnirs': [-2.5, -36.8, 11.1],
		'forehead-ppg': [2.8, -36.8, 11.4],
		'head-imu': [10.0, -32.5, -1.3],
		'eyes-gaze': [-4.2, -33.0, 10.0],
		'eyes-visual': [2.9, -32.9, 10.5],
		'ears-audio': [-9.2, -31.0, -1.1],
		'mouth-breath': [-0.3, -27.2, 12.6],
		'face-expression': [5.5, -28.0, 10.7],
		'chest-ecg': [2.3, 0.4, 12.6],
		'chest-hr': [-4.9, 5.1, 14.6],
		'chest-motion': [-0.1, -7.9, 9.1],
		'chest-breath': [0.1, 10.9, 14.8],
		'body-tactile': [1.1, 18.1, 15.2],
		'surface-emg': [-28.5, 5.9, -4.0],
		'arm-glucose': [29.0, 5.7, -4.0],
		'wrist-emotibit': [-37.7, 32.2, 2.1],
		'wrist-wearables': [37.8, 32.0, 2.3],
		'wrist-apollo': [40.0, 35.7, 2.4],
		'hands-haptics': [-44.8, 39.3, 2.7],
	},
};

function setReferenceRegions(regions, female) {
	regions.full = ["Całe ciało", 0, female ? 40 : 47, 0, female ? 176 : 194, 111];
	regions.upper = ["Górna część ciała", 0, 0, 0, 104, 110];
	regions.head = ["Głowa", 0, -32, 0, 33, 26];
	// The two HRA meshes differ in hand span and distance from the chest.
	const wrist = female ? [38, 3, 34, 30] : [40, 2, 34, 34];
	regions.left = ["Lewy nadgarstek", female ? 38 : 41, ...wrist];
	regions.right = ["Prawy nadgarstek", female ? -38 : -41, ...wrist];
	regions.pelvis = ["Miednica", 0, 45, 0, 42, 43];
}

function atlasRegions(hra, female, scan) {
	const regions = {
		full: ["Całe ciało", 0, 44, 0, 187, 76],
		upper: ["Górna część ciała", 0, 0, 0, 102, 74],
		head: ["Głowa", 0, -30, 0, 32, 25],
		chest: ["Klatka piersiowa", 0, 0, 0, 51, 38],
		// Include the fingertips when rotating the wrist at default zoom.
		left: ["Lewy nadgarstek", 26, 45, 5, 35, 31],
		right: ["Prawy nadgarstek", -26, 45, 5, 35, 31],
		selected: ["Wybrane miejsce na ciele", 0, 0, 0, 30, 24],
	};
	if (hra) setReferenceRegions(regions, female);
	if (scan) {
		if (scan.regional) delete regions.selected;
		regions.full = ["Mój skan", 0, scan.h * 0.259, 0, scan.h * 1.08, scan.w * 1.1];
		for (const id of ['upper', 'head', 'chest', 'left', 'right']) delete regions[id];
	} else if (!hra) regions.legs = ["Kończyny dolne", 0, 82, 0, 108, 52];
	if (!hra && !scan) regions.arm = ["Lewa kończyna górna i szyja", 15, 18, 0, 91, 41];
	if (!hra && !scan) regions.otherArm = ["Prawa kończyna górna i szyja", -15, 18, 0, 91, 41];
	return regions;
}

function link(text, href) {
	const a = document.createElement('a');
	a.href = href;
	a.textContent = text;
	a.target = '_blank';
	a.rel = 'noopener noreferrer';
	return a;
}

/** Bind independent anatomy controls to the shared camera and device overlay. */
export function mountAtlas(
	canvas,
	geometry,
	scene,
	invalidate,
	whole,
	section,
	reference,
	invalidateOverlay,
	pair,
	previous,
	placements,
	siteList,
) {
	const scan = reference === 'scan' ? geometry[0] : null;
	const hra = !scan && reference !== 'bp3d';
	const female = reference === 'female';
	const layers = geometry.map((mesh) => mesh.layer);
	const skin = geometry.find(({ layer }) => keyOf(layer) === 'skin' || keyOf(layer) === 'FMA7163');
	const skinIndex = geometry.indexOf(skin);
	const blockedSites = new Map();
	let direction = '';
	function behindSkin(camera, cut) {
		if (!skin || !toggles[skinIndex].checked || (isolated >= 0 && isolated !== skinIndex)) return;
		const pose = [...camera, cut].join('/');
		if (pose !== direction) {
			direction = pose;
			blockedSites.clear();
		}
		return (point) => {
			if (!blockedSites.has(point)) {
				// Half a millimetre avoids classifying the marker's own face as a blocker.
				const tolerance = 0.05;
				blockedSites.set(point, rayDepth(skin, camera, point, cut, 0, 0, tolerance) > tolerance);
			}
			return blockedSites.get(point);
		};
	}
	const seeds = scan ? scan.seeds : whole ? referenceSites[reference] || anchors : chest;
	function anchor(id) {
		const seed = seeds[aliases[id] || id];
		return seed && skin ? (placements.get(seed) ?? surfaceSite(skin, seed)) : seed;
	}
	const region = document.createElement('select');
	region.setAttribute('aria-label', "Obszar atlasu");
	const regions = atlasRegions(hra, female, scan);
	const linkedLayer = addStructureFrame(regions, geometry, previous);
	if (whole) for (const [id, [name]] of Object.entries(regions)) region.add(new Option(name, id));

	const box = document.createElement('details');
	box.className = 'thorax-layers';
	const summary = document.createElement('summary');
	const card = document.createElement('a');
	card.className = 'underline';
	const grid = document.createElement('div');
	const toggles = layers.map((layer) => {
		const label = document.createElement('label');
		label.title = layer.source ?? layer.fma.join(', ');
		const toggle = document.createElement('input');
		toggle.type = 'checkbox';
		if (!scan) layerKey(layer, label, toggle, hra);
		toggle.checked = !['arm', 'legs'].includes(layer.group);
		label.append(toggle, layer.title);
		grid.append(label);
		return toggle;
	});
	const preset = document.createElement('select');
	preset.setAttribute('aria-label', whole ? "Struktury ciała" : "Struktury klatki piersiowej");
	const presets = {
		all: "Wszystkie struktury",
		heart: "Serce",
		air: "Drogi oddechowe",
		flow: "Serce i naczynia",
		bones: whole ? "Szkielet" : "Klatka piersiowa",
		...(whole
			? { neural: "Mózg i nerwy czaszkowe", ocular: "Oczy i zwoje rzęskowe", surface: "Skóra" }
			: {}),
		custom: "Własny wybór warstw",
	};
	if (hra)
		Object.assign(presets, {
			air: "Płuca i drogi oddechowe",
			neural: "Mózg i rdzeń kręgowy",
			ocular: "Oczy i nerwy oczne",
			bones: "Kręgosłup i miednica",
			pelvic: female ? "Macica, jajowody i jajniki" : "Gruczoł krokowy i drogi nasienne",
			urinary: "Nerki i pęcherz moczowy",
		});
	const peripheral = layers.filter((layer) => layer.group === 'peripheral').map(keyOf);
	const arm = layers.filter((layer) => layer.group === 'arm').map(keyOf);
	const legs = layers.filter((layer) => layer.group === 'legs').map(keyOf);
	if (peripheral.length)
		Object.assign(presets, {
			peripheral: "Nerwy obwodowe · lewa strona",
			arm: "Prawa kończyna górna · Z-Anatomy",
			legs: "Nerwy kończyn dolnych · Z-Anatomy",
			limbs: "Wszystkie nerwy obwodowe",
		});
	if (scan)
		for (const id of Object.keys(presets)) if (!['all', 'custom'].includes(id)) delete presets[id];
	if (peripheral.length) presets.all = "Struktury źródłowe";
	if (scan) presets.all = "Mój skan";
	function original(i) {
		return !['arm', 'legs'].includes(layers[i].group);
	}
	for (const [id, title] of Object.entries(presets)) preset.add(new Option(title, id));
	preset.querySelector('[value="custom"]').disabled = true;
	const opacity = document.createElement('input');
	opacity.type = 'range';
	opacity.min = '5';
	opacity.max = '100';
	opacity.value = scan && layers.length === 1 ? '100' : '22';
	const label = document.createElement('label');
	label.append(
		scan
			? "Krycie powierzchni"
			: hra
				? "Krycie skóry, płuc i kości"
				: whole
					? "Krycie skóry, kości i przepony"
					: "Krycie żeber, mostka i przepony",
		opacity,
	);
	function inDetail() {
		return region.value === 'structure' || region.value === 'layers';
	}
	function fitLayers() {
		const enabled = geometry.filter((_, i) => toggles[i].checked);
		if (enabled.length === 1 && enabled[0].layer === linkedLayer) {
			region.value = 'structure';
			return;
		}
		if (!regions.layers) region.add(new Option("Wybrane warstwy", 'layers'));
		regions.layers = layerFrame("Wybrane warstwy", enabled);
		region.value = 'layers';
	}
	function discardLayerFrame() {
		if (regions.layers && region.value !== 'layers') {
			region.querySelector('[value="layers"]').remove();
			delete regions.layers;
		}
	}
	function update() {
		discardLayerFrame();
		guide?.update(preset.value, !report.hidden);
		const count = toggles.filter((input) => input.checked).length;
		structureLink(card, reference, count === 1 ? layers[toggles.findIndex(input => input.checked)] : null);
		summary.textContent = "Warstwy anatomiczne · " + count + ' / ' + layers.length;
		for (const input of toggles) input.disabled = count === 1 && input.checked;
		invalidate();
	}
	grid.onchange = () => {
		// An added layer may lie entirely outside the linked organ's bounds.
		if (inDetail()) {
			fitLayers();
			resetStructureView();
		}
		preset.value = 'custom';
		update();
	};
	opacity.oninput = invalidate;
	const focusRegions = {
		peripheral: 'arm',
		arm: 'otherArm',
		legs: 'legs',
		limbs: 'full',
		neural: 'head',
		ocular: 'head',
		heart: 'chest',
		air: 'chest',
	};
	if (hra)
		Object.assign(focusRegions, {
			neural: 'upper',
			pelvic: 'pelvis',
			urinary: 'full',
			flow: 'chest',
			bones: 'full',
		});
	function reframe() {
		zoom.value = '100';
		section.value = section.max;
		const focus = focusRegions[preset.value];
		if (
			whole &&
			(preset.value === 'custom' ||
				(focus &&
					!(hra && preset.value === 'neural' && ['head', 'chest'].includes(region.value)) &&
					![focus, 'full'].includes(region.value) &&
					!(region.value === 'upper' && ['head', 'chest'].includes(focus))))
		) {
			preset.value = 'all';
			toggles.forEach((input, i) => (input.checked = original(i)));
			opacity.value = scan && layers.length === 1 ? '100' : '22';
			update();
		} else invalidate();
	}
	preset.onchange = () => {
		const sets = {
			arm,
			legs,
			limbs: [...peripheral, ...arm, ...legs],
			peripheral,
			heart: ['FMA7088'],
			air: ['FMA7393'],
			flow: ['FMA7088', 'FMA3736', 'FMA49911', 'FMA50720', 'FMA50723'],
			bones: ['FMA9140', 'FMA7485', 'FMA7857', 'FMA46565', 'FMA5018'],
			neural: ['FMA50801', 'FMA6964', 'FMA50863', 'FMA52570'],
			ocular: ['FMA6964', 'FMA50863', 'FMA52570', 'FMA12514'],
			surface: ['FMA7163'],
		};
		if (hra)
			Object.assign(sets, {
				heart: ['heart'],
				air: ['lungs', 'air'],
				flow: ['heart', 'vessels'],
				neural: ['brain', 'cord', 'optic'],
				ocular: ['eyes', 'optic'],
				bones: ['spine', 'pelvis'],
				surface: ['skin'],
				pelvic: ['uterus', 'ovaries', 'tubes', 'prostate', 'ducts'],
				urinary: ['kidneys', 'bladder'],
			});
		if (whole) region.value = focusRegions[preset.value] || 'full';
		zoom.value = '100';
		section.value = section.max;
		toggles.forEach((input, i) => {
			input.checked =
				preset.value === 'all' ? original(i) : sets[preset.value].includes(keyOf(layers[i]));
		});
		opacity.value = scan || ['bones', 'surface'].includes(preset.value) ? '100' : '22';
		update();
	};
	const zoom = document.createElement('input');
	zoom.type = 'range';
	zoom.min = '100';
	zoom.max = '200';
	zoom.value = '100';
	zoom.oninput = invalidate;
	const magnification = document.createElement('label');
	magnification.append("Powiększenie atlasu", zoom);
	box.append(summary, grid, label, magnification);
	const credit = document.createElement('p');
	credit.className = 'thorax-credit';
	if (scan) {
		label.hidden = layers.length === 1;
		preset.hidden = true;
	}
	if (scan)
		credit.textContent =
			"Prywatna powierzchnia OBJ · " +
			Math.round(scan.h * 10) +
			" mm wysokości · jednostki OBJ " +
			scan.unit +
			(scan.motionPhase
				? " · Przewidywana faza " + scan.motionPhase + ". Szacowanie dla czujników wyłączone."
				: scan.regional
					? " · Skan części ciała. Szacowanie dla czujników wyłączone."
					: " · Sprawdź oszacowane punkty orientacyjne.") +
			(scan.motionPhase
				? " Modelowane powierzchnie mogą być ekstrapolowane poza punkty orientacyjne."
				: layers.length > 1
				? " Warstwy dopasowane lokalnie. Sprawdź wyrównanie."
				: " Bez wewnętrznych struktur anatomicznych.") +
			" Skan pozostaje w tej karcie.";
	else if (hra)
		credit.append(
			link(
				'Human Reference Atlas · ' + (female ? "Model żeński" : "Model męski") + ' v1.10',
				'https://doi.org/10.48539/' + (female ? 'HBM637.DWBM.744' : 'HBM833.WZWN.425'),
			),
			' · Kristen Browne & Heidi Schlehlein, HuBMAP (2026) · ',
			link('CC BY 4.0', 'https://creativecommons.org/licenses/by/4.0/'),
			". FLUCTARA · wybór, uproszczenie i oznaczenie struktur kolorami. Położenie czujników jest przybliżone. Przerywane okręgi oznaczają miejsca zasłonięte przez skórę. Etykiety u góry wskazują punkty końcowe poza polem widzenia lub przekrojem. Model referencyjny jest niezależny od Twojej tożsamości i dostępu do urządzeń.",
		);
	else
		credit.append(
			link(
				'BodyParts3D',
				'https://dbarchive.biosciencedbc.jp/data/bodyparts3d/LATEST/README_e.html',
			),
			', © The Database Center for Life Science licensed under ',
			link('CC Attribution 4.0 International', 'https://creativecommons.org/licenses/by/4.0/'),
			". FLUCTARA · wybrane, uproszczone i oznaczone kolorami struktury modelu referencyjnego dorosłego mężczyzny. Położenie czujników jest przybliżone. Przerywane okręgi oznaczają miejsca zasłonięte przez skórę. Etykiety u góry wskazują punkty końcowe poza polem widzenia lub przekrojem." +
				(whole
					? " BodyParts3D 4.3 dodaje wybrane nerwy po lewej stronie szyi i klatki piersiowej oraz nerwy lewej kończyny górnej. Drogi sygnałów są oddzielone od anatomii nerwów."
					: ''),
		);
	if (peripheral.length)
		credit.append(
			" Nerwy prawej ręki i prawej nogi · ",
			link('Z-Anatomy', 'https://github.com/Z-Anatomy/Models-of-human-anatomy'),
			' · K. Okubo, G. Kervyn, M. Zielinski and L. Vinent · ',
			link('CC BY-SA 4.0', 'https://creativecommons.org/licenses/by-sa/4.0/'),
			". Wybrane krzywe dopasowano do tego modelu referencyjnego. Źródło wykorzystuje pary symetryczne.",
		);
	// Only the two HRA specimens share a comparison session. Other views own their GPU resources.
	const gpu = pair.get(reference) ?? upload(canvas.getContext('webgl2'), geometry);
	if (hra) pair.set(reference, gpu);
	const probe = document.createElement('button');
	probe.type = 'button';
	probe.textContent = "Zbadaj głębokość";
	probe.setAttribute('aria-pressed', 'false');
	const report = document.createElement('p');
	report.className = 'atlas-depth';
	report.setAttribute('role', 'status');
	report.hidden = true;
	const isolate = document.createElement('select');
	isolate.className = 'atlas-isolate';
	isolate.setAttribute('aria-label', "Wyodrębnij badaną warstwę");
	isolate.hidden = true;
	let isolated = -1;
	function resetStructureView() {
		zoom.value = '100';
		section.value = section.max;
		isolated = -1;
		cancelPick();
	}
	region.onchange = () => {
		if (region.value !== 'structure') return reframe();
		resetStructureView();
		preset.value = 'custom';
		opacity.value = '100';
		toggles.forEach((input, i) => (input.checked = layers[i] === linkedLayer));
		update();
	};
	isolate.onchange = () => {
		isolated = layers.findIndex((layer) => keyOf(layer) === isolate.value);
		invalidate();
	};
	const heartIndex = layers.findIndex((layer) => keyOf(layer) === (hra ? 'heart' : 'FMA7088'));
	const cursor = [0.5, 0.5];
	let query = '';
	const calibration = document.createElement('div');
	calibration.className = 'atlas-calibration';
	const message = document.createElement('span');
	message.setAttribute('role', 'status');
	const place = document.createElement('button'),
		reset = document.createElement('button');
	place.type = reset.type = 'button';
	place.textContent = "Umieść na skórze";
	reset.textContent = "Przywróć położenie";
	calibration.append(message, place, reset);
	let placementEdited;
	if (whole && skin && !scan?.regional)
		placementEdited = profileControls(
			calibration,
			scan ? scan.hash : reference + '-v1',
			seeds,
			placements,
			(p) => surfaceSite(skin, p),
			() => {
				blockedSites.clear();
				cancelPick();
				invalidate();
			},
		);
	calibration.hidden = true;
	let candidate;
	function cancelPick() {
		candidate = null;
		place.disabled = true;
		query = '';
	}
	function apply(clear) {
		const seed = seeds[aliases[siteList.value] || siteList.value];
		if (!seed || calibration.hidden) return;
		if (clear) placements.delete(seed);
		else if (candidate?.seed === seed) placements.set(seed, candidate.point);
		else return;
		placementEdited?.();
		// In site focus the camera moves with the sensor. Keep the probe on it.
		if (region.value === 'selected') cursor.fill(0.5);
		blockedSites.clear();
		cancelPick();
		invalidate();
	}
	place.onclick = () => apply(false);
	reset.onclick = () => apply(true);
	function preview(camera, bounds, cut) {
		cancelPick();
		const id = siteList.value;
		const seed = seeds[aliases[id] || id];
		reset.disabled = !placements.has(seed);
		if (!seed) {
			message.textContent = "Wybierz miejsce do kalibracji";
			return;
		}
		const base = surfaceSite(skin, seed);
		const distance = (point) => Math.hypot(...point.map((v, i) => v - base[i])) * 10;
		const label = siteList.selectedOptions[0].textContent;
		const current = reset.disabled
			? "Model referencyjny"
			: distance(placements.get(seed)).toFixed(1) + " mm przesunięcia";
		let hint = "Włącz warstwę skóry i przywróć pełny przekrój";
		if (
			section.value === section.max &&
			toggles[skinIndex].checked &&
			(isolated < 0 || isolated === skinIndex)
		) {
			const [c, s, t, u] = camera,
				[ox, oy, oz] = bounds[4];
			const x = (cursor[0] - 0.5) * bounds[0],
				y = (cursor[1] - 0.5) * bounds[1];
			const z = rayDepth(skin, camera, bounds[4], cut, x, y);
			hint = "Przesuń celownik na skórę";
			if (Number.isFinite(z)) {
				const d = u * z - t * y;
				const point = [ox + c * x - s * d, oy + u * y + t * z, oz + s * x + c * d];
				const mm = distance(point);
				hint = "Zachowaj odległość do 50 mm od punktu odniesienia";
				if (mm <= 50) {
					candidate = { seed, point };
					place.disabled = false;
					hint = "Podgląd " + mm.toFixed(1) + ' mm';
				}
			}
		}
		message.textContent = label + ' · ' + current + ' · ' + hint + " · Bez zapisu tylko na czas tej sesji";
	}

	function move(x, y) {
		cancelPick();
		cursor[0] = Math.max(0, Math.min(1, x));
		cursor[1] = Math.max(0, Math.min(1, y));
		invalidateOverlay();
	}
	function setProbe(enabled) {
		cancelPick();
		calibration.hidden = !enabled || !whole || !skin || !!scan?.regional;
		isolate.hidden = report.hidden = !enabled;
		const hideOutline = guide?.visible;
		guide?.update(preset.value, enabled);
		if (!enabled) {
			isolated = -1;
			query = '';
		}
		if (!enabled || hideOutline) invalidate();
		probe.setAttribute('aria-pressed', String(!report.hidden));
	}
	// A wrapped toolbar and the new readout can move the crosshair out
	// of view. The intersection observer suspends painting off screen.
	function keepCrosshairInView() {
		const rect = scene.getBoundingClientRect();
		const centre = rect.top + rect.height / 2;
		if (centre < 0 || centre > window.innerHeight)
			scene.scrollIntoView({ block: 'center', behavior: 'instant' });
	}
	// The first readout arrives with the next painted frame and can wrap.
	let awaitingReadout = false;
	function followFirstReadout(busy) {
		if (busy || !awaitingReadout) return;
		awaitingReadout = false;
		keepCrosshairInView();
	}
	probe.onclick = () => {
		setProbe(report.hidden);
		awaitingReadout = !report.hidden;
		if (awaitingReadout) {
			scene.lastChild.focus({ preventScroll: true });
			keepCrosshairInView();
		}
		move(0.5, 0.5);
	};
	// Preserve viewing parameters, never project one specimen's mesh IDs onto another.
	function restoreRegion() {
		if (previous.region === 'layers' && preset.value === 'custom') fitLayers();
		else region.value = Object.hasOwn(regions, previous.region) ? previous.region : 'full';
	}
	function restoreLayers() {
		let unavailable = 0;
		if (previous.preset === 'custom') {
			const matched = layers.map((layer) => previous.keys.includes(keyOf(layer)));
			const count = matched.filter(Boolean).length;
			unavailable = previous.keys.length - count;
			preset.value = count ? 'custom' : 'all';
			toggles.forEach((input, i) => (input.checked = !count || matched[i]));
		} else {
			preset.value = previous.preset;
			preset.onchange();
		}
		restoreRegion();
		zoom.value = previous.zoom;
		opacity.value = previous.opacity;
		section.value = previous.section;
		box.open = previous.open;
		setProbe(previous.probing);
		isolated = layers.findIndex((layer) => keyOf(layer) === previous.isolated);
		move(...previous.cursor);
		return unavailable;
	}
	const guide = nerveGuide(scene, peripheral, invalidate, previous);
	const unavailable = previous ? restoreLayers() : 0;
	scene.before(box, card, report, isolate);
	if (whole && !scan?.regional) scene.before(calibration);
	scene.parentNode.append(credit);
	update();
	return {
		unavailable,
		regional: !!scan?.regional,
		inDetail,
		snapshot() {
			return {
				region: region.value,
				preset: preset.value,
				outline: guide?.selected,
				zoom: zoom.value,
				opacity: opacity.value,
				section: section.value,
				open: box.open,
				probing: !report.hidden,
				isolated: isolated >= 0 ? keyOf(layers[isolated]) : null,
				cursor: [...cursor],
				keys: layers.filter((_, i) => toggles[i].checked).map(keyOf),
			};
		},
		probe,
		probing: () => !report.hidden,
		move,
		step(dx, dy) {
			move(cursor[0] + dx, cursor[1] + dy);
		},
		onCursor(x, y, width, height) {
			return !report.hidden && Math.hypot(x - width * cursor[0], y - height * cursor[1]) <= 22;
		},
		cancelPick,
		trace(camera, bounds, cut, busy) {
			if (report.hidden) return;
			const key = [
				...camera,
				...bounds,
				cut,
				...cursor,
				siteList.value,
				isolated,
				...toggles.map((input) => input.checked),
			].join('/');
			if (isolate.disabled !== busy) isolate.disabled = busy;
			if (busy) {
				place.disabled = true;
				candidate = null;
				if (query) report.textContent = "Zwolnij, aby zbadać warstwy";
			} else if (query !== key) {
				const names = depthLayers(geometry, toggles, camera, bounds, cut, cursor);
				const caption =
					"Dotknij ekranu, przeciągnij celownik lub użyj klawiszy strzałek · Od najbliższej warstwy do najdalszej · " +
					(names.join(' → ') || "W tym miejscu nie włączono żadnej struktury");
				if (report.textContent !== caption || !query) {
					if (report.textContent !== caption) report.textContent = caption;
					isolate.replaceChildren(
						new Option("Wszystkie włączone warstwy", ''),
						...names.map(
							(name) =>
								new Option(
									"Wyodrębnij · " + name,
									keyOf(layers.find((layer) => layer.title === name)),
								),
						),
					);
					if (isolated >= 0 && !names.includes(layers[isolated].title)) isolated = -1;
					if (isolated >= 0) isolate.value = keyOf(layers[isolated]);
				}
			}
			if (!busy && query !== key && !calibration.hidden) preview(camera, bounds, cut);
			followFirstReadout(busy);
			query = busy ? '' : key;
			return isolated;
		},
		inspect(ctx, width, height) {
			if (report.hidden) return;
			const x = width * cursor[0],
				y = height * cursor[1];
			ctx.save();
			ctx.beginPath();
			ctx.arc(x, y, 10, 0, 2 * Math.PI);
			ctx.moveTo(x - 15, y);
			ctx.lineTo(x + 15, y);
			ctx.moveTo(x, y - 15);
			ctx.lineTo(x, y + 15);
			ctx.strokeStyle = '#02121c';
			ctx.lineWidth = 4;
			ctx.stroke();
			ctx.strokeStyle = '#faffaf';
			ctx.lineWidth = 1.5;
			ctx.stroke();
			ctx.restore();
		},
		preset,
		/** Move the live zoom slider with the expanded scene. */
		magnification,
		reference,
		heart: hra ? (female ? [4, 0, 0] : [3, 0, 5]) : [2.5, 0, 4],
		whole,
		/** Horizontal radius about the model origin, in atlas units. */
		radius: gpu.radius,
		region,
		anchor,
		// Only the original HRA skin can supply a public section height. Never
		// serialise a personal scan, a user placement or a device identifier.
		sectionHeight(id) {
			if (!hra || !skin || !whole) return;
			const seed = referenceSites[reference]?.[aliases[id] || id];
			if (!seed) return;
			const point = surfaceSite(skin, seed);
			let top = Infinity;
			for (let j = 1; j < skin.positions.length; j += 3) {
				top = Math.min(top, skin.positions[j]);
			}
			return Math.round((point[1] - top) * 100);
		},
		behindSkin,
		bounds(width, height, selected) {
			const [, x, y, z, h, w] = regions[whole ? region.value : 'chest'];
			const origin = region.value === 'selected' ? anchor(selected) || [0, 0, 0] : [x, y, z];
			const factor = 100 / Number(zoom.value);
			const span = Math.max(
				h * factor,
				((whole ? w * factor : Math.max(27, w * factor)) * height) / width,
			);
			return [(span * width) / height, span, 0, 1, origin];
		},
		select(id) {
			if (!anchor(id)) return false;
			if (whole) region.value = 'selected';
			reframe();
			return true;
		},
		resetZoom() {
			if (whole) region.value = 'full';
			discardLayerFrame();
			zoom.value = '100';
			invalidate();
		},
		heartVisible: () =>
			heartIndex >= 0 && toggles[heartIndex].checked && (isolated < 0 || isolated === heartIndex),
		draw(camera, bounds, section, margin = 0) {
			gpu.draw(camera, bounds, section, toggles, Number(opacity.value) / 100, isolated, margin, guide?.visible);
		},
		dispose() {
			card.remove();
			guide?.row.remove();
			box.remove();
			probe.remove();
			report.remove();
			calibration.remove();
			isolate.remove();
			credit.remove();
			preset.remove();
			region.remove();
			if (!hra) gpu.dispose();
			if (scan) for (const seed of Object.values(seeds)) placements.delete(seed);
		},
	};
}

const referenceNames = {"male": "Model męski", "female": "Model żeński", "scan": "Mój skan"};
const meshTitles = {"Heart": "Serce", "Airways": "Drogi oddechowe", "Arteries": "Tętnice", "Veins": "Żyły", "Esophagus": "Przełyk", "Spine": "Kręgosłup", "Diaphragm": "Przepona", "Sternum": "Mostek", "Ribs and cartilage": "Żebra i chrząstki", "Brain regions": "Obszary mózgu", "Ciliary ganglia and short ciliary nerves": "Zwoje rzęskowe i nerwy rzęskowe krótkie", "Optic pathways": "Drogi wzrokowe", "Cranial nerve branches": "Gałęzie nerwów czaszkowych", "Eyes and lacrimal glands": "Oczy i gruczoły łzowe", "Skull region": "Okolica czaszki", "Left brachial plexus": "Lewy splot ramienny", "Left cervical nerves": "Lewe nerwy szyjne", "Left median & digital branches": "Lewy nerw pośrodkowy i gałęzie palcowe", "Left ulnar nerve": "Lewy nerw łokciowy", "Left radial & digital branches": "Lewy nerw promieniowy i gałęzie palcowe", "Left axillary & musculocutaneous": "Lewy nerw pachowy i mięśniowo-skórny", "Left thoracic nerves": "Lewe nerwy piersiowe", "Left phrenic nerve": "Lewy nerw przeponowy", "Right brachial plexus": "Prawy splot ramienny", "Right median": "Prawy nerw pośrodkowy", "Right ulnar": "Prawy nerw łokciowy", "Right radial": "Prawy nerw promieniowy", "Right axillary": "Prawy nerw pachowy", "Right musculocutaneous": "Prawy nerw mięśniowo-skórny", "Left sciatic & femoral": "Lewy nerw kulszowy i udowy", "Right sciatic & femoral": "Prawy nerw kulszowy i udowy", "Left tibial & plantar": "Lewy nerw piszczelowy i nerwy podeszwowe", "Right tibial & plantar": "Prawy nerw piszczelowy i nerwy podeszwowe", "Left fibular": "Lewy nerw strzałkowy", "Right fibular": "Prawy nerw strzałkowy", "Additional arteries": "Dodatkowe tętnice", "Additional veins": "Dodatkowe żyły", "Additional bones": "Dodatkowe kości", "Skin": "Skóra", "Trachea and bronchi": "Tchawica i oskrzela", "Cardiac vessels and great vessels": "Naczynia serca i wielkie naczynia", "Spinal cord": "Rdzeń kręgowy", "Ocular nerves": "Nerwy oka", "Eyes": "Oczy", "Kidneys": "Nerki", "Urinary bladder": "Pęcherz moczowy", "Vertebral column": "Kręgosłup", "Pelvic bones": "Kości miednicy", "Uterus and cervix": "Macica i szyjka macicy", "Ovaries": "Jajniki", "Uterine tubes": "Jajowody", "Lungs": "Płuca", "Prostate": "Gruczoł krokowy", "Seminal vesicle and ducts": "Pęcherzyk nasienny i przewody"};
