const $=id=>document.getElementById(id);
const imageInput=$('imageInput'), presetSelect=$('presetSelect');
const canvas=$('editorCanvas'), ctx=canvas.getContext('2d');
const canvasWrap=$('canvasWrap'), autoDetectBtn=$('autoDetectBtn');
const holeWidthInput=$('holeWidthInput'), holeHeightInput=$('holeHeightInput');
const fields=[...document.querySelectorAll('.controls input[type=number]')];
const optional=['screen_left_mm','screen_top_mm','mount_top_mm','mount_bottom_mm'];
const mounts={
  none:'只製作板身，可下載 SVG 或 STL。',
  clips:'左右各兩個背勾，僅輸出 STL。PLA 偏硬，請從上緣或下緣滑入，勿硬扳側扣。',
  strap:'左右各兩個穿帶孔，搭配鬆緊帶或魔鬼氈固定。請依帶寬預留穿帶空間。',
  ears:'沿用原版四個薄平耳，輸出時會左右鏡像。沒有背勾。'
};
let mount='clips', presets={}, saved=[];
let image=null, currentFile=null, holes=[], history=[];
let mode='select', view='model', selectedIndex=-1, lastAddedIndex=-1;
let dragStart=null, moveState=null, draftRect=null, snapGuides=[];
let viewer=null, buffers=[], exploded=false, lastQuery='', renderTimer, request;
let detecting=false, fileVersion=0;
const mm=n=>Number(n.toFixed(2));
const screenSize=()=>({width_mm:$('width_mm').valueAsNumber,height_mm:$('height_mm').valueAsNumber});
const setStatus=text=>$('status').textContent=text;

function readDesign(){
  // Even for presets, send the displayed values so case overrides and rotation are explicit.
  const data={preset:'custom',mount,printer:$('printer').value};
  if($('outer').checked)data.bezel_openings=$('bezel_openings').value;
  for(const input of fields){
    if(input.closest('[hidden]'))continue;
    if(input.value===''&&optional.includes(input.id)&&!input.validity.badInput)continue;
    if(input.value===''||!input.validity.valid){
      const name=input.parentElement.textContent.trim();
      throw new Error('請檢查'+name+'（'+input.min+'–'+input.max+' mm）');
    }
    data[input.id]=input.valueAsNumber;
  }
  return data;
}

function syncControls(){
  const clips=mount==='clips';
  if(clips)$('outer').checked=true;
  $('outer').disabled=clips;
  $('outerFields').hidden=!$('outer').checked;
  $('clipFields').hidden=!clips;
  $('earFields').hidden=mount!=='ears';
  $('strapFields').hidden=mount!=='strap';
  $('positions').hidden=mount==='none';
  $('mountNote').textContent=mounts[mount];
  document.querySelectorAll('[data-mount]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.mount===mount));
  $('diameterField').hidden=$('bezel_openings').value==='none';
  $('svgBtn').title=clips?'立體側扣僅能下載 STL':'下載平面切割圖';
  const {width_mm:w,height_mm:h}=screenSize();
  $('aspectWarning').hidden=!image||Math.abs(image.naturalWidth/image.naturalHeight/(w/h)-1)<.02;
  if(!image&&w>0&&h>0){
    const scale=1800/Math.max(w,h);
    canvas.width=Math.round(scale*w);
    canvas.height=Math.round(scale*h);
  }
  updateSelectedEditor();
  draw();
}

function applyPreset(){
  const key=presetSelect.value;
  if(key.startsWith('saved-')){
    const data=saved[Number(key.slice(6))].data;
    mount=data.mount;
    $('outer').checked=data.outer_width_mm!==undefined;
    $('bezel_openings').value=data.bezel_openings||'none';
    for(const input of fields)input.value=data[input.id]??input.defaultValue;
    $('printer').value=data.printer;
    $('offsets').open=data.screen_left_mm!=null||data.screen_top_mm!=null;
    $('positions').open=data.mount_top_mm!=null||data.mount_bottom_mm!=null;
  }else if(presets[key]){
    const p=presets[key];
    const portrait=$('width_mm').valueAsNumber < $('height_mm').valueAsNumber;
    $('width_mm').value=portrait?p.height_mm:p.width_mm;
    $('height_mm').value=portrait?p.width_mm:p.height_mm;
    $('outer_width_mm').value=p.body_mm[portrait?1:0];
    $('outer_height_mm').value=p.body_mm[portrait?0:1];
    $('clip_depth_mm').value=p.body_mm[2];
    $('bezel_openings').value='none';
    $('bezel_diameter_mm').value=['ipad-9','air-1','air-2','air-3'].includes(key)?15:6;
    optional.forEach(id=>$(id).value='');
  }else{
    $('width_mm').focus();
    $('width_mm').select();
  }
  syncControls();
}

function listProfiles(){
  presetSelect.querySelectorAll('[value^="saved-"]').forEach(o=>o.remove());
  saved.forEach((entry,i)=>presetSelect.add(new Option('已存 · '+entry.name,'saved-'+i)));
}
$('saveDevice').onclick=async()=>{
  try{
    const data=readDesign();
    await post('/api/preview',{...data,holes:[]});
    const name=prompt('裝置名稱（僅存在這個瀏覽器，不含截圖和孔位）');
    if(!name?.trim())return;
    const next=saved.filter(e=>e.name!==name.trim());
    if(next.length!==saved.length&&!confirm('要更新同名的裝置設定嗎？'))return;
    next.push({name:name.trim(),data});
    localStorage.setItem('keyguard.devices',JSON.stringify(next));
    saved=next;
    listProfiles();
    presetSelect.value='saved-'+(saved.length-1);
    setStatus('裝置已儲存在此瀏覽器');
  }catch(error){alert('無法儲存裝置。'+error.message);}
};
$('rotate').onclick=()=>{
  for(const [a,b] of [['width_mm','height_mm'],['outer_width_mm','outer_height_mm'],['screen_left_mm','screen_top_mm']]){
    [$(a).value,$(b).value]=[$(b).value,$(a).value];
  }
  const bezel=$('bezel_openings');
  if(bezel.value!=='none')bezel.value=bezel.value==='sides'?'ends':'sides';
  $('mount_top_mm').value=$('mount_bottom_mm').value='';
  syncControls();
  setStatus('已交換寬高，請確認孔位與固定位置');
};
presetSelect.onchange=applyPreset;
$('printer').onchange=syncControls;
$('outer').onchange=syncControls;
$('bezel_openings').onchange=syncControls;
for(const input of fields){
  input.step='any';
  input.oninput=()=>{
    if(['width_mm','height_mm'].includes(input.id))presetSelect.value='custom';
    syncControls();
  };
}
document.querySelectorAll('[data-mount]').forEach(button=>button.onclick=()=>{
  const previous=mount;
  mount=button.dataset.mount;
  if(mount==='ears'&&$('body_thickness_mm').value==='3')$('body_thickness_mm').value=5;
  if(previous==='ears'&&mount!=='ears'&&$('body_thickness_mm').value==='5')$('body_thickness_mm').value=3;
  syncControls();
});

async function post(url,body,signal){
  const response=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal});
  if(!response.ok){
    const error=await response.json().catch(()=>({}));
    throw new Error(typeof error.detail==='string'?error.detail:'無法產生模型，請檢查尺寸、孔位與固定方式');
  }
  return response;
}

function warn(message){
  $('printWarning').hidden=!message;
  $('printWarning').textContent=message||'';
}
function renderProblem(message){
  $('fit').textContent='請檢查設定';
  $('svgBtn').disabled=true;
  $('fit').classList.add('problem');
  $('stlBtn').disabled=true;
  $('assembly').hidden=true;
  $('outputSize').textContent='—';
  $('renderError').hidden=view==='source';
  $('renderError').textContent=message;
  warn(view==='source'?message:'');
}
function updateModel(){
  try{
    viewer??=createViewer($('modelCanvas'));
    viewer.setParts(buffers,exploded);
  }catch(error){
    $('modelViewBtn').disabled=true;
    $('explode').disabled=true;
    setStatus(error.message);
    setView('preview');
  }
}
function showPrint(data,printer){
  const n=data.parts.length;
  const bed=printer==='a1'?256:180;
  $('outputSize').textContent=data.size.map(mm).join(' × ')+' mm';
  $('fit').classList.toggle('problem',!!data.error);
  $('fit').textContent=data.error?'超出平台，無法分件':n===1?'可整片列印':'自動分為 '+n+' 片 · 各印一盤';
  $('assembly').hidden=n===1;
  $('stlBtn').disabled=!!data.error||detecting;
  $('svgBtn').disabled=mount==='clips'||detecting;
  $('explode').disabled=$('modelViewBtn').disabled;
  $('stlBtn').lastChild.textContent=n===1?'下載 STL':'下載 '+n+' 片 STL（ZIP）';
  $('partsList').textContent=data.parts.map((p,i)=>(i+1)+' · '+p.size.slice(0,2).map(mm).join(' × ')).join('　')+' mm';
  const close=data.parts.some(p=>Math.max(...p.size.slice(0,2))>bed-4);
  warn(data.error||(close?'接近平台邊緣。尺寸未計入裙邊或底邊，請在 Bambu Studio 確認可列印區域與擺放。':''));
  buffers=data.parts.map(p=>Uint8Array.from(atob(p.stl),ch=>ch.charCodeAt(0)).buffer);
  if(view==='model')updateModel();
}

// Debounce geometry updates and discard superseded results after rapid edits or device changes.
function schedulePrint(){
  if(dragStart||moveState)return;
  let body;
  try{body={...readDesign(),holes};}
  catch(error){
    lastQuery='';
    clearTimeout(renderTimer);
    request?.abort();
    renderProblem(error.message);
    return;
  }
  const key=JSON.stringify([view,body,detecting]);
  if(key===lastQuery)return;
  lastQuery=key;
  request?.abort();
  clearTimeout(renderTimer);
  $('renderError').hidden=true;
  $('renderError').textContent='';
  $('assembly').hidden=true;
  $('stlBtn').disabled=true;
  $('svgBtn').disabled=true;
  $('fit').textContent='計算排版中…';
  $('fit').classList.remove('problem');
  warn('');
  const controller=new AbortController();
  request=controller;
  const signal=controller.signal;
  renderTimer=setTimeout(async()=>{
    try{
      const jobs=[post('/api/print',body,signal).then(r=>r.json())];
      if(view==='preview')jobs.push(post('/api/preview',body,signal).then(r=>r.blob()));
      const [data,flat]=await Promise.all(jobs);
      if(signal.aborted)return;
      if(flat){
        const img=$('flatPreview');
        if(img.src)URL.revokeObjectURL(img.src);
        img.src=URL.createObjectURL(flat);
      }
      showPrint(data,body.printer);
    }catch(error){
      if(!signal.aborted){lastQuery='';renderProblem(error.message);}
    }
  },160);
}

function setView(next){
  view=next;
  for(const [key,id] of [['source','editorCanvas'],['model','modelCanvas'],['preview','flatPreview']]){
    $(key+'ViewBtn').setAttribute('aria-pressed',key===next);
    $(id).hidden=key!==next;
  }
  $('resetView').hidden=next!=='model';
  $('viewHint').textContent=next==='model'?'拖曳旋轉 · 滾輪或雙指縮放':
    next==='preview'?'正面投影 · 側扣背勾請至 3D 預覽確認':'亮起區域 · 拖曳編修孔位';
  dragStart=moveState=draftRect=null;
  snapGuides=[];
  draw();
}
$('resetView').onclick=()=>viewer?.reset();
$('explode').onclick=()=>{
  exploded=!exploded;
  $('explode').textContent=exploded?'組合檢視':'分開檢視';
  if(view!=='model')setView('model');
  else updateModel();
};
for(const key of ['source','preview','model'])$(key+'ViewBtn').onclick=()=>setView(key);

function draw(){
  $('holeCount').textContent=holes.length+' 個孔';
  $('undoBtn').disabled=!history.length||detecting;
  $('clearBtn').disabled=!holes.length||detecting;
  $('gridBtn').disabled=detecting;
  if(view==='source'){
    ctx.clearRect(0,0,canvas.width,canvas.height);
    if(image)ctx.drawImage(image,0,0,canvas.width,canvas.height);
    holes.forEach((h,i)=>drawHoleOverlay(h,i));
    if(draftRect)drawDraft(draftRect);
    drawSnapGuides();
  }
  if(!detecting)schedulePrint();
}
function drawHoleOverlay(h,i){
  const x=h.x*canvas.width;
  const y=h.y*canvas.height;
  const w=h.w*canvas.width;
  const hh=h.h*canvas.height;
  const active=i===selectedIndex||i===lastAddedIndex;
  ctx.save();
  ctx.fillStyle=active?'rgba(255,235,59,.25)':'rgba(0,0,0,.18)';
  ctx.fillRect(x,y,w,hh);
  ctx.lineWidth=Math.max(5,canvas.width/430);
  ctx.strokeStyle='rgba(0,0,0,.88)';
  ctx.strokeRect(x,y,w,hh);
  ctx.lineWidth=Math.max(2.5,canvas.width/850);
  ctx.strokeStyle=active?'#ffeb3b':'#ffffff';
  ctx.strokeRect(x,y,w,hh);
  const label=`${i+1}`;
  const fs=Math.max(15,canvas.width/92);
  ctx.font=`700 ${fs}px sans-serif`;
  const tw=ctx.measureText(label).width;
  const pad=6;
  const bx=x+5,by=y+5,bh=fs+pad*1.2,bw=tw+pad*2;
  ctx.fillStyle='rgba(0,0,0,.82)';
  ctx.fillRect(bx,by,bw,bh);
  ctx.fillStyle='#fff';
  ctx.fillText(label,bx+pad,by+fs+pad*.15);
  ctx.restore();
}

function drawDraft(h){
  const x=h.x*canvas.width,y=h.y*canvas.height,w=h.w*canvas.width,hh=h.h*canvas.height;
  ctx.save();
  ctx.setLineDash([14,9]);
  ctx.lineWidth=Math.max(4,canvas.width/480);
  ctx.strokeStyle='#ffeb3b';
  ctx.strokeRect(x,y,w,hh);
  ctx.restore();
}

function drawSnapGuides(){
  if(!snapGuides.length)return;
  ctx.save();
  ctx.setLineDash([10,8]);
  ctx.lineWidth=Math.max(2,canvas.width/1000);
  ctx.strokeStyle='#00a3ff';
  snapGuides.forEach(g=>{
    ctx.beginPath();
    if(g.type==='v'){
      const x=g.pos*canvas.width;
      ctx.moveTo(x,0);ctx.lineTo(x,canvas.height);
    }else{
      const y=g.pos*canvas.height;
      ctx.moveTo(0,y);ctx.lineTo(canvas.width,y);
    }
    ctx.stroke();
  });
  ctx.restore();
}

function point(evt){
  const r=canvas.getBoundingClientRect();
  return {
    x:Math.max(0,Math.min(1,(evt.clientX-r.left)/r.width)),
    y:Math.max(0,Math.min(1,(evt.clientY-r.top)/r.height))
  };
}

function pushHistory(){
  history.push({holes:structuredClone(holes),selectedIndex,lastAddedIndex});
  if(history.length>80)history.shift();
}

function restoreState(state){
  holes=state.holes;
  selectedIndex=state.selectedIndex;
  lastAddedIndex=state.lastAddedIndex;
  updateSelectedEditor();
  draw();
}

function hitIndex(p){
  for(let i=holes.length-1;i>=0;i--){
    const h=holes[i];
    if(p.x>=h.x&&p.x<=h.x+h.w&&p.y>=h.y&&p.y<=h.y+h.h)return i;
  }
  return -1;
}

function clampHole(h){
  h.w=Math.max(.001,Math.min(h.w,1));
  h.h=Math.max(.001,Math.min(h.h,1));
  h.x=Math.max(0,Math.min(1-h.w,h.x));
  h.y=Math.max(0,Math.min(1-h.h,h.y));
  return h;
}

function snapThreshold(){
  const r=canvas.getBoundingClientRect();
  return {x:9/Math.max(r.width,1),y:9/Math.max(r.height,1)};
}

function buildSnapTargets(skipIndex=-1){
  const xs=[0,1],ys=[0,1];
  holes.forEach((h,i)=>{
    if(i===skipIndex)return;
    xs.push(h.x,h.x+h.w,h.x+h.w/2);
    ys.push(h.y,h.y+h.h,h.y+h.h/2);
  });
  return {xs,ys};
}

function nearest(value,targets,threshold){
  let matched=null;
  let distance=threshold;
  for(const target of targets){
    const d=Math.abs(value-target);
    if(d<=distance){matched=target;distance=d;}
  }
  return matched;
}

function snapDrawRect(rect){
  const targets=buildSnapTargets();
  const t=snapThreshold();
  let left=rect.x,right=rect.x+rect.w,top=rect.y,bottom=rect.y+rect.h;
  const l=nearest(left,targets.xs,t.x);
  const r=nearest(right,targets.xs,t.x);
  const tt=nearest(top,targets.ys,t.y);
  const b=nearest(bottom,targets.ys,t.y);
  snapGuides=[];
  if(l!==null){left=l;snapGuides.push({type:'v',pos:l});}
  if(r!==null&&r>left+.002){right=r;snapGuides.push({type:'v',pos:r});}
  if(tt!==null){top=tt;snapGuides.push({type:'h',pos:tt});}
  if(b!==null&&b>top+.002){bottom=b;snapGuides.push({type:'h',pos:b});}
  return clampHole({x:left,y:top,w:right-left,h:bottom-top});
}

function snapMoveRect(rect,skipIndex){
  const targets=buildSnapTargets(skipIndex);
  const t=snapThreshold();
  const xEdges=[
    {value:rect.x,offset:0},
    {value:rect.x+rect.w/2,offset:rect.w/2},
    {value:rect.x+rect.w,offset:rect.w}
  ];
  const yEdges=[
    {value:rect.y,offset:0},
    {value:rect.y+rect.h/2,offset:rect.h/2},
    {value:rect.y+rect.h,offset:rect.h}
  ];
  let bestX=null,bestXDist=t.x;
  let bestY=null,bestYDist=t.y;
  xEdges.forEach(edge=>targets.xs.forEach(target=>{
    const d=Math.abs(edge.value-target);
    if(d<=bestXDist){bestXDist=d;bestX={target,offset:edge.offset};}
  }));
  yEdges.forEach(edge=>targets.ys.forEach(target=>{
    const d=Math.abs(edge.value-target);
    if(d<=bestYDist){bestYDist=d;bestY={target,offset:edge.offset};}
  }));
  snapGuides=[];
  let x=rect.x,y=rect.y;
  if(bestX){x=bestX.target-bestX.offset;snapGuides.push({type:'v',pos:bestX.target});}
  if(bestY){y=bestY.target-bestY.offset;snapGuides.push({type:'h',pos:bestY.target});}
  return clampHole({x,y,w:rect.w,h:rect.h});
}

function setMode(next){
  mode=next;
  ['draw','select','delete'].forEach(m=>{
    const id=m==='draw'?'drawModeBtn':m==='select'?'selectModeBtn':'deleteModeBtn';
    document.getElementById(id).classList.toggle('active',m===next);
  });
  const hints={
    draw:'拖曳新增孔位。接近既有孔位的邊緣或中心時會出現藍色對齊線並自動吸附。',
    select:'點孔位可調整大小；拖曳孔位時也會自動對齊。',
    delete:'直接點選不要的孔位即可刪除。'
  };
  document.getElementById('toolHint').textContent=hints[next];
  canvas.style.cursor=next==='delete'?'not-allowed':next==='select'?'move':'crosshair';
  snapGuides=[];
  draw();
}

function updateSelectedEditor(){
  const p=screenSize();
  const valid=!detecting&&selectedIndex>=0&&selectedIndex<holes.length&&
    p.width_mm>0&&p.height_mm>0&&$('width_mm').validity.valid&&$('height_mm').validity.valid;
  document.getElementById('selectedLabel').textContent=valid?`#${selectedIndex+1}`:'—';
  [holeWidthInput,holeHeightInput,document.getElementById('smallerBtn'),document.getElementById('largerBtn')].forEach(el=>el.disabled=!valid);
  if(valid&&p){
    holeWidthInput.value=(holes[selectedIndex].w*p.width_mm).toFixed(1);
    holeHeightInput.value=(holes[selectedIndex].h*p.height_mm).toFixed(1);
  }else{
    holeWidthInput.value='';
    holeHeightInput.value='';
  }
}

function resizeSelected(widthMm,heightMm){
  if(selectedIndex<0)return;
  const p=screenSize();
  if(!(p.width_mm>0&&p.height_mm>0)||!Number.isFinite(widthMm+heightMm))return;
  const h=holes[selectedIndex];
  const nw=Math.max(1,widthMm)/p.width_mm;
  const nh=Math.max(1,heightMm)/p.height_mm;
  const cx=h.x+h.w/2,cy=h.y+h.h/2;
  holes[selectedIndex]=clampHole({x:cx-nw/2,y:cy-nh/2,w:nw,h:nh});
  lastAddedIndex=selectedIndex;
  updateSelectedEditor();
  draw();
}

function openImagePicker(){imageInput.click();}

async function runAutoDetection(file,manual=false){
  const version=++fileVersion;
  detecting=true;
  setStatus('自動辨識中…');
  autoDetectBtn.disabled=true;
  request?.abort();
  clearTimeout(renderTimer);
  lastQuery='';
  $('fit').textContent='等待辨識…';
  $('assembly').hidden=true;
  $('stlBtn').disabled=true;
  $('svgBtn').disabled=true;
  updateSelectedEditor();
  draw();
  try{
    const form=new FormData();
    form.append('file',file);
    const response=await fetch('/api/detect',{method:'POST',body:form});
    if(!response.ok)throw new Error('無法辨識截圖');
    const result=await response.json();
    if(version!==fileVersion)return;
    if(!result.holes?.length){
      setStatus('未找到格線，可手動新增孔位');
      setMode('draw');
      return;
    }
    if(manual)pushHistory();
    holes=result.holes;
    selectedIndex=0;
    lastAddedIndex=-1;
    setMode('select');
    setStatus('自動辨識 '+holes.length+' 孔，請核對位置');
  }catch(error){
    if(version===fileVersion){
      setStatus('自動辨識失敗，可手動新增孔位');
      setMode('draw');
    }
  }finally{
    if(version===fileVersion){
      autoDetectBtn.disabled=detecting=false;
      syncControls();
    }
  }
}

async function loadImageFile(file){
  if(!file||!file.type.startsWith('image/')){
    setStatus('請選擇圖片檔');
    return;
  }
  const version=++fileVersion;
  const img=new Image();
  img.src=URL.createObjectURL(file);
  try{
    await img.decode();
    if(version!==fileVersion)return;
    currentFile=file;
    image=img;
    holes=[];
    history=[];
    selectedIndex=lastAddedIndex=-1;
    autoDetectBtn.hidden=false;
    canvas.width=img.naturalWidth;
    canvas.height=img.naturalHeight;
    setView('source');
    setMode('select');
    syncControls();
    await runAutoDetection(file);
  }catch(error){
    if(version===fileVersion){
      autoDetectBtn.disabled=detecting=false;
      setStatus('無法讀取圖片，請改用 PNG 或 JPG');
      syncControls();
    }
  }finally{URL.revokeObjectURL(img.src);}
}
canvas.addEventListener('pointerdown',e=>{
  if(detecting||!e.isPrimary||view!=='source')return;
  const p=point(e);
  if(mode==='draw'){
    dragStart=p;
    draftRect={x:p.x,y:p.y,w:0,h:0};
    canvas.setPointerCapture(e.pointerId);
    return;
  }
  const idx=hitIndex(p);
  if(mode==='delete'){
    if(idx<0)return;
    pushHistory();
    holes.splice(idx,1);
    selectedIndex=-1;
    lastAddedIndex=-1;
    updateSelectedEditor();
    draw();
    return;
  }
  if(mode==='select'){
    selectedIndex=idx;
    lastAddedIndex=idx;
    updateSelectedEditor();
    draw();
    if(idx>=0){
      moveState={start:p,original:structuredClone(holes[idx]),index:idx};
      canvas.setPointerCapture(e.pointerId);
    }
  }
});

canvas.addEventListener('pointermove',e=>{
  if(detecting||!e.isPrimary||view!=='source')return;
  const p=point(e);
  if(mode==='draw'&&dragStart){
    const raw={
      x:Math.min(dragStart.x,p.x),
      y:Math.min(dragStart.y,p.y),
      w:Math.abs(p.x-dragStart.x),
      h:Math.abs(p.y-dragStart.y)
    };
    draftRect=snapDrawRect(raw);
    draw();
  }
  if(mode==='select'&&moveState){
    const dx=p.x-moveState.start.x,dy=p.y-moveState.start.y;
    if(!moveState.moved){
      if(Math.abs(dx)+Math.abs(dy)<.001)return;
      pushHistory();
      moveState.moved=true;
    }
    const o=moveState.original;
    holes[moveState.index]=snapMoveRect({x:o.x+dx,y:o.y+dy,w:o.w,h:o.h},moveState.index);
    draw();
  }
});

canvas.addEventListener('pointerup',e=>{
  if(!e.isPrimary||detecting)return;
  if(mode==='draw'&&dragStart){
    const p=point(e);
    const raw={
      x:Math.min(dragStart.x,p.x),
      y:Math.min(dragStart.y,p.y),
      w:Math.abs(p.x-dragStart.x),
      h:Math.abs(p.y-dragStart.y)
    };
    const h=snapDrawRect(raw);
    dragStart=null;
    draftRect=null;
    snapGuides=[];
    if(h.w>.004&&h.h>.004){
      pushHistory();
      holes.push(h);
      selectedIndex=holes.length-1;
      lastAddedIndex=selectedIndex;
      updateSelectedEditor();
      setMode('select');
    }
    draw();
  }
  if(moveState){
    moveState=null;
    snapGuides=[];
    updateSelectedEditor();
    draw();
  }
});

canvas.addEventListener('pointercancel',()=>{
  dragStart=null;
  moveState=null;
  draftRect=null;
  snapGuides=[];
  draw();
});

$('replaceImageBtn').addEventListener('click',openImagePicker);
autoDetectBtn.addEventListener('click',()=>{if(currentFile)runAutoDetection(currentFile,true);});
canvasWrap.addEventListener('dragover',e=>{e.preventDefault();canvasWrap.classList.add('dragging');});
canvasWrap.addEventListener('dragleave',()=>canvasWrap.classList.remove('dragging'));
canvasWrap.addEventListener('drop',e=>{
  e.preventDefault();
  canvasWrap.classList.remove('dragging');
  const file=e.dataTransfer.files&&e.dataTransfer.files[0];
  if(file)loadImageFile(file);
});
imageInput.addEventListener('change',()=>{
  const file=imageInput.files[0];
  if(file)loadImageFile(file);
  imageInput.value='';
});

document.getElementById('clearBtn').onclick=()=>{
  if(!holes.length)return;
  pushHistory();
  holes=[];
  selectedIndex=-1;
  lastAddedIndex=-1;
  updateSelectedEditor();
  draw();
};
document.getElementById('undoBtn').onclick=()=>{if(history.length)restoreState(history.pop());};

holeWidthInput.addEventListener('change',()=>{
  if(selectedIndex<0)return;
  pushHistory();
  resizeSelected(parseFloat(holeWidthInput.value)||1,parseFloat(holeHeightInput.value)||1);
});
holeHeightInput.addEventListener('change',()=>{
  if(selectedIndex<0)return;
  pushHistory();
  resizeSelected(parseFloat(holeWidthInput.value)||1,parseFloat(holeHeightInput.value)||1);
});
document.getElementById('smallerBtn').onclick=()=>{
  if(selectedIndex<0)return;
  const p=screenSize(),h=holes[selectedIndex];
  pushHistory();
  resizeSelected(h.w*p.width_mm-.5,h.h*p.height_mm-.5);
};
document.getElementById('largerBtn').onclick=()=>{
  if(selectedIndex<0)return;
  const p=screenSize(),h=holes[selectedIndex];
  pushHistory();
  resizeSelected(h.w*p.width_mm+.5,h.h*p.height_mm+.5);
};

for(const key of ['draw','select','delete']){
  $(key+'ModeBtn').onclick=()=>{setView('source');setMode(key);};
}

function createGrid(){
  const {width_mm:w,height_mm:h}=screenSize();
  const nx=$('columns').valueAsNumber, ny=$('rows').valueAsNumber;
  const margin=$('margin').valueAsNumber, gap=$('gap').valueAsNumber;
  const dx=(w-2*margin+gap)/nx, dy=(h-2*margin+gap)/ny;
  if(!(dx-gap>=1&&dy-gap>=1))throw new Error('孔位過小，請減少欄列數、邊距或孔間距');
  return Array.from({length:nx*ny},(_,i)=>({
    x:(margin+i%nx*dx)/w,y:(margin+Math.floor(i/nx)*dy)/h,w:(dx-gap)/w,h:(dy-gap)/h
  }));
}
$('gridBtn').onclick=()=>{
  $('gridError').textContent='';
  $('gridDialog').showModal();
};
$('cancelGrid').onclick=()=>$('gridDialog').close();
$('gridForm').onsubmit=e=>{
  e.preventDefault();
  try{
    const next=createGrid();
    pushHistory();
    holes=next;
    selectedIndex=lastAddedIndex=-1;
    $('gridDialog').close();
    setStatus('已建立格線，請確認孔位');
    setMode('select');
    updateSelectedEditor();
    draw();
  }catch(error){$('gridError').textContent=error.message;}
};

async function download(svg){
  try{
    const response=await post(svg?'/api/export/svg':'/api/print?download=true',{...readDesign(),holes});
    const blob=await response.blob();
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download='aac-keyguard.'+(svg?'svg':blob.type==='application/zip'?'zip':'stl');
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }catch(error){alert(error.message);}
}
$('svgBtn').onclick=()=>download(true);
$('stlBtn').onclick=()=>download(false);

async function init(){
  try{
    const response=await fetch('/api/presets');
    if(!response.ok)throw new Error();
    presets=await response.json();
    for(const [key,p] of Object.entries(presets)){
      if(key==='ipad-7'||key==='ipad-8')continue;
      presetSelect.add(new Option(key==='ipad-9'?'iPad 7 / 8 / 9':p.label,key),presetSelect.querySelector('[value=custom]'));
    }
    try{
      const items=JSON.parse(localStorage.getItem('keyguard.devices'));
      if(Array.isArray(items))saved=items.filter(e=>e?.name&&Object.hasOwn(mounts,e.data?.mount));
    }catch(_){/* Local storage may be unavailable in a private browser. */}
    listProfiles();
    presetSelect.value='ipad-9';
    applyPreset();
  }catch(error){setStatus('無法載入預設裝置，請手動輸入');}
  holes=createGrid();
  setMode('select');
  setView('model');
  syncControls();
}
init();
