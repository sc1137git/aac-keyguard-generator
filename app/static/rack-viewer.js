// Orthographic storage preview. Both meshes are read from the printable binary
// STL files. Each occupied slot draws the same unscaled board buffer.
function createRackViewer(canvas) {
  const gl = canvas.getContext('webgl', {antialias: true, alpha: false, depth: true});
  if (!gl) throw new Error('此瀏覽器不支援 WebGL，仍可下載收納架 STL。');
  const colors = [
    [.16, .47, .84], [1, .63, .18], [.68, .49, .84],
    [.24, .72, .51], [.95, .42, .39], [.28, .71, .87]
  ];
  let program, buffer, uniforms, rack, board, slots, pitch, count;
  let yaw, elevation, zoom, panX, panY, rotated, lifted;
  const pointers = new Map();
  const events = new AbortController();

  function setup() {
    program = gl.createProgram();
    function attach(kind, source) {
      const shader = gl.createShader(kind);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    attach(gl.VERTEX_SHADER, `
      attribute vec3 position, normal;
      uniform mat3 view;
      uniform vec3 center, scale, tint;
      uniform float slot, heightOffset;
      varying lowp vec3 color;
      varying mediump float height;
      void main() {
        vec3 p = position + vec3(0., slot, heightOffset);
        gl_Position = vec4((view * p - center) * scale, 1.);
        vec3 n = normalize(view * normal);
        float key = max(0., dot(n, normalize(vec3(.55, .9, -.9))));
        float fill = max(0., dot(n, normalize(vec3(-1., .25, -.6))));
        float rim = max(0., dot(n, normalize(vec3(.15, .6, -1.))));
        height = p.z;
        color = tint * (.44 + .72 * key + .34 * fill) + vec3(.085) * pow(rim, 12.);
        // Darken the actual V grooves, preserving their shape and recess.
        if (slot == 0. && p.x > 71. && p.x < 71.99 && p.z > 12. && p.z < 21.)
          color *= .10 + .3 * smoothstep(71.55, 71.92, p.x);
      }`);
    attach(gl.FRAGMENT_SHADER, `
      precision mediump float;
      varying lowp vec3 color;
      varying mediump float height;
      void main() {
        float ambient = mix(.86, 1.09, smoothstep(0., 110., height));
        gl_FragColor = vec4(color * ambient, 1.);
      }`);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('無法啟動收納架預覽。');
    gl.useProgram(program);
    uniforms = {};
    for (const key of ['view', 'center', 'scale', 'tint', 'slot', 'heightOffset']) {
      uniforms[key] = gl.getUniformLocation(program, key);
    }
    gl.enable(gl.DEPTH_TEST);
    gl.clearColor(238 / 255, 244 / 255, 247 / 255, 1);
    buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    for (const [key, offset] of [['position', 0], ['normal', 12]]) {
      const loc = gl.getAttribLocation(program, key);
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 24, offset);
    }
    if (rack) upload();
  }

  function decode(data, options = null) {
    const view = new DataView(data);
    const n = data.byteLength >= 84 ? view.getUint32(80, true) : 0;
    if (!n || 84 + 50 * n !== data.byteLength) throw new Error('收納架或導引板 STL 檔案不完整。');
    const vertices = new Float32Array(18 * n);
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    // Signed, one-based input axes. Rotate portrait designs clockwise first:
    // the long edge rests on the rails, with the board's back facing +Y.
    // Use the plate dimensions, since tabs outside the rails hang free.
    let axes = [1, 2, 3], shift = [0, 0, 0];
    if (options) {
      const {width = 250.6, height = 174.1, thickness = 3, floor = 28} = options;
      const portrait = width < height;
      axes = portrait ? [-2, 3, -1] : [1, 3, -2];
      shift = [portrait ? height / 2 : -width / 2, -thickness / 2, Number(floor) + Math.min(width, height)];
    }
    for (let i = 0; i < n; i++) {
      const start = 84 + 50 * i;
      for (let j = 0; j < 3; j++) {
        const sign = Math.sign(axes[j]);
        const offset = start + (Math.abs(axes[j]) - 1) * 4;
        const normal = sign * view.getFloat32(offset, true);
        for (let k = 0; k < 3; k++) {
          const v = sign * view.getFloat32(offset + 12 * (k + 1), true) + shift[j];
          if (!Number.isFinite(v)) throw new Error('STL 座標無效。');
          const index = 18 * i + 6 * k + j;
          vertices[index] = v;
          vertices[index + 3] = normal;
          min[j] = Math.min(min[j], v);
          max[j] = Math.max(max[j], v);
        }
      }
    }
    return {vertices, min, max};
  }

  function upload() {
    const size = rack.vertices.byteLength;
    gl.bufferData(gl.ARRAY_BUFFER, size + (board?.vertices.byteLength || 0), gl.STATIC_DRAW);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, rack.vertices);
    if (board) gl.bufferSubData(gl.ARRAY_BUFFER, size, board.vertices);
  }

  function setModel(stlBuffer, boardBuffer, options = {}) {
    const shelf = decode(stlBuffer);
    const plate = boardBuffer ? decode(boardBuffer, options) : null;
    slots = Math.max(1, Math.floor(options.slots ?? 6));
    pitch = options.pitch ?? 25;
    rack = shelf;
    board = plate;
    lifted = -1;
    count = plate ? Math.min(3, slots) : 0;
    if (!gl.isContextLost()) upload();
    reset();
    return count;
  }

  function fill(amount, raiseMiddle = false) {
    count = board ? Math.max(0, Math.min(slots, Math.round(amount) || 0)) : 0;
    lifted = count && raiseMiddle ? Math.floor((count - 1) / 2) : -1;
    if (!rotated) elevation = initialElevation();
    draw();
    return count;
  }

  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!rack || !w || !h || gl.isContextLost() || events.signal.aborted) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(w * ratio)) canvas.width = Math.round(w * ratio);
    if (canvas.height !== Math.round(h * ratio)) canvas.height = Math.round(h * ratio);
    gl.viewport(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const c = Math.cos(yaw), s = Math.sin(yaw);
    const a = Math.cos(elevation), b = Math.sin(elevation);
    // The labelled front faces +X. From there +Y is right and +Z is up.
    const view = [-s, -c*b, -c*a, c, -s*b, -s*a, 0, a, -b];
    gl.uniformMatrix3fv(uniforms.view, false, view);
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    const slotY = i => 7 + pitch * (i + .5);
    function include(mesh, y, up = 0) {
      for (let i = 0; i < 8; i++) {
        const x = (i & 1 ? mesh.max : mesh.min)[0];
        const v = (i & 2 ? mesh.max : mesh.min)[1] + y;
        const z = (i & 4 ? mesh.max : mesh.min)[2] + up;
        for (let j = 0; j < 3; j++) {
          const p = view[j] * x + view[3 + j] * v + view[6 + j] * z;
          min[j] = Math.min(min[j], p);
          max[j] = Math.max(max[j], p);
        }
      }
    }
    include(rack, 0);
    if (count) {
      include(board, slotY(0));
      include(board, slotY(count - 1));
      if (lifted >= 0) include(board, slotY(lifted), 60);
    }
    const fit = 1.8 * zoom / Math.max((max[0] - min[0]) / w, (max[1] - min[1]) / h);
    gl.uniform3f(uniforms.center, (min[0] + max[0]) / 2 - 2 * panX / fit,
      (min[1] + max[1]) / 2 + 2 * panY / fit, (min[2] + max[2]) / 2);
    gl.uniform3f(uniforms.scale, fit / w, fit / h, 1.98 / (max[2] - min[2]));
    const start = rack.vertices.length / 6;
    gl.uniform1f(uniforms.slot, 0);
    gl.uniform1f(uniforms.heightOffset, 0);
    gl.uniform3f(uniforms.tint, .06, .56, .55);
    gl.drawArrays(gl.TRIANGLES, 0, start);
    for (let i = 0; i < count; i++) {
      gl.uniform1f(uniforms.slot, slotY(i));
      gl.uniform1f(uniforms.heightOffset, i === lifted ? 60 : 0);
      gl.uniform3fv(uniforms.tint, colors[i % colors.length]);
      gl.drawArrays(gl.TRIANGLES, start, board.vertices.length / 6);
    }
  }

  function initialElevation() {
    // Look down into empty slots. Lower the camera when boards project past
    // the numbered front wall, so their bottom edges don't hide the labels.
    if (!count) return .39;
    return Math.min(.23, Math.atan2(6 * Math.cos(yaw), board.max[0] - 72));
  }

  function reset() {
    rotated = false;
    yaw = -.63;
    elevation = initialElevation();
    panX = panY = 0;
    zoom = 1;
    draw();
  }

  function magnify(factor, anchor) {
    const next = Math.max(.5, Math.min(5, zoom * factor));
    if (anchor) {
      const rect = canvas.getBoundingClientRect();
      const x = anchor.clientX - rect.left - rect.width / 2;
      const y = anchor.clientY - rect.top - rect.height / 2;
      panX = x + (panX - x) * next / zoom;
      panY = y + (panY - y) * next / zoom;
    }
    zoom = next;
    draw();
  }

  setup();
  const resize = new ResizeObserver(draw);
  resize.observe(canvas);
  canvas.tabIndex = 0;
  canvas.style.touchAction = 'none';
  canvas.style.cursor = 'grab';
  function on(type, fn) {
    canvas.addEventListener(type, fn, {signal: events.signal, passive: false});
  }
  on('webglcontextlost', e => e.preventDefault());
  on('webglcontextrestored', () => { setup(); draw(); });
  on('dblclick', reset);
  on('wheel', e => {
    e.preventDefault();
    magnify(Math.exp(-e.deltaY * (e.deltaMode ? .04 : .0015)), e);
  });
  on('pointerdown', e => {
    if (e.button !== 0 || pointers.size >= 2) return;
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, e);
    canvas.style.cursor = 'grabbing';
  });
  function release(e) {
    pointers.delete(e.pointerId);
    if (!pointers.size) canvas.style.cursor = 'grab';
  }
  on('lostpointercapture', release);
  on('pointerup', release);
  on('pointercancel', release);
  on('pointermove', e => {
    const last = pointers.get(e.pointerId);
    if (!last) return;
    const dx = e.clientX - last.clientX, dy = e.clientY - last.clientY;
    pointers.set(e.pointerId, e);
    if (pointers.size === 2) {
      const other = [...pointers.values()].find(p => p !== e);
      const distance = p => Math.hypot(p.clientX - other.clientX, p.clientY - other.clientY);
      if (distance(last) > 1) magnify(distance(e) / distance(last), other);
      return;
    }
    if (e.shiftKey) {
      panX += dx;
      panY += dy;
    } else {
      rotated = true;
      const speed = Math.PI / Math.min(canvas.clientWidth, canvas.clientHeight);
      yaw -= dx * speed;
      elevation += dy * speed;
    }
    draw();
  });
  on('keydown', e => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === 'ArrowLeft') yaw += .12;
    else if (e.key === 'ArrowRight') yaw -= .12;
    else if (e.key === 'ArrowUp') elevation += .12;
    else if (e.key === 'ArrowDown') elevation -= .12;
    else if (e.key === '+' || e.key === '=') return magnify(1.15);
    else if (e.key === '-') return magnify(1 / 1.15);
    else if (e.key === '0') return reset();
    else return;
    rotated = true;
    e.preventDefault();
    draw();
  });

  function dispose() {
    events.abort();
    resize.disconnect();
    pointers.clear();
    gl.deleteBuffer(buffer);
    gl.deleteProgram(program);
    board = rack = null;
    canvas.style.cursor = canvas.style.touchAction = '';
  }
  return {setModel, fill, reset, dispose};
}
