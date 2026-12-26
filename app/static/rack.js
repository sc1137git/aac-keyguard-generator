// The download and the preview share one STL. Edits invalidate both immediately.
function createRackDesigner(post) {
  const el = id => document.getElementById('rack' + id);
  const dialog = el('Dialog'), canvas = el('Canvas'), count = el('Count');
  const decode = value => Uint8Array.from(atob(value), ch => ch.charCodeAt(0)).buffer;
  let board, margin, viewer, timer, request, current, lifted = false;

  function notify(message) {
    el('Alert').textContent = message || '';
    el('Alert').hidden = !message;
  }

  function save(data, name) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([data], {type:'model/stl'}));
    link.download = name + '.stl';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }

  function invalidate() {
    clearTimeout(timer);
    request?.abort();
    current = null;
    lifted = false;
    el('Lift').hidden = true;
    count.disabled = el('Reset').disabled = el('Download').disabled = el('Gauge').disabled = true;
    canvas.style.visibility = 'hidden';
    el('Shown').textContent = '—';
    el('Dimensions').textContent = '';
    el('Space').hidden = true;
    notify('');
  }

  function fill() {
    const amount = viewer.fill(count.valueAsNumber, lifted);
    if (!amount) lifted = false;
    el('Lift').hidden = !amount;
    el('Lift').setAttribute('aria-pressed', lifted);
    el('Lift').textContent = lifted ? '放回第 ' + Math.ceil(amount / 2) + ' 片' : '試取一片';
    el('Shown').textContent = amount + ' 片';
    el('Caption').textContent = lifted ? '向上提 6 公分' :
      !amount ? '空架' : board ? '目前版面 · 同款試放' : '範例板 · 同款試放';
  }

  async function render(body) {
    request = new AbortController();
    const {signal} = request;
    try {
      const data = await (await post('/api/rack', body, signal)).json();
      if (signal.aborted) return;
      const stl = decode(data.stl);
      current = {body, stl, opening:data.opening};
      el('Download').disabled = el('Gauge').disabled = false;
      el('Dimensions').textContent = data.size.join(' × ') + ' mm　槽寬 ' + data.opening + ' mm';
      if (data.loaded) {
        const cm = mm => Math.ceil(mm) / 10;
        el('Space').textContent = (data.example ? '範例板' : '此板') + '放滿約 ' +
          data.loaded.map(cm).join(' × ') + ' 公分。取板需高 ' + cm(data.loaded[2] + 60) + ' 公分，另留握持空間。';
        el('Space').hidden = false;
      }
      notify(data.warning);
      try {
        viewer ??= createRackViewer(canvas);
        viewer.setModel(stl, data.board ? decode(data.board) : null, data.config);
        canvas.style.visibility = 'visible';
        el('Reset').disabled = false;
        count.disabled = !data.board;
        fill();
      } catch (error) {
        el('Caption').textContent = '無法顯示 3D';
        notify([data.warning, error.message].filter(Boolean).join(' '));
      }
    } catch (error) {
      if (signal.aborted) return;
      el('Caption').textContent = '請檢查尺寸';
      notify(error.message);
    }
  }

  function refresh() {
    invalidate();
    const printer = el('Printer').value;
    const slots = el('Slots');
    slots.querySelector('[value="9"]').disabled = printer === 'a1-mini';
    if (printer === 'a1-mini' && slots.value === '9') slots.value = '6';
    count.max = slots.value;
    el('Labels').href = '/static/labels.html?slots=' + slots.value;
    const thickness = el('Thickness').valueAsNumber, play = el('Play').valueAsNumber;
    if (!(thickness >= 2 && thickness <= 6 && play >= .6 && play <= 1.4)) {
      el('Caption').textContent = '請檢查尺寸';
      notify('支援板厚 2 至 6 mm，槽寬加量 0.6 至 1.4 mm。');
      return;
    }
    el('Caption').textContent = '正在建立收納架…';
    timer = setTimeout(() => render({
      board, printer, slots:Number(slots.value), thickness_mm:thickness,
      slot_play_mm:play, bed_margin_mm:margin
    }), 180);
  }

  el('Download').onclick = () => {
    if (current) save(current.stl, 'aac-rack-' + current.body.slots + '-slot-' + current.opening + 'mm');
  };
  el('Gauge').onclick = async () => {
    const item = current;
    if (!item) return;
    el('Gauge').disabled = true;
    try {
      const response = await post('/api/rack?gauge=true', {...item.body, board:null}, request.signal);
      const data = await response.blob();
      if (current === item) save(data, 'aac-rack-test-' + item.opening + 'mm');
    } catch (error) {
      if (current === item) notify(error.message);
    } finally {
      if (current === item) el('Gauge').disabled = false;
    }
  };
  for (const field of ['Printer', 'Slots', 'Thickness', 'Play']) el(field).oninput = refresh;
  el('Close').onclick = () => dialog.close();
  dialog.onclose = invalidate;
  el('Reset').onclick = () => viewer.reset();
  el('Lift').onclick = () => { lifted = !lifted; fill(); };
  count.oninput = () => { lifted = false; fill(); };

  return {
    open(design, printer, thickness, bedMargin) {
      board = design;
      margin = Number.isFinite(bedMargin) ? bedMargin : 0;
      el('Printer').value = printer;
      el('Thickness').value = Number.isFinite(thickness) ? thickness : 3;
      dialog.showModal();
      refresh();
    }
  };
}
