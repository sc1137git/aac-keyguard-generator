// Preview the exact binary STL returned by /api/export/stl. Model coordinates
// follow the screenshot: X right, Y down, Z away from the user towards the case.
function createViewer(canvas) {
  const gl = canvas.getContext('webgl', { antialias: true, alpha: false, depth: true });
  if (!gl) throw new Error('此瀏覽器不支援 WebGL，請改用平面預覽或下載 STL。');

  let program, buffer, rotation, scale, offset, translationY, material, textured, uvFrame;
  let vertices, ranges, halfSize, yaw, pitch, zoom, panX, panY, face, frame, travel;
  const palette = [[.07, .55, .54], [.11, .35, .68], [.23, .40, .52], [.23, .64, .47]];
  const pointers = new Map();
  const shaderError = '無法啟動 3D 預覽，請改用平面預覽或下載 STL。';

  function setup() {
    program = gl.createProgram();
    function attach(type, source) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(shaderError);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    attach(gl.VERTEX_SHADER, `
      attribute vec3 position, normal;
      uniform mat3 rotation;
      uniform vec3 scale, material;
      uniform vec2 offset;
      uniform float translationY;
      uniform vec4 uvFrame;
      varying mediump vec2 uv;
      varying lowp vec3 color;
      void main() {
        vec3 point = rotation * (position + vec3(0., translationY, 0.));
        gl_Position = vec4(point * scale + vec3(offset, 0.), 1.);
        uv = (position.xy - uvFrame.xy) * uvFrame.zw;
        vec3 n = normalize(rotation * normal);
        float key = max(0., dot(n, normalize(vec3(-.55, -.78, -1.))));
        float fill = max(0., dot(n, normalize(vec3(1., -.15, -.45))));
        float falloff = 1. - dot(point.xy * scale.z, vec2(.065, .115));
        float light = (.43 + .62 * key + .25 * fill) * falloff;
        float shine = pow(max(0., dot(n, normalize(vec3(-.24, -.36, -1.)))), 12.);
        color = material * light + vec3(.08, .11, .12) * shine;
      }`);
    attach(gl.FRAGMENT_SHADER, `
      precision mediump float;
      varying mediump vec2 uv;
      varying lowp vec3 color;
      uniform sampler2D screen;
      uniform bool textured;
      void main() {
        vec3 rgb = textured ? texture2D(screen, uv).rgb : color;
        gl_FragColor = vec4(rgb, 1.);
      }`);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(shaderError);
    gl.useProgram(program);
    gl.enable(gl.DEPTH_TEST);
    gl.clearColor(238/255, 244/255, 247/255, 1);
    rotation = gl.getUniformLocation(program, 'rotation');
    scale = gl.getUniformLocation(program, 'scale');
    offset = gl.getUniformLocation(program, 'offset');
    translationY = gl.getUniformLocation(program, 'translationY');
    material = gl.getUniformLocation(program, 'material');
    textured = gl.getUniformLocation(program, 'textured');
    uvFrame = gl.getUniformLocation(program, 'uvFrame');
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    uploadFace();
    buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    for (const [name, start] of [['position', 0], ['normal', 12]]) {
      const location = gl.getAttribLocation(program, name);
      gl.enableVertexAttribArray(location);
      gl.vertexAttribPointer(location, 3, gl.FLOAT, false, 24, start);
    }
    if (vertices) gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
  }

  function uploadFace() {
    // WebGL 1 needs powers of two for mipmapping. Downsample the screen at
    // oblique angles without aliasing the thin lines and letters in a capture.
    if (face) {
      const limit = Math.min(2048, gl.getParameter(gl.MAX_TEXTURE_SIZE));
      const size = n => Math.min(limit, 2 ** Math.ceil(Math.log2(n)));
      const copy = document.createElement('canvas');
      copy.width = size(face.width);
      copy.height = size(face.height);
      const ctx = copy.getContext('2d');
      ctx.drawImage(face, 0, 0, copy.width, copy.height);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, copy);
      // Release the temporary canvas promptly on memory-constrained iPads.
      copy.width = copy.height = 1;
    } else {
      // Keep the sampler complete even for a standalone plate.
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    }
    gl.generateMipmap(gl.TEXTURE_2D);
  }

  function parseSTL(data) {
    const stl = new DataView(data);
    const count = data.byteLength >= 84 ? stl.getUint32(80, true) : 0;
    if (!count || 84 + count * 50 !== data.byteLength) throw new Error('STL 檔案不完整。');
    const points = new Float32Array(count * 18);
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    // Each STL facet has one outward normal, three vertices and two attribute bytes.
    for (let i = 0; i < count; i++) {
      const facet = 84 + i * 50;
      for (let j = 0; j < 3; j++) {
        const normal = stl.getFloat32(facet + 4 * j, true);
        for (let k = 0; k < 3; k++) {
          const p = stl.getFloat32(facet + 12 + k * 12 + 4 * j, true);
          min[j] = Math.min(min[j], p);
          max[j] = Math.max(max[j], p);
          const index = i * 18 + k * 6 + j;
          points[index] = p;
          points[index + 3] = normal;
        }
      }
    }
    return { points, min, max };
  }

  // Append the device to the display buffer only. Successive rings round the
  // front and rear edges without extending past the measured case dimensions.
  function tabletSurfaces({x, y, z, width, height, depth, radius = 8}) {
    const cx = x + width / 2, cy = y + height / 2;
    const r = Math.min(radius, width / 2, height / 2);
    const bevel = Math.min(.85, r / 2, depth / 3);
    const sampleCount = r > 0 ? 12 : 1;
    function rim(inset, dz, slope) {
      const points = [];
      for (let corner = 0; corner < 4; corner++) {
        const u = cx + (corner === 0 || corner === 3 ? 1 : -1) * (width / 2 - r);
        const v = cy + (corner < 2 ? 1 : -1) * (height / 2 - r);
        for (let i = 0; i <= sampleCount; i++) {
          const t = Math.PI / 2 * (corner + i / sampleCount);
          const c = Math.cos(t), s = Math.sin(t);
          points.push([u + c * (r - inset), v + s * (r - inset), z + dz,
            c * Math.cos(slope), s * Math.cos(slope), Math.sin(slope)]);
        }
      }
      return points;
    }

    const surfaces = [];
    function cap(ring, dz, normal, color, screen = false) {
      const points = [];
      ring.forEach((v, i) => {
        const next = ring[(i + 1) % ring.length];
        points.push(cx, cy, z + dz, 0, 0, normal,
                    v[0], v[1], v[2], 0, 0, normal,
                    next[0], next[1], next[2], 0, 0, normal);
      });
      surfaces.push({points, color, screen});
    }
    function band(a, b, color) {
      const points = [];
      a.forEach((v, i) => {
        const j = (i + 1) % a.length;
        points.push(...v, ...a[j], ...b[j], ...v, ...b[j], ...b[i]);
      });
      surfaces.push({points, color});
    }
    const glass = rim(.4 * bevel, 0, -.8);
    const top = rim(0, .4 * bevel, 0);
    const bottom = rim(0, depth - bevel, 0);
    const rear = rim(bevel, depth, 1.3);
    cap(glass, 0, -1, [.09, .12, .17], true);
    band(glass, top, [.25, .29, .35]);
    band(top, bottom, [.65, .70, .77]);
    band(bottom, rear, [.76, .81, .86]);
    cap(rear, depth, 1, [.58, .64, .71]);
    return surfaces;
  }

  function setParts(arrayBuffers, separation = false, tablet = null) {
    if (!arrayBuffers.length) throw new Error('沒有可預覽的 STL 零件。');
    const parts = arrayBuffers.map(parseSTL);
    // A flat-ear manufacturing file is mirrored. Undo that transform for
    // the mounted view, without changing the downloaded STL or screen image.
    if (tablet?.mirrorWidth != null) {
      for (const {points, min, max} of parts) {
        [min[0], max[0]] = [tablet.mirrorWidth - max[0], tablet.mirrorWidth - min[0]];
        for (let i = 0; i < points.length; i += 6) {
          points[i] = tablet.mirrorWidth - points[i];
          points[i + 3] *= -1;
        }
      }
    }
    const min = [0, 1, 2].map(j => Math.min(...parts.map(p => p.min[j])));
    const max = [0, 1, 2].map(j => Math.max(...parts.map(p => p.max[j])));
    const plateCenter = min.map((v, j) => (v + max[j]) / 2);
    // All files use assembled coordinates. Move each piece 8 mm outward on
    // split axes only, leaving Z unchanged for tabs of different heights.
    const gaps = plateCenter.map((v, j) => {
      if (!separation || j === 2) return 0;
      const spread = Math.max(...parts.map(p => Math.abs((p.min[j] + p.max[j]) / 2 - v)));
      return spread > .1 * (max[j] - min[j]) ? 8 : 0;
    });
    for (let i = 0; i < parts.length; i++) {
      const p = parts[i];
      p.color = palette[i % palette.length];
      p.shift = gaps.map((g, j) => g * Math.sign(p.min[j] + p.max[j] - 2 * plateCenter[j]));
    }
    const lower = min.map((v, j) => v - gaps[j]);
    const upper = max.map((v, j) => v + gaps[j]);
    if (tablet) {
      const origin = [tablet.x, tablet.y, tablet.z];
      const size = [tablet.width, tablet.height, tablet.depth];
      for (let j = 0; j < 3; j++) {
        lower[j] = Math.min(lower[j], origin[j]);
        upper[j] = Math.max(upper[j], origin[j] + size[j]);
      }
      parts.push(...tabletSurfaces(tablet));
    }
    const center = lower.map((v, j) => (v + upper[j]) / 2);
    halfSize = upper.map((v, j) => v - center[j]);
    travel = tablet && {
      distance: 0, length: max[1] - min[1],
      plateTop: min[1] - gaps[1] - center[1], plateBottom: max[1] + gaps[1] - center[1],
      deviceTop: tablet.y - center[1], deviceBottom: tablet.y + tablet.height - center[1]
    };
    frame = tablet ? [tablet.x - center[0], tablet.y - center[1], 1 / tablet.width, 1 / tablet.height]
                   : [0, 0, 0, 0];
    face = tablet?.face;
    vertices = new Float32Array(parts.reduce((sum, p) => sum + p.points.length, 0));
    let start = 0;
    ranges = parts.map(({points, shift = [0, 0, 0], color, screen}, index) => {
      vertices.set(points, start);
      for (let i = start; i < start + points.length; i += 6) {
        for (let j = 0; j < 3; j++) vertices[i + j] += shift[j] - center[j];
      }
      const range = { first: start / 6, count: points.length / 6, color, screen, device: index >= arrayBuffers.length };
      start += points.length;
      return range;
    });
    if (gl.isContextLost()) return;
    uploadFace();
    gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
    draw();
  }

  function setModel(data) {
    setParts([data]);
  }

  // Translate the device in model space. The UVs stay in its original frame.
  function slide(fraction = 0) {
    if (!travel) return;
    // Along the insertion axis the tablet's travel is hidden end-on.
    if (fraction > 0 && Math.abs(Math.cos(pitch)) < .02) pitch = -.85;
    travel.distance = travel.length * Math.min(1, Math.max(0, Number(fraction) || 0));
    draw();
  }

  function viewport(h) {
    // Leave room for the corner buttons above and gesture hint below.
    const height = Math.max(1, Math.min(.87 * h, h - 80));
    return { height, drop: Math.max(0, 48 - (h - height) / 2) };
  }

  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!vertices || !w || !h || gl.isContextLost()) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(w * ratio)) canvas.width = Math.round(w * ratio);
    if (canvas.height !== Math.round(h * ratio)) canvas.height = Math.round(h * ratio);
    gl.viewport(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const c = Math.cos(yaw), s = Math.sin(yaw);
    const a = Math.cos(pitch), b = Math.sin(pitch);
    // Column-major yaw followed by pitch. Flip screen Y at projection only.
    gl.uniformMatrix3fv(rotation, false, [c, b*s, -a*s, 0, a, b, s, -b*c, a*c]);
    let [x, y, z] = halfSize;
    let centerY = 0;
    if (travel) {
      const top = Math.min(travel.plateTop, travel.deviceTop + travel.distance);
      const bottom = Math.max(travel.plateBottom, travel.deviceBottom + travel.distance);
      centerY = (top + bottom) / 2;
      y = (bottom - top) / 2;
    }
    const { height, drop } = viewport(h), width = .87 * w;
    // In the side view fill the available width so the clip profile is legible.
    const fit = zoom / Math.max(x / width, face ? 0 : y / height, (Math.abs(x*c) + Math.abs(z*s)) / width,
      (Math.abs(x*b*s) + Math.abs(y*a) + Math.abs(z*b*c)) / height);
    gl.uniform3f(scale, fit / w, -fit / h, .99 / Math.hypot(x, y, z));
    gl.uniform2f(offset, 2 * panX / w, -2 * (panY + drop) / h);
    gl.uniform4fv(uvFrame, frame);
    ranges.forEach(({ first, count, color, screen, device }) => {
      gl.uniform1f(translationY, (device ? travel.distance : 0) - centerY);
      gl.uniform1i(textured, screen && face ? 1 : 0);
      gl.uniform3fv(material, color);
      gl.drawArrays(gl.TRIANGLES, first, count);
    });
  }

  function pose(horizontal, vertical) {
    yaw = horizontal;
    pitch = vertical;
    zoom = 1;
    panX = panY = 0;
    draw();
  }
  function reset() { pose(.39, -.35); }
  function front() { pose(0, 0); }
  function side() { pose(0, -Math.PI / 2); }
  function back() { pose(Math.PI, 0); }

  function zoomAt(factor, clientX, clientY) {
    const next = Math.min(6, Math.max(.45, zoom * factor));
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left - rect.width / 2;
    const y = clientY - rect.top - rect.height / 2 - viewport(rect.height).drop;
    panX = x + (panX - x) * next / zoom;
    panY = y + (panY - y) * next / zoom;
    zoom = next;
  }

  setup();
  reset();
  canvas.style.touchAction = 'none';
  canvas.style.cursor = 'grab';
  canvas.tabIndex = 0;
  canvas.addEventListener('webglcontextlost', e => e.preventDefault());
  canvas.addEventListener('webglcontextrestored', () => { setup(); draw(); });
  new ResizeObserver(draw).observe(canvas);
  canvas.addEventListener('dblclick', reset);
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    zoomAt(Math.exp(-e.deltaY * (e.deltaMode ? .04 : .0015)), e.clientX, e.clientY);
    draw();
  }, { passive: false });
  canvas.addEventListener('pointerdown', e => {
    if (e.button !== 0 || pointers.size >= 2) return;
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, e);
    canvas.style.cursor = 'grabbing';
  });
  function release(e) {
    pointers.delete(e.pointerId);
    if (!pointers.size) canvas.style.cursor = 'grab';
  }
  canvas.addEventListener('lostpointercapture', release);
  canvas.addEventListener('pointercancel', release);
  canvas.addEventListener('pointerup', release);
  canvas.addEventListener('pointermove', e => {
    const prev = pointers.get(e.pointerId);
    if (!prev) return;
    const dx = e.clientX - prev.clientX, dy = e.clientY - prev.clientY;
    if (pointers.size === 2) {
      const other = [...pointers.values()].find(p => p !== prev);
      const distance = p => Math.hypot(p.clientX - other.clientX, p.clientY - other.clientY);
      if (distance(prev) > 1) zoomAt(distance(e) / distance(prev), other.clientX, other.clientY);
    } else if (e.shiftKey) {
      panX += dx;
      panY += dy;
    } else {
      const speed = Math.PI / Math.min(canvas.clientWidth, canvas.clientHeight);
      yaw -= dx * speed;
      pitch += dy * speed;
    }
    pointers.set(e.pointerId, e);
    draw();
  });
  canvas.addEventListener('keydown', e => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'ArrowLeft') yaw += .16;
    else if (e.key === 'ArrowRight') yaw -= .16;
    else if (e.key === 'ArrowUp') pitch -= .16;
    else if (e.key === 'ArrowDown') pitch += .16;
    else if (e.key === '+' || e.key === '=') zoom = Math.min(6, zoom * 1.15);
    else if (e.key === '-') zoom = Math.max(.45, zoom / 1.15);
    else if (e.key === '0') return reset();
    else return;
    e.preventDefault();
    draw();
  });
  return { setModel, setParts, slide, reset, front, side, back };
}
