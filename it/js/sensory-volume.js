// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Interactive WebGL volume and projected sensory pathways
import { anatomy, dimensions, landmark } from "/js/sensory-density.js";

const vertex = `#version 300 es
out vec2 uv;
void main() {
  vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
  uv = vec2(p.x, 1. - p.y);
  gl_Position = vec4(2. * p - 1., 0., 1.);
}`;

const fragment = `#version 300 es
precision highp float;
precision highp sampler3D;
in vec2 uv;
out vec4 colour;
uniform sampler3D volume;
uniform vec3 size;
uniform vec4 camera;
uniform vec4 frame;
uniform vec2 layers;
uniform float sectionZ;
vec3 inverseView(vec3 p) {
  float z = camera.w * p.z - camera.z * p.y;
  return vec3(camera.x*p.x - camera.y*z, camera.w*p.y + camera.z*p.z,
              camera.y*p.x + camera.x*z);
}
float skin(vec3 p) { return texture(volume, p).r; }
void main() {
  vec2 xy = (uv - .5) * frame.xy;
  vec3 eye = inverseView(vec3(xy, 0.)) + vec3(0., frame.z, 0.);
  vec3 ray = inverseView(vec3(0., 0., 1.));
  eye.x /= frame.w;
  ray.x /= frame.w;
  vec3 safeRay = mix(ray, vec3(.00001), lessThan(abs(ray), vec3(.00001)));
  vec3 lo = (vec3(-62., 0., -24.) - eye) / safeRay;
  vec3 hi = (vec3(62., 256., sectionZ) - eye) / safeRay;
  vec3 nearPlane = max(lo, hi), farPlane = min(lo, hi);
  float begin = min(nearPlane.x, min(nearPlane.y, nearPlane.z));
  float end = max(farPlane.x, max(farPlane.y, farPlane.z));
  if (begin <= end) { colour = vec4(0.); return; }
  vec3 stepSize = 1. / size;
  float stride = max(.55, (begin-end)/112.);
  vec4 sum = vec4(0.);
  bool surface = false;
  // Fade grazing rays by density without smoothing the internal channels.
  float peak = 0.;

  for (int i = 0; i < 113; ++i) {
    float depth = begin - (float(i)+.5)*stride;
    if (depth < end) break;
    vec3 pos = eye + ray * depth;
    vec3 p = (pos + vec3(64.,0.,24.)) / vec3(128.,256.,48.);
    vec4 d = texture(volume,p);
    peak = max(peak,d.r);
    if (d.r < .015) continue;
    if (!surface && d.r > .10) {
      surface = true;
      vec3 g = vec3(skin(p-vec3(stepSize.x,0,0))-skin(p+vec3(stepSize.x,0,0)),
                    skin(p-vec3(0,stepSize.y,0))-skin(p+vec3(0,stepSize.y,0)),
                    skin(p-vec3(0,0,stepSize.z))-skin(p+vec3(0,0,stepSize.z)));
      vec3 normal = normalize(g + .0001*ray);
      float rim = pow(1. - clamp(abs(dot(normal, normalize(ray))),0.,1.), 2.);
      float diffuse = .5 + .5*dot(normal, inverseView(normalize(vec3(-.7,-.6,.5))));
      float fill = max(dot(normal, inverseView(normalize(vec3(.8,.3,.4)))),0.);
      float gloss = pow(max(dot(normal, inverseView(normalize(vec3(-.35,-.28,1.)))),0.),22.);
      vec3 light = vec3(.012,.038,.063) + vec3(.085,.265,.31)*diffuse*diffuse
                 + vec3(.028,.068,.105)*fill + vec3(.16,.56,.57)*rim + vec3(.18)*gloss;
      if (length(g)<.04) light = vec3(.15,.33,.38);
      float opacity = mix(.76, .29, max(layers.x,layers.y));
      sum = vec4(light, mix(opacity, .85, rim));
    }
    float lungs = d.g * layers.x * (.15 + .56*smoothstep(.26,.72,d.g));
    float blood = d.b * layers.x * .52;
    float neural = d.a * layers.y * .54;
    float folds = .78+.22*sin(pos.x*2.2+sin(pos.y*1.1+pos.z*.7)*2.+pos.z*.91);
    vec3 emission = mix(vec3(.08,.62,.76),vec3(.7,1.,1.),smoothstep(.23,.7,d.g))*lungs + mix(vec3(.88,.09,.2),vec3(1.,.51,.32),d.b*d.b)*blood +
                    mix(vec3(.72,.53,1.)*folds,vec3(1.,.78,.32),step(23.,pos.y))*neural;
    float extinction = lungs+blood+neural+.007*d.r;
    float opacity = 1. - exp(-extinction*stride);
    sum.rgb += (1.-sum.a) * opacity * (emission + vec3(.0004,.001,.002)) / extinction;
    sum.a += (1.-sum.a)*opacity;
    if (sum.a>.995) break;
  }
  colour = sum * smoothstep(.10,.29,peak);
}`;

// Resolve fine contours from the original triangles. Keep the default
// framebuffer single-sampled for the density pass and for camera interaction.
function meshTarget(gl) {
	let target, samples;
	function release() {
		if (!target) return;
		gl.deleteFramebuffer(target.frame);
		gl.deleteRenderbuffer(target.colour);
		gl.deleteRenderbuffer(target.depth);
		target = null;
	}
	function prepare(w, h) {
		if (target && target.w === w && target.h === h) return true;
		release();
		if (samples === undefined) {
			const counts = (format) => gl.getInternalformatParameter(gl.RENDERBUFFER, format, gl.SAMPLES);
			const colour = counts(gl.RGBA8);
			const depth = counts(gl.DEPTH_COMPONENT24);
			samples = [4, 2].find(n => colour?.includes(n) && depth?.includes(n)) || 0;
		}
		if (!samples) return false;
		target = {
			w, h,
			frame: gl.createFramebuffer(),
			colour: gl.createRenderbuffer(),
			depth: gl.createRenderbuffer(),
		};
		if (target.frame && target.colour && target.depth) {
			gl.bindFramebuffer(gl.FRAMEBUFFER, target.frame);
			for (const [buffer, format, attachment] of [
				[target.colour, gl.RGBA8, gl.COLOR_ATTACHMENT0],
				[target.depth, gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT],
			]) {
				gl.bindRenderbuffer(gl.RENDERBUFFER, buffer);
				gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, format, w, h);
				gl.framebufferRenderbuffer(gl.FRAMEBUFFER, attachment, gl.RENDERBUFFER, buffer);
			}
			gl.bindRenderbuffer(gl.RENDERBUFFER, null);
			const status = gl.checkFramebufferStatus(gl.FRAMEBUFFER);
			gl.bindFramebuffer(gl.FRAMEBUFFER, null);
			if (status === gl.FRAMEBUFFER_COMPLETE && gl.getError() === gl.NO_ERROR) return true;
		}
		// Allocation is optional. Do not retry on every frame under memory pressure.
		gl.getError();
		release();
		samples = 0;
		return false;
	}
	function draw(render) {
		const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
		if (!prepare(w, h)) return render();
		gl.bindFramebuffer(gl.FRAMEBUFFER, target.frame);
		try {
			render();
			gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, null);
			gl.blitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.COLOR_BUFFER_BIT, gl.NEAREST);
		} finally {
			gl.bindFramebuffer(gl.FRAMEBUFFER, null);
		}
	}
	return { draw, release };
}

/** Allocate one density texture per mounted viewer and release all GPU objects on exit. */
function renderer(canvas) {
	const gl = canvas.getContext('webgl2', {
		antialias: false,
		depth: true,
		powerPreference: 'low-power',
	});
	if (!gl) throw new Error('WebGL 2 unavailable');
	const program = gl.createProgram();
	const field = gl.createTexture();
	const mesh = meshTarget(gl);
	function dispose() {
		gl.useProgram(null);
		mesh.release();
		gl.deleteTexture(field);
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
			throw new Error('Volume shader unavailable');
		gl.useProgram(program);
		gl.bindTexture(gl.TEXTURE_3D, field);
		gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
		gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
		for (const wrap of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) {
			gl.texParameteri(gl.TEXTURE_3D, wrap, gl.CLAMP_TO_EDGE);
		}
		gl.texImage3D(
			gl.TEXTURE_3D,
			0,
			gl.RGBA8,
			...dimensions,
			0,
			gl.RGBA,
			gl.UNSIGNED_BYTE,
			anatomy(),
		);
		if (gl.getError() !== gl.NO_ERROR) throw new Error('Volume upload unavailable');
		const uniform = (name) => gl.getUniformLocation(program, name);
		gl.uniform3fv(uniform('size'), dimensions);
		const camera = uniform('camera'),
			frame = uniform('frame');
		const layers = uniform('layers'),
			plane = uniform('sectionZ');
		return {
			dispose,
			mesh,
			draw(view, bounds, layer, section, margin) {
				gl.useProgram(program);
				gl.viewport(-margin, 0, canvas.width + 2 * margin, canvas.height);
				gl.uniform4fv(camera, view);
				gl.uniform4fv(frame, bounds);
				gl.uniform2f(
					layers,
					Number(layer === 'combined' || layer === 'circulation'),
					Number(layer === 'combined' || layer === 'neural'),
				);
				gl.uniform1f(plane, section);
				gl.drawArrays(gl.TRIANGLES, 0, 3);
			},
		};
	} catch (error) {
		dispose();
		throw error;
	}
}

// The same orthographic camera is inverted in the ray marcher. Screen-space paths
// describe device routing outside the body, never a putative biological tract.
function project(point, camera, frame, width, height) {
	const [c, s, t, u] = camera;
	const [w, h, centre, scale] = frame;
	const [ox, oy, oz] = frame[4] || [0, 0, 0];
	const x = point[0] - ox,
		y = point[1] - oy,
		z = point[2] - oz;
	const depth = c * z - s * x * scale;
	return [
		(0.5 + (c * x * scale + s * z) / w) * width,
		(0.5 + (u * (y - centre) - t * depth) / h) * height,
		t * (y - centre) + u * depth,
	];
}

const lungDepth = -1;
const nerveStart = -7;

function animatedSection(layer, cut) {
	// The nerve signal starts at zero opacity. The lungs glow even at rest.
	if (layer === 'skin') return false;
	return layer === 'circulation' ? cut >= lungDepth : cut > nerveStart;
}

// Reuse the volume between camera changes. Project the moving sources against the
// same camera and section plane without marching another ray for every pulse.
function drawPhysiology(ctx, projectPoint, density, time, bpm, section, pixels, pulse) {
	if (density === 'skin') return;
	const breath = 0.5 - 0.5 * Math.cos((time * 2 * Math.PI * bpm) / 60);
	const beat = Math.max(0, Math.sin(pulse * 2 * Math.PI)) ** 8;
	function glow(point, radius, colour, opacity) {
		if (point[2] > section) return;
		const [x, y] = projectPoint(point);
		const r = radius * pixels;
		const gradient = ctx.createRadialGradient(x, y, 0, x, y, r);
		gradient.addColorStop(0, colour);
		gradient.addColorStop(1, colour + '00');
		ctx.fillStyle = gradient;
		ctx.globalAlpha = opacity;
		ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
	}
	ctx.save();
	ctx.globalCompositeOperation = 'lighter';
	if (density !== 'neural') {
		glow([6, 64, 7], 9 + 4 * beat, '#ff344d', 0.35 + 0.55 * beat);
		for (const side of [-1, 1]) {
			glow([side * 12, 65 + breath * 3, lungDepth], 12 + 4 * breath, '#2bdee6', 0.09 + 0.33 * breath);
			const f = pulse % 1;
			const y = 70 + f * 170;
			const x = Math.min(15, Math.max(0, y - 103) * 0.57);
			glow([side * x, y, 2], 3, '#ff6574', 0.8 * Math.sin(f * Math.PI));
		}
	}
	if (density !== 'circulation') {
		for (const side of [-1, 1]) {
			const phase = time * 2 + side;
			glow([5 * side, 13, 2], 9, '#9774ff', 0.28 + 0.17 * Math.sin(phase));
			const f = (time * 0.6) % 1;
			glow(
				[side * (2 + 5 * f), 21 + f * 48, nerveStart + 12 * f],
				2.8,
				'#ffcf67',
				0.9 * Math.sin(f * Math.PI),
			);
		}
	}
	ctx.restore();
}

// Layout is stable across animation frames. A cut or resize can change the
// available width even while the site and its caption stay the same.
const stripLabels = new WeakMap();
function stripLines(ctx, site, width) {
	const saved = stripLabels.get(site);
	if (saved?.width === width && saved.label === site.label) return saved;
	let lines = [site.label];
	let widest = ctx.measureText(site.label).width;
	if (widest > width) {
		for (const match of site.label.matchAll(/ /g)) {
			const first = site.label.slice(0, match.index);
			const second = site.label.slice(match.index + 1);
			const span = Math.max(ctx.measureText(first).width, ctx.measureText(second).width);
			if (span < widest) {
				lines = [first, second];
				widest = span;
			}
		}
	}
	const layout = { label: site.label, width, lines, widest };
	stripLabels.set(site, layout);
	return layout;
}

function projectedSites(ctx, sites, locate, width, height, anchor, cut, behind) {
	const points = [],
		outside = [];
	for (const site of sites) {
		const point = anchor(site.id);
		if (point && point[2] <= cut) {
			const [x, y, depth] = locate(point);
			if (x >= 10 && x <= width - 10 && y >= 10 && y <= height - 10) {
				points.push({ x, y, depth, site, covered: behind?.(point) });
				continue;
			}
		}
		if (site.route) outside.push(site);
	}
	if (!outside.length) return points;
	// Reserve the top for off-screen route endpoints. Move overlapping route
	// markers into the same strip so the caption cannot obscure a connection.
	for (let i = points.length - 1; i >= 0; i--) {
		if (points[i].y < 52) {
			const [point] = points.splice(i, 1);
			if (point.site.route) outside.push(point.site);
		}
	}
	ctx.save();
	ctx.font = '600 12px system-ui';
	ctx.textAlign = 'center';
	ctx.textBaseline = 'middle';
	outside.forEach((site, index) => {
		const cell = width / outside.length;
		const x = cell * (index + 0.5);
		ctx.fillStyle = '#0a1826ed';
		const caption = { left: x - cell / 2 + 2, top: 4, width: cell - 4, height: 27 };
		ctx.fillRect(caption.left, caption.top, caption.width, caption.height);
		ctx.fillStyle = site.refused ? '#ff7989' : site.output ? '#ffbd74' : '#8eeafa';
		const { lines } = stripLines(ctx, site, cell - 10);
		if (lines.length === 1) ctx.fillText(lines[0], x, 18, cell - 10);
		else {
			ctx.fillText(lines[0], x, 11, cell - 10);
			ctx.fillText(lines[1], x, 24, cell - 10);
		}
		points.push({ x, y: 39, depth: 0, site, caption, outside: true });
	});
	ctx.restore();
	return points;
}

// Keep selected and routed markers on their landmarks. Fan out crowded neighbours
// with leader lines, moving their hit targets to the same visible positions.
function separateMarkers(ctx, points, selected, width, height) {
	const placed = [];
	const rank = (p) => (p.site.id === selected ? 2 : Number(p.site.route));
	points.sort(
		(a, b) => rank(b) - rank(a) || Number(!!a.covered) - Number(!!b.covered) || b.depth - a.depth,
	);
	ctx.lineWidth = 1;
	ctx.strokeStyle = '#b4dcf998';
	for (const point of points) {
		const { x, y } = point;
		for (let i = 0; i < 96; i++) {
			const radius = 5 * Math.sqrt(i);
			const px = x + radius * Math.cos(i * 2.4);
			const py = y + radius * Math.sin(i * 2.4);
			if (px < 9 || py < 9 || px > width - 9 || py > height - 9) continue;
			if (placed.some((p) => (px - p.x) ** 2 + (py - p.y) ** 2 < 18 ** 2)) continue;
			if (i) {
				ctx.beginPath();
				ctx.moveTo(x, y);
				ctx.lineTo(px, py);
				ctx.stroke();
				point.x = px;
				point.y = py;
			}
			break;
		}
		placed.push(point);
	}
	points.reverse();
}

// Annotate the selected site only when there is clear space on the same
// side. A leader ends at the marker and never replaces the sensor hit area.
function selectedLabel(ctx, points, id, width, height) {
	if (width < 510) return;
	const point = points.find(p => p.site.id === id);
	if (!point) return;
	const { x, y, site, covered } = point;
	const right = x >= width / 2;
	const sign = right ? 1 : -1;
	const edge = right ? width - 20 : 20;
	const baseline = Math.min(height - 29, Math.max(32, y));
	ctx.save();
	ctx.font = '600 14px system-ui';
	const span = Math.max(124, ctx.measureText(site.label).width + 8);
	const end = edge - sign * span;
	const crowded = points.some(p => p !== point &&
		Math.abs(p.y - baseline) < 36 && (p.x - end) * sign > -18);
	if (!crowded && (end - x) * sign > 36) {
		ctx.strokeStyle = ctx.fillStyle = site.refused ? '#ff7989' : site.output ? '#ffbd74' : '#8eeafa';
		ctx.lineWidth = 1;
		ctx.beginPath();
		ctx.moveTo(x + sign * 11, y);
		ctx.lineTo(end - sign * 12, baseline);
		ctx.lineTo(edge, baseline);
		ctx.stroke();
		ctx.textAlign = right ? 'right' : 'left';
		ctx.textBaseline = 'bottom';
		ctx.fillText(site.label, edge, baseline - 5);
		ctx.font = '12px monospace';
		ctx.fillStyle = '#b5ccd2';
		ctx.textBaseline = 'top';
		ctx.fillText(covered ? "Sotto la pelle" : site.output ? "Uscita" : "Ingresso", edge, baseline + 6);
	}
	ctx.restore();
}

// Keep names clear of sensor hit targets and of the depth-cut strip.
// Moving a row below a nearby marker keeps a stationary caption legible.
function compactRoutes(ctx, visible, points, width, height, top, blocked) {
	const span = Math.min(146, Math.floor(width * 0.26));
	const ordered = points.filter(p => p.x >= width - span - 23).sort(routeOrder);
	const bottom = height - 6;
	let next = top;
	ctx.save();
	ctx.textAlign = 'left';
	for (const [index, { site, x, y, covered }] of visible.entries()) {
		ctx.font = '600 12px system-ui';
		const { lines, widest } = stripLines(ctx, site, span);
		const role = site.output ? (blocked ? "USCITA BLOCCATA" : "USCITA") : "INGRESSO";
		const headings = covered ? [role, "SOTTO LA PELLE"] : [role];
		const headingWidth = Math.max(...headings.map(text => text.length * 7));
		const left = width - Math.min(span, Math.max(headingWidth, Math.ceil(widest))) - 7;
		if (left - x < 18) continue;
		const size = (headings.length + lines.length) * 14;
		const limit = bottom - size - (visible.length - index - 1) * 54;
		let row = Math.min(limit, Math.max(next, y - size / 2));
		for (const p of ordered) {
			if (p.x < left - 16 || p.y < row - 12) continue;
			if (p.y > row + size + 12) break;
			row = p.y + 13;
		}
		if (row < next || row > limit) continue;
		next = row + size + 12;
		// Only a painted name can be tapped. Points are rebuilt on every frame.
		visible[index].caption = { left, top: row, width: width - 7 - left, height: size };
		const colour = blocked || site.refused ? '#ff929d' : site.output ? '#ffbd74' : '#79e9ff';
		ctx.strokeStyle = colour;
		ctx.globalAlpha = 0.7;
		ctx.lineWidth = 1;
		ctx.beginPath();
		ctx.moveTo(x + 10, y);
		ctx.lineTo(left - 6, row + size / 2);
		ctx.stroke();
		ctx.globalAlpha = 1;
		ctx.strokeStyle = '#05121eee';
		ctx.lineWidth = 3;
		for (const [i, text] of [...headings, ...lines].entries()) {
			const heading = i < headings.length;
			ctx.font = heading ? 'bold 11px monospace' : '600 12px system-ui';
			ctx.fillStyle = heading ? colour : '#e4f3fa';
			const baseline = row + 7 + i * 14;
			ctx.strokeText(text, left, baseline, span);
			ctx.fillText(text, left, baseline, span);
		}
	}
	ctx.restore();
}

// Label only on-screen landmarks with room for a separate annotation column.
// Keep the height order of the sensors and reserve space for the off-screen strip.
function routeLabels(ctx, route, points, width, height, blocked) {
	const visible = route.filter(p => !p.outside);
	const clipped = visible.length !== route.length;
	if (width < 640) {
		compactRoutes(ctx, visible, points, width, height, clipped ? 56 : 8, blocked);
		return;
	}
	const top = clipped ? 78 : 30;
	const gap = 50;
	if (!visible.length || height < top + gap * (visible.length - 1) + 26) return;
	ctx.save();
	ctx.textAlign = 'left';
	ctx.font = '600 14px system-ui';
	const span = Math.max(150, ...visible.map(p => ctx.measureText(p.site.label).width));
	const left = Math.min(width - span - 22, width / 2 + Math.max(135, height * 0.39));
	let next = top;
	visible.forEach(({ site, x, y, covered }, i) => {
		const last = height - 26 - gap * (visible.length - i - 1);
		const row = Math.min(last, Math.max(next, y));
		next = row + gap;
		if (left - x < 58 || points.some(p => p.x > left - 24 && Math.abs(p.y - row) < 31)) return;
		visible[i].caption = { left, top: row - 18, width: span, height: 36 };
		const colour = blocked || site.refused ? '#ff929d' : site.output ? '#ffbd74' : '#79e9ff';
		ctx.strokeStyle = colour;
		ctx.lineWidth = 1;
		ctx.globalAlpha = 0.6;
		ctx.beginPath();
		ctx.moveTo(x + 11, y);
		ctx.lineTo(left - 30, row);
		ctx.lineTo(left - 10, row);
		ctx.stroke();
		ctx.globalAlpha = 1;
		ctx.fillStyle = colour;
		ctx.font = 'bold 11px monospace';
		const role = site.output ? (blocked ? "USCITA BLOCCATA" : "USCITA") : "INGRESSO";
		ctx.fillText(role + (covered ? " · SOTTO LA PELLE" : ''), left, row - 9, span);
		ctx.fillStyle = '#e4f3fa';
		ctx.font = '600 14px system-ui';
		ctx.fillText(site.label, left, row + 9);
	});
	ctx.restore();
}

function controllerRow(points, height, wide, cx, half, box) {
	// Stay on the same side through rotation. Search nearby rows if a
	// projected marker would disappear under the controller.
	const base = Math.round(height * (wide ? 0.54 : 0.69));
	for (let i = 0; i < 24; i++) {
		const row = base + Math.ceil(i / 2) * (i % 2 ? 18 : -18);
		if (row < box + 54 || row > height - box - 8) continue;
		if (points.some(p => Math.abs(p.x - cx) < half + 12 && Math.abs(p.y - row) < box + 12)) continue;
		return row;
	}
	return base;
}

// Marker paint order changes with selection. Assign controller ports in
// screen order, including the row of endpoints above a depth cut.
function routeOrder(a, b) {
	return a.y - b.y || a.x - b.x;
}

// Remove the overlay beneath dimmed markers in one pass. A bright
// feedback path must not turn an unrelated sensor into an endpoint.
// Anatomy lives on the separate WebGL canvas and remains visible.
function clearMarkerDiscs(ctx, points, selected) {
	ctx.save();
	ctx.globalCompositeOperation = 'destination-out';
	ctx.fillStyle = '#000';
	ctx.beginPath();
	for (const { x, y, site } of points) {
		if (site.route || site.id === selected) continue;
		ctx.moveTo(x + 7, y);
		ctx.arc(x, y, 7, 0, 2 * Math.PI);
	}
	ctx.fill();
	ctx.restore();
}

// When only one endpoint remains on the body, fan its neighbours
// out to either side. Assign ports after laying out the text labels.
function feedbackLayout(route, wide, width) {
	const clipped = route.filter(p => p.outside).length;
	const fan = clipped === 2 && route.length === 3;
	if (fan) route.sort((a, b) => a.x - b.x);
	if (!wide) return (x, ax, lane) => fan && lane === 1 ? (x + ax) / 2 : ax;
	// The cut row is already ordered. For on-body routes, align the
	// bends with the controller ports so rotation cannot drag one
	// curve through another. Never bend past the sensor or the port.
	if (clipped === route.length) return (x, ax) => (x + ax) / 2;
	return (x, ax, lane) => {
		const mid = (x + ax) / 2;
		return x <= ax ? mid : Math.min(x, Math.max(ax, (width / 2 + ax) / 2 + lane * 15));
	};
}

// The cubic parameter is not proportional to screen distance. Keep one
// cumulative length table per active lane and reuse it until the curve moves.
function laneTravel() {
	const steps = 48;
	const lengths = new Float64Array(steps + 1);
	let fromX, fromY, control, toX, toY;
	return (position, fraction, x, y, bend, ax, port) => {
		if (x !== fromX || y !== fromY || bend !== control || ax !== toX || port !== toY) {
			fromX = x;
			fromY = y;
			control = bend;
			toX = ax;
			toY = port;
			let lastX = x, lastY = y;
			for (let i = 1; i <= steps; i++) {
				const [px, py] = position(i / steps);
				lengths[i] = lengths[i - 1] + Math.hypot(px - lastX, py - lastY);
				lastX = px;
				lastY = py;
			}
		}
		const target = fraction * lengths[steps];
		let low = 0, high = steps;
		while (high - low > 1) {
			const mid = (low + high) >> 1;
			if (lengths[mid] < target) low = mid;
			else high = mid;
		}
		const span = lengths[high] - lengths[low];
		const part = span ? (target - lengths[low]) / span : 0;
		return position((low + part) / steps);
	};
}

function drawPaths(ctx, points, state, seconds, width, height, probing, lanes) {
	const gate = state.blocked;
	const input = '#63ebff',
		output = '#ffb15d',
		stop = '#ff7989';

	ctx.lineJoin = 'round';
	ctx.font = 'bold 11px monospace';
	ctx.textAlign = 'center';
	ctx.textBaseline = 'middle';
	if (state.controller) {
		const route = points.filter(p => p.site.route).sort(routeOrder);
		const wide = width >= 560;
		const half = wide ? 66 : 46;
		const box = wide ? 30 : 19;
		const cx = Math.max(half + 10, width / 2 - Math.max(220, height * 0.49));
		const cy = controllerRow(points, height, wide, cx, half, box);
		if (!probing) routeLabels(ctx, route, points, width, height, gate);
		const curve = feedbackLayout(route, wide, width);
		const arrows = [];
		for (const [index, { x, y, site }] of route.entries()) {
			const measure = !site.output;
			const active = !gate && state.phase === (measure ? 0 : 2);
			const colour = gate ? stop : measure ? input : output;
			const lane = index - (route.length - 1) / 2;
			const ax = wide ? cx + half : cx + lane * 22;
			const port = wide ? cy + lane * 15 : cy - box;
			const bend = curve(x, ax, lane);
			ctx.beginPath();
			ctx.moveTo(x, y);
			ctx.bezierCurveTo(bend, y, bend, port, ax, port);
			ctx.lineWidth = 5;
			ctx.strokeStyle = '#07101be0';
			ctx.stroke();
			ctx.setLineDash(active ? [] : [4, 5]);
			ctx.strokeStyle = colour;
			ctx.lineWidth = active ? 2.5 : 1.3;
			ctx.stroke();
			ctx.setLineDash([]);
			// Use the same cubic for drawing, motion and arrow placement.
			const position = a => {
				const b = 1 - a;
				return [
					x * b * b * b + 3 * b * a * bend + ax * a * a * a,
					y + (port - y) * a * a * (3 - 2 * a),
				];
			};
			if (!gate) for (const a of [0.38, 0.55, 0.24, 0.7]) {
				const [px, py] = position(a);
				if (Math.abs(px - cx) < half + 10 && Math.abs(py - cy) < box + 10) continue;
				if (points.some(p => Math.hypot(p.x - px, p.y - py) < 18)) continue;
				if (arrows.some(p => Math.hypot(p.x - px, p.y - py) < 18)) continue;
				arrows.push({ x: px, y: py });
				const b = 1 - a;
				const dx = (bend - x) * b * b + (ax - bend) * a * a;
				const dy = 2 * (port - y) * a * b;
				ctx.save();
				ctx.translate(px, py);
				ctx.rotate(Math.atan2(dy, dx) + (measure ? 0 : Math.PI));
				ctx.beginPath();
				ctx.moveTo(7, 0);
				ctx.lineTo(-5, 5);
				ctx.lineTo(-3, 0);
				ctx.lineTo(-5, -5);
				ctx.closePath();
				ctx.fillStyle = colour;
				ctx.strokeStyle = '#07101b';
				ctx.lineWidth = 2;
				ctx.stroke();
				ctx.fill();
				ctx.restore();
				break;
			}
			if (active && state.playing && !state.reduced) {
				const progress = seconds % 1;
				if (!lanes[index]) lanes[index] = laneTravel();
				const fraction = measure ? progress : 1 - progress;
				const [px, py] = lanes[index](position, fraction, x, y, bend, ax, port);
				ctx.beginPath();
				ctx.arc(px, py, 4, 0, Math.PI * 2);
				ctx.fillStyle = '#fff';
				ctx.fill();
			}
		}
		clearMarkerDiscs(ctx, points, state.selected);
		const accent = gate ? stop : '#afccff';
		ctx.fillStyle = '#0a1923';
		ctx.fillRect(cx - half, cy - box, half * 2, box * 2);
		ctx.strokeStyle = state.phase === 1 || gate ? accent : '#507385';
		ctx.lineWidth = state.phase === 1 ? 2 : 1;
		ctx.strokeRect(cx - half, cy - box, half * 2, box * 2);
		ctx.fillStyle = accent;
		if (wide) ctx.fillText(gate ? "USCITA BLOCCATA" : "CONTROLLO", cx, cy - 10);
		ctx.font = wide ? '600 14px system-ui' : 'bold 11px monospace';
		ctx.fillStyle = gate ? stop : '#e4f3fa';
		ctx.fillText(gate && !wide ? "BLOCCATO" : state.controller, cx, cy + (wide ? 10 : 0), half * 2 - 8);
	}
	for (const { x, y, site, depth, covered } of points) {
		const colour = site.refused ? stop : site.output ? output : input;
		const selected = site.id === state.selected;
		const focus = selected || site.route;
		ctx.globalAlpha = focus ? 1 : state.controller ? 0.3 : (covered ?? depth < 0) ? 0.52 : 0.91;
		ctx.strokeStyle = colour;
		ctx.lineWidth = focus ? 2 : 1.2;
		ctx.fillStyle = '#091823';
		ctx.beginPath();
		ctx.arc(x, y, focus ? 8 : 5, 0, Math.PI * 2);
		ctx.fill();
		if (covered) ctx.setLineDash([3, 3]);
		ctx.stroke();
		if (covered) ctx.setLineDash([]);
		ctx.fillStyle = colour;
		ctx.beginPath();
		if (site.output) {
			ctx.moveTo(x - 4, y);
			ctx.lineTo(x, y - 4);
			ctx.lineTo(x + 4, y);
			ctx.lineTo(x, y + 4);
		} else ctx.arc(x, y, 2.4, 0, Math.PI * 2);
		ctx.fill();
		// Keep the role glyph and the dashed behind-skin outline visible.
		if (selected && state.controller) {
			ctx.strokeStyle = '#ffffff';
			ctx.lineWidth = 1.5;
			ctx.beginPath();
			ctx.arc(x, y, 5.5, 0, Math.PI * 2);
			ctx.stroke();
		}
	}
	ctx.globalAlpha = 1;
}

function control(parent, tag, label, options) {
	const node = document.createElement(tag);
	node.setAttribute('aria-label', label);
	if (tag === 'select') {
		for (const [key, text] of options) node.add(new Option(text, key));
	} else {
		node.type = 'button';
		node.textContent = label;
	}
	parent.appendChild(node);
	return node;
}

/** Pixels per CSS pixel of a settled frame, or of the atlas while it moves. */
function frameScale(atlas, moving, branches, area) {
	if (atlas && moving) return Math.min(devicePixelRatio, Math.sqrt(290000 / area));
	const density = Math.max(branches ? 2 : 1.25, devicePixelRatio);
	return Math.min(density, Math.sqrt((atlas ? 980000 : 680000) / area));
}

/** Bound all yaw angles, including views centred on a displaced landmark. */
function yawRadius(atlas, bounds) {
	return atlas
		? atlas.radius + Math.hypot(bounds[4][0], bounds[4][2])
		: Math.hypot(62 * bounds[3], 24);
}

/**
 * Mount a local, demand-driven volume. The host owns selection and admission state.
 * Links and controls can share public meshes for the lifetime of this view.
 */
export function mountVolume(root, select, fallback, cache = new Map()) {
	const panel = document.createElement('div');
	panel.className = 'sensory-volume';
	const toolbar = document.createElement('div');
	const layer = control(toolbar, 'select', "Livelli del modello volumetrico", [
		['combined', "Tutti i livelli"],
		['circulation', "Cuore e polmoni"],
		['neural', "Nervi"],
		['skin', "Superficie"],
	]);
	const framing = control(toolbar, 'select', "Inquadratura del volume", [
		['full', "Corpo intero"],
		['torso', "Parte superiore del corpo"],
		['head', "Testa"],
		['chest', "Dettaglio del torace"],
	]);
	const reset = control(toolbar, 'button', "Ripristina vista");
	const turn = control(toolbar, 'button', "Ruota di 180°");
	turn.title = "Mostra il lato opposto mantenendo la sezione e lo zoom";
	const bodyAtlas = control(toolbar, 'button', "Atlante del corpo");
	bodyAtlas.setAttribute('aria-pressed', 'false');
	const switchAtlas = control(toolbar, 'button', "Atlante del torace");
	switchAtlas.setAttribute('aria-pressed', 'false');
	const reference = control(toolbar, 'select', "Modello anatomico di riferimento", [
		['', "Scegli il riferimento…"],
		['bp3d', "Modello maschile · BodyParts3D"],
		['female', "Modello femminile · Human Reference Atlas"],
		['male', "Modello maschile · Human Reference Atlas"],
	]);
	reference.options[0].disabled = true;
	const scanOption = new Option("La mia scansione", 'scan');
	scanOption.disabled = true;
	reference.add(scanOption);
	const scans = document.createElement('div');
	scans.className = 'scan-tools';
	scans.setAttribute('role', 'group');
	scans.setAttribute('aria-label', "Strumenti locali per le scansioni");
	const pose = control(scans, 'select', "Orientamento della prossima scansione", [
		['y', "Scansione · Y in alto / +Z in avanti"],
		['back', "Scansione · Y in alto / −Z in avanti"],
		['z', "Scansione · Z in alto / −Y in avanti"],
		['zy', "Scansione · Z in alto / +Y in avanti"],
		['down', "Scansione · Y in basso / +Z in avanti"],
	]);
	const scanButton = control(scans, 'button', "Apri scansione corporea");
	const review = control(scans, 'button', "Esamina le superfici da TC");
	review.title = "Apri una mappa locale delle superfici in una scheda separata. La scansione resta qui.";
	review.onclick = () => {
		window.open("/it/human-holonomic-atlas/review.html", '_blank', 'noopener,noreferrer');
	};
	const file = document.createElement('input');
	file.type = 'file';
	file.accept = '.obj';
	file.hidden = true;
	file.setAttribute('aria-label', "Scansione corporea in formato OBJ");
	scans.append(file);
	const instructions =
		"OBJ con mesh triangolare · corpo o regione allineata · mm, cm o m · scegli prima l’orientamento · braccia abbassate · massimo 24 MiB · resta in locale";
	scanButton.title = instructions;
	scanButton.onclick = () => {
		status.hidden = false;
		status.textContent = instructions;
		file.click();
	};
	file.onchange = () => {
		const chosen = file.files[0];
		file.value = '';
		if (chosen) openAtlas(true, 'scan', chosen);
	};
	reference.title = "Scegli un riferimento per l’intero corpo. L’atlante del torace utilizza BodyParts3D.";
	const pair = new Map();
	const placements = new Map();
	const compare = control(toolbar, 'button', "Confronta il riferimento");
	compare.hidden = true;
	const sections = control(toolbar, 'button', "Apri sezione di riferimento");
	sections.hidden = true;
	sections.title = "Sezione più vicina al punto di riferimento originale · esclusi gli adattamenti locali";
	sections.onclick = () => {
		const height = atlas?.sectionHeight(siteList.value);
		if (!Number.isInteger(height) || height < 0) return;
		window.open(
			"/it/human-holonomic-atlas/body.html#hra1/" + atlas.reference + '/' + height,
			'_blank',
			'noopener,noreferrer',
		);
	};
	function releasePair() {
		for (const resource of pair.values()) resource.dispose();
		pair.clear();
		sections.hidden = compare.hidden = true;
	}
	const status = document.createElement('p');
	status.setAttribute('role', 'status');
	status.hidden = true;
	let atlas = null;
	const scene = document.createElement('div');
	scene.className = 'volume-scene';
	const canvas = document.createElement('canvas');
	const overlay = document.createElement('canvas');
	overlay.tabIndex = 0;
	overlay.setAttribute('role', 'group');
	overlay.setAttribute(
		'aria-label',
		"Ruota il modello anatomico trascinandolo o con i tasti freccia. Il tasto Home ripristina la vista.",
	);
	// Resize the projection and its CSS box in the same frame, even
	// under a page-wide reduced-motion transition rule.
	canvas.style.transitionProperty = 'none';
	canvas.setAttribute('aria-hidden', 'true');
	scene.append(canvas, overlay);
	const tools = document.createElement('div');
	const siteList = control(tools, 'select', "Esamina una sede sensoriale", []);
	const section = document.createElement('input');
	section.type = 'range';
	section.min = '-18';
	section.max = '24';
	section.value = '24';
	section.setAttribute('aria-label', "Profondità del taglio dalla parte anteriore");
	const label = document.createElement('label');
	label.append("Sezione", section);
	tools.appendChild(label);
	const readout = document.createElement('p');
	readout.hidden = true;
	readout.setAttribute('aria-live', 'polite');
	const timing = document.createElement('p');
	timing.hidden = true;
	const note = document.createElement('p');
	note.textContent = "Volume illustrativo · Trascina o usa le frecce per ruotare · ● Ingresso   ◆ Uscita";
	const views = document.createElement('div');
	views.className = 'camera-bar';
	views.setAttribute('role', 'group');
	views.setAttribute('aria-label', "Vista anatomica della telecamera");
	const angles = document.createElement('span');
	angles.className = 'camera-angles';
	// The camera looks from positive Z. X increases toward anatomical left.
	let lastAngle, lastTilt;
	const presets = ["Da davanti", "Destra", "Da dietro", "Sinistra"].map((name, i) => {
		const button = control(views, 'button', name);
		button.setAttribute('aria-label', name + " · vista della telecamera");
		button.onclick = () => {
			atlas?.cancelPick();
			angle = i * Math.PI / 2;
			tilt = 0;
			refresh();
		};
		return button;
	});
	views.append(angles);
	panel.append(toolbar, status, views, scene, tools, readout, timing, note, scans);
	// Move the live canvases together. A second WebGL context would duplicate
	// geometry and lose the current camera, cut, probe and personal placements.
	const stage = document.createElement('dialog');
	stage.className = 'volume-stage';
	stage.setAttribute('aria-label', "Vista anatomica estesa");
	const expand = control(toolbar, 'button', "Espandi vista 3D");
	expand.setAttribute('aria-haspopup', 'dialog');
	expand.hidden = typeof stage.showModal !== 'function';
	const heading = document.createElement('div');
	heading.className = 'volume-heading';
	const caption = document.createElement('strong');
	const identity = document.createElement('div');
	identity.className = 'volume-identity';
	identity.append(caption);
	heading.append(identity);
	const exit = control(heading, 'button', "Chiudi vista");
	const footer = document.createElement('div');
	footer.className = 'volume-controls';
	stage.append(heading, footer);
	const flow = document.createElement('section');
	flow.className = 'volume-flow';
	flow.setAttribute('aria-label', "Esempio di percorso di retroazione");
	footer.append(flow);
	const phases = ["Misura il segnale", "Decidi", "Agisci"].map((name, index) => {
		const button = document.createElement('button');
		button.type = 'button';
		const title = document.createElement('strong');
		title.textContent = name;
		const detail = document.createElement('span');
		button.append(title, detail);
		button.onclick = () => {
			if (stage.open && !flow.hidden && !model.blocked) model.onPhase(index);
		};
		flow.append(button);
		return { button, detail };
	});
	function syncFlow() {
		flow.hidden = !stage.open || !model?.controller || !model.onPhase || atlas?.regional === true;
		if (flow.hidden) return;
		const labels = model.phases.slice();
		if (model.blocked) labels[2] = "Uscita bloccata";
		phases.forEach(({ button, detail }, index) => {
			if (detail.textContent !== labels[index]) detail.textContent = labels[index];
			button.disabled = model.blocked;
			button.setAttribute('aria-pressed', String(model.phase === index));
		});
	}
	panel.append(stage);
	const slots = new Map();
	function moveIntoStage(node, target) {
		const slot = document.createComment('inline volume');
		node.before(slot);
		slots.set(node, slot);
		target.append(node);
	}
	function restoreView() {
		for (const [node, slot] of slots) slot.replaceWith(node);
		slots.clear();
		if (stage.open) stage.close();
	}
	expand.onclick = () => {
		caption.textContent = !atlas
			? "Volume illustrativo"
			: atlas.whole ? reference.selectedOptions[0].text : "Atlante del torace";
		stage.showModal();
		syncFlow();
		moveIntoStage(views, heading);
		moveIntoStage(angles, identity);
		if (atlas) moveIntoStage(atlas.magnification, tools);
		moveIntoStage(scene, stage);
		stage.append(footer);
		footer.scrollTop = 0;
		for (const node of panel.querySelectorAll(':scope > .atlas-depth, :scope > .atlas-isolate'))
			moveIntoStage(node, footer);
		moveIntoStage(tools, footer);
		overlay.focus({ preventScroll: true });
	};
	exit.onclick = restoreView;
	stage.oncancel = (event) => {
		event.preventDefault();
		restoreView();
	};
	const ctx = overlay.getContext('2d');
	if (!ctx) throw new Error('Overlay unavailable');
	const gpu = renderer(canvas);
	root.appendChild(panel);
	let angle = 0,
		tilt = 0,
		frameId = 0,
		last = -Infinity;
	let width = 0,
		height = 0,
		visible = false,
		disposed = false;
	let model,
		drag,
		points = [],
		dirty = true,
		signature = '',
		motionFrame = null,
		limited = false,
		refineAt = 0,
		settle = 0;
	function schedule() {
		if (!disposed && model && (visible || dirty) && !document.hidden && !frameId) {
			frameId = requestAnimationFrame(paint);
		}
	}
	function refresh() {
		dirty = true;
		schedule();
	}
	function resize() {
		width = scene.clientWidth;
		height = scene.clientHeight;
		const scale = Math.min(devicePixelRatio, 2);
		signature = '';
		overlay.width = Math.round(width * scale);
		overlay.height = Math.round(height * scale);
		ctx.setTransform(scale, 0, 0, scale, 0, 0);
		refresh();
	}
	function orientation() {
		return [Math.cos(angle), Math.sin(angle), Math.sin(tilt), Math.cos(tilt)];
	}
	function sectionPlane(level) {
		// Preserve the anterior scale while reaching the back of both HRA skins.
		if (atlas?.reference === 'scan') return level * (level > 0 ? 1.4 : 1.9);
		return atlas && level > 0 ? level * (atlas.whole ? 0.75 : 0.6) : level;
	}
	function updatePoseControls() {
		if (angle !== lastAngle || tilt !== lastTilt) {
			lastAngle = angle;
			lastTilt = tilt;
			const yaw = ((Math.round(angle * 180 / Math.PI) % 360) + 360) % 360;
			const pitch = Math.round(tilt * 180 / Math.PI);
			const poseText = "Imbardata " + yaw + "° · Inclinazione " + pitch + '°';
			if (angles.textContent !== poseText) angles.textContent = poseText;
			for (const [i, button] of presets.entries()) {
				const pressed = String(tilt === 0 && Math.cos(angle - i * Math.PI / 2) > 1 - 1e-10);
				if (button.getAttribute('aria-pressed') !== pressed) button.setAttribute('aria-pressed', pressed);
			}
		}
	}

	function updateSectionReadout(level, cut, selected, clipped, behind) {
		const obscured = selected && !clipped && behind?.(selected);
		const plane =
			section.value === section.max
				? "Vista completa"
				: atlas
					? 'Z ' + Number(cut.toFixed(2)) + ' cm'
					: "Livello di sezione " + level;
		const description =
			plane +
			(clipped ? " · Sede selezionata fuori dalla sezione" : obscured ? " · Sede selezionata sotto la pelle" : '');
		if (section.getAttribute('aria-valuetext') !== description) {
			section.setAttribute('aria-valuetext', description);
			readout.textContent = description;
			readout.hidden = section.value === section.max && !obscured;
		}
	}

	const lanes = [];
	function drawSites(locate, anchor, cut, behind, time) {
		points = projectedSites(
			ctx,
			model.sites,
			locate,
			width,
			height,
			anchor,
			cut,
			behind,
		);
		separateMarkers(ctx, points, model.selected, width, height);
		drawPaths(ctx, points, model, time, width, height, atlas?.probing(), lanes);
		if (!model.controller && !atlas?.probing())
			selectedLabel(ctx, points, model.selected, width, height);
	}

	function paint(now) {
		frameId = 0;
		if ((!visible && !dirty) || !width || !height || disposed || document.hidden) return;
		if (!dirty && now - last < 32) {
			schedule();
			return;
		}
		// A delayed animation frame can arrive after the idle deadline.
		// Draw the pending pose at motion resolution before allowing refinement.
		if (visible && refineAt) {
			settle = setTimeout(refine, Math.max(0, refineAt - performance.now()));
			refineAt = 0;
		}
		const time = model.reduced ? 0 : now / 1000;
		const [span, centre] = { full: [272, 128], torso: [164, 78], head: [63, 24], chest: [59, 63] }[
			framing.value
		];
		const regularHeight = Math.max(
			span,
			((framing.value === 'head' || framing.value === 'chest' ? 62 : 130) * height) / width,
		);
		const bounds = atlas
			? atlas.bounds(width, height, model.selected)
			: [(regularHeight * width) / height, regularHeight, centre, model.scale];
		const h = bounds[1];
		const camera = orientation();
		updatePoseControls();
		const level = Number(section.value);
		const cut = sectionPlane(level);
		const anchor = atlas?.anchor || landmark;
		// A structure frame has no body surface for sensor positions or hit targets.
		const showSites = !atlas || (!atlas.regional && !atlas.inDetail());
		const selected = showSites && anchor(model.selected);
		const clipped = selected && selected[2] > cut;
		const isolated = atlas?.trace(camera, bounds, cut, Boolean(settle));
		const behind = atlas?.behindSkin(camera, cut);
		updateSectionReadout(level, cut, selected, clipped, behind);

		// An expanded layer list can push the canvas off screen even while
		// the controls are visible. Keep the text in sync without drawing.
		if (!visible) {
			dirty = false;
			return;
		}
		const key = [
			angle,
			tilt,
			...bounds,
			layer.value,
			section.value,
			Boolean(settle),
			isolated,
		].join('/');
		if (key !== signature) {
			const area = width * height;
			const grid = frameScale(atlas, settle, nerveView(), area);
			const full = Math.max(1, Math.round(width * grid));
			// Keep the full projection and one clear pixel per edge.
			const span = Math.min(1, 2 * yawRadius(atlas, bounds) / bounds[0]);
			const trim = Math.max(0, Math.floor(full * (1 - span) / 2) - 1);
			const fraction = (full - 2 * trim) / full;
			const transform = trim ? 'scaleX(' + fraction + ')' : '';
			if (canvas.style.transform !== transform) canvas.style.transform = transform;
			// Reinvest only part of the saved motion budget in sharper detail.
			// Back off once per gesture if consecutive motion frames miss
			// the 25 fps threshold. Avoid oscillating buffer allocations.
			if (settle && !atlas) {
				if (motionFrame !== null && now - motionFrame > 40) limited = true;
				motionFrame = now;
			}
			const gain = limited ? 1 : Math.min(1.35, 1 / Math.sqrt(fraction));
			const moving = settle && !atlas;
			const scale = moving ? Math.min(devicePixelRatio, gain * Math.sqrt(26000 / area)) : grid;
			const w = moving ? Math.max(1, Math.round(width * scale * fraction)) : full - 2 * trim;
			const h = Math.max(1, Math.round(height * scale));
			if (canvas.width !== w || canvas.height !== h) {
				canvas.width = w;
				canvas.height = h;
			}
			if (atlas) {
				if (settle) atlas.draw(camera, bounds, cut, trim);
				else gpu.mesh.draw(() => atlas.draw(camera, bounds, cut, trim));
			} else {
				gpu.mesh.release();
				const frame = settle ? [bounds[0] * fraction, ...bounds.slice(1)] : bounds;
				gpu.draw(camera, frame, layer.value, Number(section.value), settle ? 0 : trim);
			}
			signature = key;
		}
		ctx.clearRect(0, 0, width, height);
		const locate = (point) => project(point, camera, bounds, width, height);
		const age = model.rr ? Date.now() - model.rr.timestamp : Infinity;
		const heart = atlas ? locate(atlas.heart) : null;
		const pulseVisible =
			!model.reduced &&
			(atlas
				? atlas.heartVisible() &&
					heart[0] >= 0 &&
					heart[0] <= width &&
					heart[1] >= 0 &&
					heart[1] <= height &&
					cut >= atlas.heart[2]
				: cut >= 7 && layer.value !== 'skin' && layer.value !== 'neural');
		if (
			!model.reduced &&
			(pulseVisible ||
				(!atlas && animatedSection(layer.value, cut)) ||
				(showSites && model.playing && !model.blocked && model.controller))
		)
			schedule();
		const paced = pulseVisible && age >= 0 && age < 5000;
		const caption = !pulseVisible
			? ''
			: paced
				? "Ritmo del polso · " +
					model.rr.source +
					' · R–R ' +
					Math.round(model.rr.interval) +
					" ms · temporizzazione stimata"
				: "Pulsazione di esempio · 60 bpm";
		if (timing.textContent !== caption) {
			timing.textContent = caption;
			timing.hidden = !caption;
		}
		if (atlas && pulseVisible) {
			const [x, y] = heart;
			const beat =
				Math.max(0, Math.sin((paced ? age / model.rr.interval : time) * Math.PI * 2)) ** 8;
			const radius = ((5 + beat) * height) / h;
			const glow = ctx.createRadialGradient(x, y, 0, x, y, radius);
			glow.addColorStop(0, 'rgba(255,112,83,' + beat * 0.62 + ')');
			glow.addColorStop(1, 'rgba(255,112,83,0)');
			ctx.fillStyle = glow;
			ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
		} else if (!atlas && !model.reduced) {
			drawPhysiology(
				ctx,
				locate,
				layer.value,
				time,
				model.bpm,
				Number(section.value),
				height / h,
				paced ? age / model.rr.interval : time,
			);
		}
		if (showSites) drawSites(locate, anchor, cut, behind, time);
		else points = [];
		atlas?.inspect(ctx, width, height);
		last = now;
		dirty = false;
	}

	function refine() {
		settle = 0;
		motionFrame = null;
		limited = false;
		refresh();
	}
	function interact() {
		atlas?.cancelPick();
		clearTimeout(settle);
		settle = 0;
		refineAt = performance.now() + 180;
		refresh();
	}
	function rotate(dx, dy) {
		angle += dx;
		tilt = Math.max(-1.4, Math.min(1.4, tilt + dy));
		interact();
	}
	function home() {
		atlas?.resetZoom();
		angle = model.back ? Math.PI : 0;
		tilt = 0;
		section.value = '24';
		framing.value = 'full';
		refresh();
	}
	function nerveView() {
		return ['peripheral', 'legs', 'limbs', 'arm', 'neural', 'ocular'].includes(atlas?.preset.value);
	}
	function invalidate() {
		signature = '';
		// Show the new preset immediately. Refine only after the last zoom or layer input.
		if (nerveView()) return interact();
		atlas?.cancelPick();
		refresh();
	}
	function closeAtlas() {
		restoreView();
		atlas.dispose();
		atlas = null;
		syncFlow();
		siteList.disabled = !model.sites.length;
		releasePair();
		reference.hidden = false;
		reference.value = '';
		layer.hidden = framing.hidden = false;
		switchAtlas.setAttribute('aria-pressed', 'false');
		bodyAtlas.setAttribute('aria-pressed', 'false');
		status.hidden = true;
		note.hidden = false;
		invalidate();
	}
	function installAtlas(mountAtlas, geometry, whole, variant, hra, previous) {
		const next = mountAtlas(
			canvas,
			geometry,
			scene,
			invalidate,
			whole,
			section,
			variant,
			refresh,
			pair,
			previous,
			placements,
			siteList,
		);
		reference.hidden = !whole;
		reference.value = whole ? variant : '';
		atlas?.dispose();
		atlas = next;
		syncFlow();
		siteList.disabled = next.regional || !model.sites.length;
		if (hra) {
			sections.hidden = !siteList.value;
			compare.hidden = false;
			compare.textContent = variant === 'female' ? "Confronta con il modello maschile" : "Confronta con il modello femminile";
			compare.setAttribute('aria-label', compare.textContent);
		} else releasePair();
		toolbar.append(atlas.probe);
		toolbar.prepend(atlas.preset);
		if (whole) toolbar.prepend(atlas.region);
		layer.hidden = framing.hidden = note.hidden = status.hidden = true;
		switchAtlas.setAttribute('aria-pressed', String(!whole));
		bodyAtlas.setAttribute('aria-pressed', String(whole));
		if (previous) restoreControls(next, previous);
		else home();
	}
	function restoreControls(next, previous) {
		// Restore the probe controls before announcing the new reference.
		// The canvas can be off screen, with its animation loop suspended.
		if (previous.probing && width && height) {
			next.trace(
				orientation(),
				next.bounds(width, height, model.selected),
				sectionPlane(Number(section.value)),
				false,
			);
		}
		invalidate();
		if (next.unavailable) {
			status.hidden = false;
			status.textContent =
				next.preset.value === 'all'
					? "Questo modello non contiene nessuno dei livelli selezionati. Sono visibili tutte le strutture."
					: "Sono visibili solo i livelli comuni. Alcune strutture selezionate non sono disponibili.";
		}
	}
	let loadVersion = 0;
	function showStructure(request) {
		if (disposed || request.signal.aborted) return;
		loadVersion++;
		const { geometry, variant, key, mountAtlas } = request;
		// Use the exact layer toggle. Presets can enable several organs, and the
		// probe isolates only layers intersected by its current camera ray.
		const view = {
			preset: 'custom', keys: [key], region: 'structure', zoom: '100', opacity: '100',
			section: section.max, open: false, probing: false, isolated: null, cursor: [0.5, 0.5],
		};
		installAtlas(mountAtlas, geometry, true, variant, true, view);
		home();
		atlas.region.value = 'structure';
		scene.scrollIntoView({ block: 'nearest' });
	}
	async function openAtlas(whole, variant = whole ? reference.value || 'bp3d' : 'bp3d', scanFile) {
		if (!scanFile && atlas?.whole === whole && atlas.reference === variant) {
			closeAtlas();
			return;
		}
		const version = ++loadVersion;
		expand.disabled =
			pose.disabled =
			scanButton.disabled =
			sections.disabled =
			compare.disabled =
			reference.disabled =
			switchAtlas.disabled =
			bodyAtlas.disabled =
				true;
		status.hidden = false;
		// The label tracks the currently rendered reference even on a slow or failed request.
		reference.value = atlas?.whole ? atlas.reference : '';
		status.textContent =
			variant === 'bp3d' ? "Caricamento del modello anatomico di riferimento…" : "Caricamento del riferimento – {variant}…".replace("{variant}", referenceNames[variant]);
		try {
			const anatomyModule = await import('./sensory-thorax.js');
			if (disposed || version !== loadVersion) return;
			const geometry = scanFile
				? await anatomyModule.scanSurface(scanFile, pose.value)
				: await anatomyModule.unpackAtlas(whole, variant, cache);
			if (disposed || version !== loadVersion) return;
			const hra = variant === 'female' || variant === 'male';
			const previous =
				hra && atlas && ['female', 'male'].includes(atlas.reference) ? atlas.snapshot() : null;
			installAtlas(anatomyModule.mountAtlas, geometry, whole, variant, hra, previous);
		} catch (error) {
			if (disposed || version !== loadVersion) return;
			reference.value = atlas?.reference || '';
			status.textContent = scanFile
				? "Impossibile aprire la scansione. " +
					(error.message === 'axes'
						? "Le scansioni allineate richiedono Y verso l’alto e +Z in avanti. "
						: error.message === 'laterality'
							? "Controlla le indicazioni di destra e sinistra e l’orientamento della scansione. "
							: error.message === 'bounds'
								? "Organo oltre i limiti della superficie cutanea. "
								: error.message === 'gaps'
									? "Mancano fasce della superficie. "
									: error.message === 'size'
										? "Controlla la scala e l’orientamento. "
										: '') +
					instructions
				: atlas
					? "Il modello anatomico richiesto non è disponibile. Resta aperto l’atlante precedente."
					: "Il modello anatomico di riferimento non è disponibile. È attivo il volume illustrativo.";
		} finally {
			expand.disabled =
				pose.disabled =
				scanButton.disabled =
				sections.disabled =
				compare.disabled =
				reference.disabled =
				switchAtlas.disabled =
				bodyAtlas.disabled =
					false;
		}
	}
	compare.onclick = () => openAtlas(true, atlas.reference === 'female' ? 'male' : 'female');
	reference.onchange = () => openAtlas(true, reference.value);
	switchAtlas.onclick = () => openAtlas(false);
	bodyAtlas.onclick = () => openAtlas(true);
	turn.onclick = () => {
		angle += Math.PI;
		tilt = -tilt;
		refresh();
	};
	reset.onclick = home;
	layer.onchange = framing.onchange = refresh;
	section.oninput = interact;
	// Only an explicit catalogue jump can change the angle. Preserve a clear
	// sightline and keep the original pose if none of the four presets works.
	function revealMarker(id) {
		focusSite(id);
		if (!atlas) return;
		const point = atlas.anchor(id);
		const cut = sectionPlane(Number(section.value));
		if (!atlas.behindSkin(orientation(), cut)?.(point)) return;
		for (const yaw of [0, Math.PI / 2, 3 * Math.PI / 2, Math.PI]) {
			const camera = [Math.cos(yaw), Math.sin(yaw), 0, 1];
			if (!atlas.behindSkin(camera, cut)?.(point)) {
				angle = yaw;
				tilt = 0;
				return;
			}
		}
	}
	function focusSite(id) {
		framing.value = 'full';
		if (atlas && !atlas.select(id)) closeAtlas();
	}
	siteList.onchange = () => {
		focusSite(siteList.value);
		select(siteList.value);
		refresh();
	};
	overlay.onkeydown = (event) => {
		const step = {
			ArrowLeft: [-0.18, 0],
			ArrowRight: [0.18, 0],
			ArrowUp: [0, 0.15],
			ArrowDown: [0, -0.15],
		};
		if (atlas?.probing() && event.key === 'Escape') atlas.probe.click();
		else if (atlas?.probing() && Object.hasOwn(step, event.key)) {
			const distance = event.shiftKey ? 16 : 3;
			atlas.step(
				(Math.sign(step[event.key][0]) * distance) / width,
				(-Math.sign(step[event.key][1]) * distance) / height,
			);
		} else if (event.key === 'Home') home();
		else if (Object.hasOwn(step, event.key)) rotate(...step[event.key]);
		else return;
		event.preventDefault();
	};
	overlay.onpointerdown = (e) => {
		if (drag || !e.isPrimary || e.button !== 0) return;
		overlay.setPointerCapture(e.pointerId);
		const rect = overlay.getBoundingClientRect();
		const probe = atlas?.onCursor(
			e.clientX - rect.left,
			e.clientY - rect.top,
			rect.width,
			rect.height,
		)
			? atlas
			: null;
		drag = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: false, probe };
	};
	function advanceDrag(e) {
		if (!drag || drag.id !== e.pointerId) return;
		const dx = e.clientX - drag.x,
			dy = e.clientY - drag.y;
		if (dx === 0 && dy === 0) return;
		if (!drag.moved && Math.hypot(dx, dy) < 4) return;
		drag.moved = true;
		if (drag.probe) {
			if (drag.probe === atlas && atlas.probing() && width && height)
				atlas.step(dx / width, dy / height);
		} else rotate(dx * 0.012, dy * 0.009);
		drag.x = e.clientX;
		drag.y = e.clientY;
	}
	overlay.onpointermove = advanceDrag;
	// A secondary touch can lose implicit capture while the first still rotates.
	overlay.onpointercancel = overlay.onlostpointercapture = (e) => {
		if (drag?.id === e.pointerId) drag = null;
	};
	overlay.onpointerup = (e) => {
		if (!drag || drag.id !== e.pointerId) return;
		// Release can carry the last displacement, even without a preceding move.
		advanceDrag(e);
		if (!drag.moved) {
			const rect = overlay.getBoundingClientRect();
			if (atlas?.probing()) {
				atlas.move((e.clientX - rect.left) / rect.width, (e.clientY - rect.top) / rect.height);
				drag = null;
				return;
			}
			const x = e.clientX - rect.left;
			const y = e.clientY - rect.top;
			let limit = 15,
				target;
			for (const point of points) {
				const label = point.caption;
				if (
					label && x >= label.left && x < label.left + label.width &&
					y >= label.top && y < label.top + label.height
				) {
					target = point.site;
					break;
				}
				const distance = Math.hypot(x - point.x, y - point.y);
				if (distance <= limit) {
					limit = distance;
					target = point.site;
				}
			}
			if (target) select(target.id);
		}
		drag = null;
	};
	// Changing monitors can leave the scene's CSS dimensions unchanged.
	let resolution;
	function watchResolution() {
		resolution = matchMedia('(resolution: ' + devicePixelRatio + 'dppx)');
		resolution.addEventListener('change', displayChanged);
	}
	function displayChanged() {
		if (disposed || resolution.matches) return;
		resolution.removeEventListener('change', displayChanged);
		watchResolution();
		resize();
	}
	watchResolution();
	window.addEventListener('focus', displayChanged);
	const sizeObserver = new ResizeObserver(resize);
	const visibility = new IntersectionObserver((entries) => {
		visible = entries[entries.length - 1].isIntersecting;
		if (visible) refresh();
	});
	sizeObserver.observe(scene);
	visibility.observe(scene);
	document.addEventListener('visibilitychange', refresh);
	canvas.addEventListener('webglcontextlost', fallback);
	return {
		showStructure,
		update(next) {
			const resetPose = !model || model.back !== next.back;
			const sitesChanged =
				!model ||
				model.sites.length !== next.sites.length ||
				next.sites.some((site, i) => site.id !== model.sites[i].id);
			if (sitesChanged) {
				siteList.replaceChildren(...next.sites.map((site) => new Option(site.label, site.id)));
				siteList.disabled = atlas?.regional || !next.sites.length;
			}
			siteList.value = next.selected || '';
			sections.hidden = compare.hidden || !siteList.value;
			if (!model || model.controller !== next.controller) framing.value = 'full';
			framing.options[2].disabled = Boolean(
				next.controller && next.sites.some((site) => site.route && landmark(site.id)?.[1] > 52),
			);
			// Every supported route reaches the head. Avoid cropping an active endpoint.
			framing.options[3].disabled = Boolean(next.controller);
			const request = next.focusRequest;
			const focus = request && request !== model?.focusRequest && request.siteId === next.selected;
			model = next;
			syncFlow();
			if (resetPose) home();
			if (focus) revealMarker(request.siteId);
			refresh();
		},
		dispose() {
			disposed = true;
			restoreView();
			cache.clear();
			clearTimeout(settle);
			cancelAnimationFrame(frameId);
			sizeObserver.disconnect();
			window.removeEventListener('focus', displayChanged);
			resolution.removeEventListener('change', displayChanged);
			visibility.disconnect();
			document.removeEventListener('visibilitychange', refresh);
			canvas.removeEventListener('webglcontextlost', fallback);
			atlas?.dispose();
			releasePair();
			gpu.dispose();
			panel.remove();
		},
	};
}

const referenceNames = {"male": "Modello maschile", "female": "Modello femminile", "scan": "La mia scansione"};
