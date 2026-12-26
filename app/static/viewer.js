// Preview the exact binary STL returned by /api/export/stl. Model coordinates
// follow the screenshot: X right, Y down, Z away from the user towards the case.
function createViewer(canvas) {
  const gl = canvas.getContext('webgl', { antialias: true, alpha: false, depth: true });
  if (!gl) throw new Error('此瀏覽器不支援 WebGL，請改用平面預覽或下載 STL。');

  let program, buffer, rotation, scale, offset, material;
  let vertices, ranges, halfSize, yaw, pitch, zoom, panX, panY;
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
      varying lowp vec3 color;
      void main() {
        vec3 point = rotation * position;
        gl_Position = vec4(point * scale + vec3(offset, 0.), 1.);
        vec3 n = normalize(rotation * normal);
        float key = max(0., dot(n, normalize(vec3(-.55, -.78, -1.))));
        float fill = max(0., dot(n, normalize(vec3(1., -.15, -.45))));
        float falloff = 1. - dot(point.xy * scale.z, vec2(.065, .115));
        float light = (.43 + .62 * key + .25 * fill) * falloff;
        float shine = pow(max(0., dot(n, normalize(vec3(-.24, -.36, -1.)))), 12.);
        color = material * light + vec3(.08, .11, .12) * shine;
      }`);
    attach(gl.FRAGMENT_SHADER, `
      varying lowp vec3 color;
      void main() { gl_FragColor = vec4(color, 1.); }`);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(shaderError);
    gl.useProgram(program);
    gl.enable(gl.DEPTH_TEST);
    gl.clearColor(238/255, 244/255, 247/255, 1);
    rotation = gl.getUniformLocation(program, 'rotation');
    scale = gl.getUniformLocation(program, 'scale');
    offset = gl.getUniformLocation(program, 'offset');
    material = gl.getUniformLocation(program, 'material');
    buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    for (const [name, start] of [['position', 0], ['normal', 12]]) {
      const location = gl.getAttribLocation(program, name);
      gl.enableVertexAttribArray(location);
      gl.vertexAttribPointer(location, 3, gl.FLOAT, false, 24, start);
    }
    if (vertices) gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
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

  function setParts(arrayBuffers, separation = false) {
    if (!arrayBuffers.length) throw new Error('沒有可預覽的 STL 零件。');
    const parts = arrayBuffers.map(parseSTL);
    const min = [0, 1, 2].map(j => Math.min(...parts.map(p => p.min[j])));
    const max = [0, 1, 2].map(j => Math.max(...parts.map(p => p.max[j])));
    const center = min.map((v, j) => (v + max[j]) / 2);
    // All files use assembled coordinates. Move each piece 8 mm outward on
    // split axes only, leaving Z unchanged for tabs of different heights.
    const gaps = center.map((v, j) => {
      if (!separation || j === 2) return 0;
      const spread = Math.max(...parts.map(p => Math.abs((p.min[j] + p.max[j]) / 2 - v)));
      return spread > .1 * (max[j] - min[j]) ? 8 : 0;
    });
    halfSize = max.map((v, j) => v - center[j] + gaps[j]);
    vertices = new Float32Array(parts.reduce((sum, p) => sum + p.points.length, 0));
    let start = 0;
    ranges = parts.map(part => {
      const shift = center.map((v, j) => gaps[j] * Math.sign(part.min[j] + part.max[j] - 2 * v) - v);
      const points = part.points;
      vertices.set(points, start);
      for (let i = start; i < start + points.length; i += 6) {
        for (let j = 0; j < 3; j++) vertices[i + j] += shift[j];
      }
      const range = { first: start / 6, count: points.length / 6 };
      start += points.length;
      return range;
    });
    gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
    draw();
  }

  function setModel(data) {
    setParts([data]);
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
    const [x, y, z] = halfSize;
    const fit = .87 * zoom / Math.max(x / w, y / h, Math.abs(x*c / w) + Math.abs(z*s / w),
      (Math.abs(x*b*s) + Math.abs(y*a) + Math.abs(z*b*c)) / h);
    gl.uniform3f(scale, fit / w, -fit / h, .99 / Math.hypot(x, y, z));
    gl.uniform2f(offset, 2 * panX / w, -2 * panY / h);
    ranges.forEach(({ first, count }, index) => {
      gl.uniform3fv(material, palette[index % palette.length]);
      gl.drawArrays(gl.TRIANGLES, first, count);
    });
  }

  function reset() {
    yaw = .39;
    pitch = -.35;
    zoom = 1;
    panX = panY = 0;
    draw();
  }

  function zoomAt(factor, clientX, clientY) {
    const next = Math.min(6, Math.max(.45, zoom * factor));
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left - rect.width / 2;
    const y = clientY - rect.top - rect.height / 2;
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
  return { setModel, setParts, reset };
}
