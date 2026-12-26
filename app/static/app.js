const $=id=>document.getElementById(id);
const imageInput=$('imageInput'), presetSelect=$('presetSelect');
const canvas=$('editorCanvas'), ctx=canvas.getContext('2d');
const canvasWrap=$('canvasWrap'), autoDetectBtn=$('autoDetectBtn');
const holeWidthInput=$('holeWidthInput'), holeHeightInput=$('holeHeightInput');
const fields=[...document.querySelectorAll('.controls input[type=number]')];
const optional=['screen_left_mm','screen_top_mm','mount_top_mm','mount_bottom_mm','pad_inset_mm'];
const mounts={
  quick:'四邊短擋片定位，另配薄型黏扣固定在殼邊。扶住機身，從空角鬆開黏扣再直提。請勿黏螢幕或提板搬機。',
  none:'只製作板身，可下載 SVG 或 STL。',
  clips:'左右背勾只限側向，上下仍可滑出。請沿槽滑入，勿硬扳或提著板身搬運。',
  strap:'左右各兩個穿帶孔，搭配鬆緊帶或魔鬼氈固定。請依帶寬預留穿帶空間。',
  ears:'沿用原版四個薄平耳，輸出時會左右鏡像。沒有背勾。'
};
let mount='quick', presets={}, saved=[];
let image=null, currentFile=null, holes=[], history=[];
let started=false, gridRegion=null, groups=null, no3d=false;
let mode='select', view='source', selectedIndex=-1, lastAddedIndex=-1;
let dragStart=null, moveState=null, draftRect=null, snapGuides=[];
let viewer=null, buffers=[], exploded=false, lastQuery='', renderTimer, request;
let detecting=false, fileVersion=0;
let deviceKey='', homeSide=null, sample=null, tablet=null, faceKey='';
const homeModels=['ipad-9','air-1','air-2','air-3'];
const singleHome=['right','bottom','left','top'];
const sideName={right:'右',bottom:'下',left:'左',top:'上'};
const showDevice=$('showDevice'), stage=$('tabletStage'), flatPreview=$('flatPreview');
const isHome=()=>singleHome.includes($('bezel_openings').value);
function rotateSide(side,clockwise){
  if(!side)return null;
  return singleHome[(singleHome.indexOf(side)+(clockwise?1:3))%4];
}
function hardware(){
  const side=homeSide;
  const portrait=$('width_mm').valueAsNumber<$('height_mm').valueAsNumber;
  const camera=side?rotateSide(rotateSide(side,true),true):
    deviceKey==='air-4-5'?(portrait?'top':'left'):deviceKey?(portrait?'right':'top'):null;
  const dist=$('home_inset_mm').valueAsNumber;
  return {side,camera,inset:Number.isFinite(dist)?dist:null,
    width:$('outer_width_mm').valueAsNumber,height:$('outer_height_mm').valueAsNumber,
    depth:$('clip_depth_mm').valueAsNumber||7.5};
}
function placeStage(){
  if(tablet&&!stage.hidden)placeTablet(tablet,canvasWrap,stage,canvas,flatPreview,showDevice.checked,view==='source');
}
new ResizeObserver(placeStage).observe(canvasWrap);
function refreshTablet(){
  stage.hidden=!started||view==='model';
  if(!started)return;
  let design;
  try{design=readDesign();}
  catch(_){return;} // Retain the last valid scale while typing.
  const hw=hardware();
  const key=JSON.stringify([design,hw,fileVersion,!!sample]);
  if(key!==faceKey){
    tablet=tabletGeometry(design,hw,$('tabletBase'));
    paintTablet(tablet,image||sample);
    faceKey=key;
  }
  flatPreview.hidden=(!showDevice.checked&&view!=='preview')||!holes.length||detecting||!flatPreview.hasAttribute('src');
  placeStage();
}
showDevice.onchange=()=>{lastQuery='';draw();};
const mm=n=>Number(n.toFixed(2));
const screenSize=()=>({width_mm:$('width_mm').valueAsNumber,height_mm:$('height_mm').valueAsNumber});
const setStatus=text=>$('status').textContent=text;

function readDesign(){
  // Even for presets, send the displayed values so case overrides and rotation are explicit.
  const data={preset:'custom',mount,printer:$('printer').value};
  if(image&&$('corner_guard_mm').value!==''){
    if(!$('corner_guard_mm').validity.valid)throw new Error('請將右下遮擋半徑設定在 0–25 mm');
    data.corner_guard_mm=$('corner_guard_mm').valueAsNumber;
  }
  if($('outer').checked)data.bezel_openings=$('bezel_openings').value;
  for(const input of fields){
    if(input.closest('[hidden]'))continue;
    if(input.value===''&&(optional.includes(input.id)||input.id==='home_inset_mm')&&!input.validity.badInput)continue;
    if(input.value===''||!input.validity.valid){
      const name=input.parentElement.textContent.trim();
      const unit=input.id==='stop_position_pct'?'%':' mm';
      throw new Error('請檢查'+name+'（'+input.min+'–'+input.max+unit+'）');
    }
    data[input.id]=input.valueAsNumber;
  }
  return data;
}

// A screenshot gives us the orientation, but several iPads share a resolution.
// Keep the chosen model and never overwrite a user's measured mounting positions.
function matchOrientation(){
  const {width_mm:w,height_mm:h}=screenSize();
  if(!image||!presets[presetSelect.value]||optional.some(id=>$(id).value!==''))return false;
  const ratio=image.naturalWidth/image.naturalHeight;
  if((ratio-1)*(w-h)>=0||Math.abs(ratio*w/h-1)>.12)return false;
  swapDimensions();
  return true;
}

function wrongOrientation(){
  if(!image)return false;
  const {width_mm:w,height_mm:h}=screenSize();
  const {naturalWidth:x,naturalHeight:y}=image;
  return (x-y)*(w-h)<0&&Math.abs(x/y/(w/h)-1)>.12;
}

function updateImageHint(w,h){
  const hint=$('aspectWarning');
  hint.hidden=true;
  if(!image||!(w>0&&h>0))return;
  const x=image.naturalWidth,y=image.naturalHeight;
  const matches=Array.from(presetSelect.options).filter(option=>{
    const p=presets[option.value];
    return p&&p.pixels[0]===Math.max(x,y)&&p.pixels[1]===Math.min(x,y);
  });
  const notes=[];
  if((x-y)*(w-h)<0){
    notes.push('截圖與裝置方向不同，請按「交換寬高」並核對螢幕位置。');
  }else if(Math.abs(x/y/(w/h)-1)>=.02){
    notes.push('截圖與螢幕比例不同，請確認使用全螢幕截圖，並核對亮起範圍。');
  }
  if(matches.length&&Math.abs(presets[matches[0].value].width_mm-Math.max(w,h))>.1){
    notes.push(`若為原始截圖，${x} × ${y} px 可能來自 ${matches.map(o=>o.text).join('、')}，請確認裝置尺寸。`);
  }
  hint.textContent=notes.join(' ');
  hint.hidden=!notes.length;
}

function syncControls(){
  const clips=mount==='clips',quick=mount==='quick';
  if(clips||quick)$('outer').checked=true;
  $('outer').disabled=clips||quick;
  $('locateFields').hidden=!clips&&!quick;
  $('quickFields').hidden=!quick;
  $('outerFields').hidden=!$('outer').checked;
  $('clipFields').hidden=!clips;
  $('earFields').hidden=mount!=='ears';
  $('strapFields').hidden=mount!=='strap';
  $('positions').hidden=mount==='none'||quick;
  $('mountNote').textContent=mounts[mount];
  document.querySelectorAll('[data-mount]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.mount===mount));
  const {width_mm:w,height_mm:h}=screenSize();
  for(const side of singleHome){
    const option=$('bezel_openings').querySelector('[value="'+side+'"]');
    option.disabled=!!deviceKey&&(!homeModels.includes(deviceKey)||
      (['right','left'].includes(side)!==(w>=h)));
  }
  const bezel=$('bezel_openings').value, single=isHome();
  $('diameterField').hidden=bezel==='none';
  $('homeField').hidden=!single;
  $('bezelSummary').textContent=bezel==='none'?'不開孔':single?'Home 在'+sideName[bezel]:'雙孔';
  $('homeHint').textContent=single?'孔位在亮區外。預設值依裸機邊框估算，請量測實機並用紙樣核對。':
    bezel==='none'?'板子會覆蓋機身邊框。':'兩側各開一孔，圓心在外框與亮區之間，請核對實機。';
  $('hardwareCount').textContent=!$('outer').checked||bezel==='none'?'':single?' ＋ 實體 Home（'+sideName[bezel]+'）':' ＋ 邊框雙孔';
  $('svgBtn').title=clips||quick?'立體扣具僅能下載 STL':'下載平面切割圖';
  updateImageHint(w,h);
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
    const profile=saved[Number(key.slice(6))];
    const data=profile.data;
    deviceKey=profile.deviceKey||'';
    homeSide=profile.homeSide||(singleHome.includes(data.bezel_openings)?data.bezel_openings:null);
    if(deviceKey&&!homeModels.includes(deviceKey))homeSide=null;
    mount=data.mount;
    $('outer').checked=data.outer_width_mm!==undefined;
    $('bezel_openings').value=data.bezel_openings||'none';
    for(const input of fields)input.value=data[input.id]??input.defaultValue;
    $('clip_depth_mm').value=data.clip_depth_mm??profile.depth??7.5;
    $('home_inset_mm').value=profile.inset??data.home_inset_mm??'';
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
    deviceKey=key;
    homeSide=homeModels.includes(key)?(portrait?'bottom':'right'):null;
    $('bezel_openings').value=homeSide||'none';
    $('home_inset_mm').value=homeSide?mm((p.body_mm[0]-p.width_mm)/4):'';
    $('bezel_diameter_mm').value=homeSide?15:6;
    optional.forEach(id=>$(id).value='');
  }else{
    deviceKey='';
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
    delete data.corner_guard_mm;
    await post('/api/preview',{...data,holes:[]});
    const name=prompt('裝置名稱（僅存在這個瀏覽器，不含截圖和孔位）');
    if(!name?.trim())return;
    const next=saved.filter(e=>e.name!==name.trim());
    if(next.length!==saved.length&&!confirm('要更新同名的裝置設定嗎？'))return;
    next.push({name:name.trim(),data,deviceKey,homeSide,depth:hardware().depth,inset:hardware().inset});
    localStorage.setItem('keyguard.devices',JSON.stringify(next));
    saved=next;
    listProfiles();
    presetSelect.value='saved-'+(saved.length-1);
    setStatus('裝置已儲存在此瀏覽器');
  }catch(error){alert('無法儲存裝置。'+error.message);}
};
function swapDimensions(){
  // Rotate clockwise into portrait and back anticlockwise. One old margin
  // becomes the opposite edge when the screen is off-centre.
  const {width_mm:w,height_mm:h}=screenSize();
  const clockwise=w>=h;
  const opposite=clockwise?'screen_top_mm':'screen_left_mm';
  const span=clockwise?$('outer_height_mm').valueAsNumber-h:$('outer_width_mm').valueAsNumber-w;
  const margin=$(opposite).valueAsNumber;
  if(Number.isFinite(span)&&margin>=0&&margin<=span)$(opposite).value=mm(span-margin);
  for(const [a,b] of [['width_mm','height_mm'],['outer_width_mm','outer_height_mm'],['screen_left_mm','screen_top_mm']]){
    [$(a).value,$(b).value]=[$(b).value,$(a).value];
  }
  const bezel=$('bezel_openings');
  homeSide=rotateSide(homeSide,clockwise);
  if(isHome())bezel.value=homeSide;
  else if(bezel.value!=='none')bezel.value=bezel.value==='sides'?'ends':'sides';
  $('mount_top_mm').value=$('mount_bottom_mm').value='';
}
$('rotate').onclick=()=>{
  swapDimensions();
  syncControls();
  setStatus('已交換寬高，請確認螢幕邊距、孔位與固定位置');
};
presetSelect.onchange=applyPreset;
$('printer').onchange=syncControls;
$('outer').onchange=syncControls;
$('bezel_openings').onchange=()=>{
  if($('bezel_openings').selectedOptions[0].disabled)$('bezel_openings').value='none';
  if(isHome())homeSide=$('bezel_openings').value;
  syncControls();
};
for(const input of fields){
  input.step='any';
  input.oninput=()=>{
    if(['width_mm','height_mm'].includes(input.id)){
      presetSelect.value='custom';
      deviceKey='';
    }
    syncControls();
  };
}
document.querySelectorAll('[data-mount]').forEach(button=>button.onclick=()=>{
  const previous=mount;
  mount=button.dataset.mount;
  $('slideRange').value=0;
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
  flatPreview.hidden=true;
  $('renderError').hidden=view==='source';
  $('renderError').textContent=message;
  warn(view==='source'?message:'');
}
function updateModel(){
  try{
    viewer??=createViewer($('modelCanvas'));
    viewer.setParts(buffers,exploded,showDevice.checked?tablet:null);
    slideDevice();
  }catch(error){
    no3d=true;
    $('modelViewBtn').disabled=true;
    $('explode').disabled=true;
    setStatus(error.message);
    setView('preview');
  }
}
function showPrint(data,printer){
  const n=data.parts.length;
  if(tablet&&data.quick)tablet.pads=data.quick.pads;
  if(n===1&&exploded){
    exploded=false;
    $('explode').textContent='分開檢視';
    updateSlideTools();
  }
  const bed=printer==='a1'?256:180;
  $('outputSize').textContent=data.size.map(mm).join(' × ')+' mm';
  $('fit').classList.toggle('problem',!!data.error);
  $('fit').textContent=data.error?'超出平台，無法分件':n===1?'可整片列印':'自動分為 '+n+' 片 · 各印一盤';
  $('assembly').hidden=n===1;
  $('stlBtn').disabled=!!data.error||detecting;
  $('svgBtn').disabled=mount==='clips'||mount==='quick'||detecting;
  $('explode').disabled=$('modelViewBtn').disabled;
  $('stlBtn').lastChild.textContent=n===1?'下載 STL':'下載 '+n+' 片 STL（ZIP）';
  $('partsList').textContent=data.parts.map((p,i)=>(i+1)+' · '+p.size.slice(0,2).map(mm).join(' × ')).join('　')+' mm';
  const close=data.parts.some(p=>Math.max(...p.size.slice(0,2))>bed-4);
  warn(data.error||(close?'接近平台邊緣。尺寸未計入裙邊或底邊，請在 Bambu Studio 確認可列印區域與擺放。':''));
  buffers=data.parts.map(p=>Uint8Array.from(atob(p.stl),ch=>ch.charCodeAt(0)).buffer);
  if(view==='model')updateModel();
}

// Debounce geometry updates and discard superseded results after rapid edits or device changes.
function outputDesign(){
  if(wrongOrientation())throw new Error('請先將裝置方向調成與截圖相同，再下載成品。');
  return {...readDesign(),holes:holes.map(({x,y,w,h})=>({x,y,w,h}))};
}

function schedulePrint(){
  if(dragStart||moveState)return;
  let body;
  try{body=outputDesign();}
  catch(error){
    lastQuery='';
    clearTimeout(renderTimer);
    request?.abort();
    renderProblem(error.message);
    return;
  }
  const key=JSON.stringify([view,body,detecting,showDevice.checked,faceKey]);
  if(key===lastQuery)return;
  lastQuery=key;
  request?.abort();
  clearTimeout(renderTimer);
  $('renderError').hidden=true;
  $('renderError').textContent='';
  // Keep the previous rows in place until the result arrives. Removing them
  // between taps resizes the editor under the user's finger.
  $('explode').disabled=true;
  $('stlBtn').disabled=true;
  $('svgBtn').disabled=true;
  $('fit').textContent='計算排版中…';
  $('fit').classList.remove('problem');
  const controller=new AbortController();
  request=controller;
  const signal=controller.signal;
  renderTimer=setTimeout(async()=>{
    try{
      const jobs=[post('/api/print',body,signal).then(r=>r.json())];
      if(view==='preview'||(view==='source'&&showDevice.checked)){
        jobs.push(post('/api/preview',body,signal).then(r=>r.text()));
      }
      const [data,flat]=await Promise.all(jobs);
      if(signal.aborted)return;
      if(flat){
        const img=$('flatPreview');
        if(img.src)URL.revokeObjectURL(img.src);
        const svg=showDevice.checked?flat.replace('fill="black"','fill="#127c79"'):flat;
        img.src=URL.createObjectURL(new Blob([svg],{type:'image/svg+xml'}));
        img.hidden=false;
      }
      showPrint(data,body.printer);
    }catch(error){
      if(!signal.aborted){lastQuery='';renderProblem(error.message);}
    }
  },160);
}

function setView(next){
  if(!holes.length||detecting)next='source';
  view=next;
  for(const [key,id] of [['source','editorCanvas'],['model','modelCanvas'],['preview','flatPreview']]){
    $(key+'ViewBtn').setAttribute('aria-pressed',key===next);
    $(id).hidden=key!==next;
  }
  if(next==='model'&&canvasWrap.classList.contains('enlarged'))toggleZoom();
  $('angles').hidden=next!=='model';
  $('slideRange').value=0;
  canvasWrap.classList.toggle('model',next==='model');
  $('viewHint').textContent=next==='model'?'拖曳旋轉 · 滾輪或雙指縮放':
    next==='preview'?'正面投影 · 擋片與背勾請至 3D 預覽確認':'亮起區域 · 拖曳編修孔位';
  dragStart=moveState=draftRect=null;
  snapGuides=[];
  draw();
}
function slideDevice(){
  if($('slideTools').hidden)$('slideRange').value=0;
  const amount=$('slideRange').valueAsNumber;
  $('slidePosition').textContent=amount?(mount==='quick'?'提起 ':'滑出 ')+amount+'%':'已套合';
  $('slideReset').disabled=amount===0;
  viewer?.slide(amount/100);
}
$('slideRange').oninput=slideDevice;
function seatDevice(){
  $('slideRange').value=0;
  slideDevice();
}
$('slideReset').onclick=seatDevice;
$('resetView').onclick=()=>{seatDevice();viewer?.reset();};
for(const pose of ['front','side','back'])$(pose+'View').onclick=()=>viewer?.[pose]();
$('explode').onclick=()=>{
  exploded=!exploded;
  updateSlideTools();
  $('explode').textContent=exploded?'組合檢視':'分開檢視';
  if(view!=='model')setView('model');
  else updateModel();
};
for(const key of ['source','preview','model'])$(key+'ViewBtn').onclick=()=>setView(key);

function toggleZoom(){
  const on=canvasWrap.classList.toggle('enlarged');
  $('zoomBtn').textContent=on?'縮回畫布':'放大核對';
  $('zoomBtn').setAttribute('aria-pressed',on);
}
$('zoomBtn').onclick=toggleZoom;
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&canvasWrap.classList.contains('enlarged')&&!$('gridDialog').open)toggleZoom();
});
$('corner_guard_mm').oninput=draw;

function updateSlideTools(){
  const quick=mount==='quick';
  $('slideTools').hidden=view!=='model'||!showDevice.checked||(!quick&&mount!=='clips')||exploded;
  $('motionLabel').textContent=quick?'快拆試裝':'側扣試裝';
  $('motionHint').textContent=quick?'橘色為殼邊黏扣位置，請實測扣合厚度和按鍵間隙。':'沿槽滑入，上下無止擋。請扶住機身。';
  $('slideRange').setAttribute('aria-label',quick?'提起導引板的比例':'滑出虛擬 iPad 的比例');
  $('slideReset').textContent=quick?'放回':'套回';
  if($('slideTools').hidden)$('slideRange').value=0;
}

function draw(){
  if(!dragStart&&!moveState)updateOverlapWarning();
  const empty=!holes.length;
  if((empty||wrongOrientation())&&view!=='source'){setView('source');return;}
  $('welcome').hidden=started;
  updateSlideTools();
  $('canvasToolbar').hidden=!started;
  canvas.hidden=!started||view!=='source';
  $('viewHint').hidden=$('counts').hidden=!started;
  if(!dragStart&&!moveState)refreshTablet();
  $('zoomBtn').hidden=!started||view==='model';
  $('imageTools').hidden=!image||detecting||view!=='source';
  $('toolbarField').hidden=!groups?.toolbar.length;
  $('keyboardField').hidden=!groups?.keyboard?.length;
  $('includeKeyboard').checked=!!groups?.includeKeyboard;
  $('dashedField').hidden=!groups?.dashed.length;
  if(groups){
    $('toolbarSelect').value=groups.type;
    $('toolbarSelect').querySelector('[value="keys"]').hidden=groups.toolbar.length<2;
    $('includeDashed').checked=groups.includeDashed;
  }
  $('modelViewBtn').disabled=empty||detecting||no3d||wrongOrientation();
  $('previewViewBtn').disabled=empty||detecting||wrongOrientation();
  $('templateBtn').disabled=empty||detecting||wrongOrientation();
  $('sampleBtn').disabled=detecting;
  $('holeCount').textContent=holes.length+' 個孔';
  $('undoBtn').disabled=!history.length||detecting;
  $('clearBtn').disabled=!holes.length||detecting;
  $('gridBtn').disabled=detecting;
  if(view==='source'){
    ctx.clearRect(0,0,canvas.width,canvas.height);
    if(image||sample)ctx.drawImage(image||sample,0,0,canvas.width,canvas.height);
    if(image&&$('mask').checked&&!empty){
      // Cut the windows out of the mask and put the source image behind it.
      ctx.fillStyle='#213c48';
      ctx.fillRect(0,0,canvas.width,canvas.height);
      for(const h of holes)ctx.clearRect(h.x*canvas.width,h.y*canvas.height,h.w*canvas.width,h.h*canvas.height);
      ctx.globalCompositeOperation='destination-over';
      ctx.drawImage(image,0,0,canvas.width,canvas.height);
      ctx.globalCompositeOperation='source-over';
    }else holes.forEach((h,i)=>drawHoleOverlay(h,i));
    const r=$('corner_guard_mm').valueAsNumber, size=screenSize();
    if(image&&r>0&&r<=25&&size.width_mm>0&&size.height_mm>0){
      ctx.fillStyle='#213c48';
      ctx.beginPath();
      ctx.moveTo(canvas.width,canvas.height);
      ctx.ellipse(canvas.width,canvas.height,r*canvas.width/size.width_mm,r*canvas.height/size.height_mm,
                  0,Math.PI,Math.PI*1.5);
      ctx.fill();
    }
    if(draftRect)drawDraft(draftRect);
    drawSnapGuides();
  }
  if(empty||detecting){
    lastQuery='';
    clearTimeout(renderTimer);
    request?.abort();
    $('fit').classList.remove('problem');
    $('fit').textContent=detecting?'等待辨識…':started?'尚無孔位':'等待上傳';
    $('outputSize').textContent='—';
    $('assembly').hidden=$('renderError').hidden=true;
    $('svgBtn').disabled=$('stlBtn').disabled=true;
    $('stlBtn').lastChild.textContent='下載 STL';
    warn('');
  }else schedulePrint();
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
  history.push(structuredClone({holes,selectedIndex,lastAddedIndex,groups}));
  if(history.length>80)history.shift();
}

function restoreState(state){
  holes=state.holes;
  groups=state.groups;
  setStatus('已復原孔位');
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

function touching(a,b){
  const eps=1e-9;
  return a.x<=b.x+b.w+eps&&b.x<=a.x+a.w+eps&&a.y<=b.y+b.h+eps&&b.y<=a.y+a.h+eps;
}

function updateOverlapWarning(){
  const warning=$('overlapWarning');
  if(!warning)return;
  for(let i=0;i<holes.length;i++){
    for(let j=i+1;j<holes.length;j++){
      if(touching(holes[i],holes[j])){
        warning.textContent=`第 ${i+1}、${j+1} 孔相接或重疊，匯出時可能合併。若需保留隔板，請縮小或移動孔位。`;
        warning.hidden=false;
        return;
      }
    }
  }
  warning.hidden=true;
}

function snapThreshold(){
  const r=canvas.getBoundingClientRect();
  const {width_mm:w,height_mm:h}=screenSize();
  // A fixed pixel distance can span several millimetres on a small tablet.
  return {x:Math.min(6/r.width,.7/w),y:Math.min(6/r.height,.7/h)};
}

function safeSnap(raw,snapped,skipIndex=-1){
  const candidate=clampHole(snapped);
  if(snapGuides.length&&holes.some((hole,i)=>i!==skipIndex&&touching(candidate,hole))){
    snapGuides=[];
    return clampHole(raw);
  }
  return candidate;
}

function buildSnapTargets(skipIndex=-1){
  const xs=[],ys=[];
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
  snapGuides=[];
  if($('snapEnabled')?.checked===false)return clampHole(rect);
  const targets=buildSnapTargets();
  const t=snapThreshold();
  let left=rect.x,right=rect.x+rect.w,top=rect.y,bottom=rect.y+rect.h;
  const l=nearest(left,targets.xs,t.x);
  const r=nearest(right,targets.xs,t.x);
  const tt=nearest(top,targets.ys,t.y);
  const b=nearest(bottom,targets.ys,t.y);
  if(l!==null){left=l;snapGuides.push({type:'v',pos:l});}
  if(r!==null&&r>left+.002){right=r;snapGuides.push({type:'v',pos:r});}
  if(tt!==null){top=tt;snapGuides.push({type:'h',pos:tt});}
  if(b!==null&&b>top+.002){bottom=b;snapGuides.push({type:'h',pos:b});}
  return safeSnap(rect,{x:left,y:top,w:right-left,h:bottom-top});
}

function snapMoveRect(rect,skipIndex){
  snapGuides=[];
  if($('snapEnabled')?.checked===false)return clampHole(rect);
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
  let x=rect.x,y=rect.y;
  if(bestX){x=bestX.target-bestX.offset;snapGuides.push({type:'v',pos:bestX.target});}
  if(bestY){y=bestY.target-bestY.offset;snapGuides.push({type:'h',pos:bestY.target});}
  return safeSnap(rect,{x,y,w:rect.w,h:rect.h},skipIndex);
}

function setMode(next){
  mode=next;
  $('barBtn').textContent=mode==='bar'?'取消框選':'框選溝通列';
  $('barBtn').setAttribute('aria-pressed',mode==='bar');
  $('regionBtn').textContent=mode==='region'?'取消框選':'框選格線範圍';
  $('regionBtn').setAttribute('aria-pressed',mode==='region');
  if(view==='source')$('viewHint').textContent=mode==='bar'?'拖曳框住整條溝通列':mode==='region'?'拖曳框住按鈕區，框外孔位將保留':'亮起區域 · 拖曳編修孔位';
  ['draw','select','delete'].forEach(m=>{
    const id=m==='draw'?'drawModeBtn':m==='select'?'selectModeBtn':'deleteModeBtn';
    document.getElementById(id).classList.toggle('active',m===next);
  });
  const hints={
    draw:'拖曳新增孔位。啟用吸附後，藍線會標示對齊的邊緣或中心。',
    select:'點選孔位可調整大小。拖曳移動時，可關閉吸附以微調位置。',
    bar:'從溝通列一角拖到對角，取代原本的溝通列孔位。',
    region:'拖曳框住整個按鈕區，再輸入欄數和列數。框外孔位將保留。',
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
  holes[selectedIndex]=clampHole({...h,x:cx-nw/2,y:cy-nh/2,w:nw,h:nh});
  lastAddedIndex=selectedIndex;
  updateSelectedEditor();
  draw();
}

function openImagePicker(){imageInput.click();}

function groupedHoles(kind, boxes){
  return boxes.map(box=>({...box,kind}));
}

function changeGroup(kind, boxes){
  pushHistory();
  holes=holes.filter(h=>h.kind!==kind);
  const add=groupedHoles(kind,boxes);
  if(kind==='toolbar')holes.unshift(...add);
  else holes.push(...add);
  selectedIndex=lastAddedIndex=-1;
  updateSelectedEditor();
  setStatus('已調整開孔，請核對位置');
}

function toolbarBoxes(boxes,type){
  if(type==='none')return [];
  if(type==='long'&&boxes.length>1){
    const x=Math.min(...boxes.map(b=>b.x)),y=Math.min(...boxes.map(b=>b.y));
    boxes=[{x,y,w:Math.max(...boxes.map(b=>b.x+b.w))-x,h:Math.max(...boxes.map(b=>b.y+b.h))-y}];
  }
  return boxes;
}
$('toolbarSelect').onchange=()=>{
  if(!groups)return;
  const type=$('toolbarSelect').value;
  changeGroup('toolbar',toolbarBoxes(groups.toolbar,type));
  groups.type=type;
  draw();
};
$('includeKeyboard').onchange=()=>{
  if(!groups?.keyboard)return;
  const include=$('includeKeyboard').checked;
  changeGroup('keyboard',include?groups.keyboard:[]);
  groups.includeKeyboard=include;
  setStatus(include?'鍵盤已開孔，請確認語言和鍵盤位置不會改變':'鍵盤未開孔，請先確認換頁時的使用需求');
  draw();
};
$('includeDashed').onchange=()=>{
  if(!groups)return;
  const include=$('includeDashed').checked;
  changeGroup('dashed',include?groups.dashed:[]);
  groups.includeDashed=include;
  draw();
};
$('mask').onchange=draw;

async function runAutoDetection(file,manual=false){
  const version=++fileVersion;
  detecting=true;
  setView('source');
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
      setStatus('未找到按鈕，請框選格線範圍或手動新增');
      setMode('draw');
      return;
    }
    if(manual)pushHistory();
    const {toolbar_holes:nt=0,dashed_holes:nd=0,bottom_holes:nb=0,side_holes:ns=0,keyboard_holes:nk=0}=result.info||{};
    const end=result.holes.length-nd-nk;
    groups={toolbar:result.holes.slice(0,nt),keyboard:result.holes.slice(end,end+nk),
      includeKeyboard:false,dashed:result.holes.slice(end+nk),
      type:'long',includeDashed:true};
    holes=[...groupedHoles('toolbar',toolbarBoxes(groups.toolbar,groups.type)),...result.holes.slice(nt,end),
           ...groupedHoles('dashed',groups.dashed)];
    selectedIndex=0;
    lastAddedIndex=-1;
    setMode('select');
    const summary=[(end-nt-nb-ns)+' 個按鈕'];
    if(nt)summary.push(holes[0].w>.6?'溝通列 1 個長孔':'上方 1 孔');
    if(nb)summary.push('下方 '+nb+' 孔');
    if(ns)summary.push('側邊 '+ns+' 孔');
    if(nd)summary.push(nd+' 個虛線格');
    if(nk)summary.push('鍵盤 '+nk+' 鍵尚未開孔');
    setStatus(summary.join(' ＋ ')+'，請核對位置');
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
  detecting=true;
  autoDetectBtn.disabled=true;
  setStatus('讀取圖片中…');
  draw();
  const img=new Image();
  img.src=URL.createObjectURL(file);
  try{
    await img.decode();
    if(version!==fileVersion)return;
    currentFile=file;
    image=img;
    sample=null;
    started=true;
    groups=gridRegion=null;
    $('mask').checked=false;
    $('corner_guard_mm').value=0;
    matchOrientation();
    holes=[];
    history=[];
    selectedIndex=lastAddedIndex=-1;
    autoDetectBtn.hidden=false;
    const scale=Math.max(1,1600/Math.max(img.naturalWidth,img.naturalHeight));
    canvas.width=Math.round(img.naturalWidth*scale);
    canvas.height=Math.round(img.naturalHeight*scale);
    setView('source');
    setMode('select');
    syncControls();
    await runAutoDetection(file);
  }catch(error){
    if(version===fileVersion){
      autoDetectBtn.disabled=detecting=false;
      setStatus('未載入新圖片，請改用 PNG 或 JPG');
      syncControls();
    }
  }finally{URL.revokeObjectURL(img.src);}
}
canvas.addEventListener('pointerdown',e=>{
  if(detecting||!e.isPrimary||view!=='source')return;
  const p=point(e);
  if(mode==='draw'||mode==='region'||mode==='bar'){
    dragStart=p;
    draftRect={x:p.x,y:p.y,w:0,h:0};
    canvas.setPointerCapture(e.pointerId);
    return;
  }
  const idx=hitIndex(p);
  if(mode==='delete'){
    if(idx<0)return;
    pushHistory();
    const [removed]=holes.splice(idx,1);
    if(groups&&removed.kind==='toolbar'&&!holes.some(h=>h.kind==='toolbar'))groups.type='none';
    if(groups&&removed.kind==='keyboard'&&!holes.some(h=>h.kind==='keyboard'))groups.includeKeyboard=false;
    if(groups&&removed.kind==='dashed'&&!holes.some(h=>h.kind==='dashed'))groups.includeDashed=false;
    setStatus('已刪除孔位，可復原');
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
  if((mode==='draw'||mode==='region'||mode==='bar')&&dragStart){
    const raw={
      x:Math.min(dragStart.x,p.x),
      y:Math.min(dragStart.y,p.y),
      w:Math.abs(p.x-dragStart.x),
      h:Math.abs(p.y-dragStart.y)
    };
    draftRect=mode==='region'?raw:snapDrawRect(raw);
    draw();
  }
  if(mode==='select'&&moveState){
    const dx=p.x-moveState.start.x,dy=p.y-moveState.start.y;
    if(!moveState.moved){
      if(Math.abs(dx)+Math.abs(dy)<.001)return;
      setStatus('已調整孔位，可復原');
      pushHistory();
      moveState.moved=true;
    }
    const o=moveState.original;
    holes[moveState.index]={...o,...snapMoveRect({x:o.x+dx,y:o.y+dy,w:o.w,h:o.h},moveState.index)};
    draw();
  }
});

canvas.addEventListener('pointerup',e=>{
  if(!e.isPrimary||detecting)return;
  if((mode==='draw'||mode==='region'||mode==='bar')&&dragStart){
    const p=point(e);
    const raw={
      x:Math.min(dragStart.x,p.x),
      y:Math.min(dragStart.y,p.y),
      w:Math.abs(p.x-dragStart.x),
      h:Math.abs(p.y-dragStart.y)
    };
    const h=mode==='region'?raw:snapDrawRect(raw);
    dragStart=null;
    draftRect=null;
    snapGuides=[];
    if(mode==='region'){
      if(h.w>.02&&h.h>.02)openGrid(h);
      draw();
      return;
    }
    if(h.w>.004&&h.h>.004){
      if(mode==='bar'){
        changeGroup('toolbar',[h]);
        groups={...groups,dashed:groups?.dashed||[],toolbar:[h],type:'long'};
        selectedIndex=lastAddedIndex=0;
        updateSelectedEditor();
        setMode('select');
        return;
      }
      pushHistory();
      holes.push(h);
      setStatus('已新增孔位，可復原');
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

$('welcome').onclick=e=>{
  if(!e.target.closest('#sampleBtn'))openImagePicker();
};
$('sampleBtn').onclick=()=>{
  try{
    // Cancelling the grid dialog must not change the built-in example.
    const settings=['columns','rows','margin','gap'].map($);
    const previous=settings.map(input=>input.value);
    try{
      settings.forEach((input,i)=>input.value=[4,3,6,5][i]);
      holes=gridWithBar();
    }finally{settings.forEach((input,i)=>input.value=previous[i]);}
    sample=sampleScreen(holes);
    started=true;
    setStatus('4 × 3 範例含溝通列，可上傳截圖取代');
    setView('model');
  }catch(error){setStatus(error.message);}
};
document.addEventListener('paste',e=>{
  const file=Array.from(e.clipboardData?.files||[]).find(item=>item.type.startsWith('image/'));
  if(file){e.preventDefault();loadImageFile(file);}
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
  groups=null;
  setStatus('已清空，可復原或重新建立');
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
  $(key+'ModeBtn').onclick=()=>{started=true;setView('source');setMode(key);};
}

function createGrid(region={x:0,y:0,w:1,h:1}){
  const {width_mm:w,height_mm:h}=screenSize();
  const nx=$('columns').valueAsNumber, ny=$('rows').valueAsNumber;
  const margin=$('margin').valueAsNumber, gap=$('gap').valueAsNumber;
  const dx=(region.w*w-2*margin+gap)/nx, dy=(region.h*h-2*margin+gap)/ny;
  if(!(dx-gap>=1&&dy-gap>=1))throw new Error('孔位過小，請減少欄列數、邊距或孔間距');
  return Array.from({length:nx*ny},(_,i)=>({
    x:region.x+(margin+i%nx*dx)/w,y:region.y+(margin+Math.floor(i/nx)*dy)/h,w:(dx-gap)/w,h:(dy-gap)/h
  }));
}
function gridWithBar(){
  const {width_mm:w,height_mm:h}=screenSize();
  const mx=$('margin').valueAsNumber/w,my=$('margin').valueAsNumber/h;
  const start=.15;
  if(start-my<1/h)throw new Error('溝通列空間不足，請減少邊距');
  const bar={x:mx,y:my,w:1-2*mx,h:start-my,kind:'toolbar'};
  return [bar,...createGrid({x:0,y:start,w:1,h:1-start})];
}
$('gridBtn').onclick=()=>openGrid(null);
$('barBtn').onclick=()=>{
  $('mask').checked=false;
  setMode(mode==='bar'?'select':'bar');
};
$('regionBtn').onclick=()=>{
  $('mask').checked=false;
  setMode(mode==='region'?'select':'region');
};
function openGrid(region){
  gridRegion=region;
  $('gridBarField').hidden=!!region;
  if(!region&&image)$('gridBar').checked=!!groups?.toolbar?.length;
  $('gridScope').textContent=region?'只取代框內的孔位，保留框外的工具列和按鈕。':'在整個亮起範圍建立格線，取代原有孔位。';
  $('margin').value=region?1.5:6;
  $('gap').value=region?3:5;
  $('gridError').textContent='';
  $('gridDialog').showModal();
}
$('gridDialog').onclose=()=>{if(mode==='region')setMode('select');};
$('cancelGrid').onclick=()=>$('gridDialog').close();
$('gridForm').onsubmit=e=>{
  e.preventDefault();
  try{
    const next=!gridRegion&&$('gridBar').checked?gridWithBar():createGrid(gridRegion||undefined);
    pushHistory();
    if(gridRegion){
      const r=gridRegion;
      const keep=holes.filter(h=>h.x+h.w<=r.x||r.x+r.w<=h.x||h.y+h.h<=r.y||r.y+r.h<=h.y);
      holes=[...keep,...next];
      if(groups){
        if(groups.includeKeyboard)groups.keyboard=keep.filter(h=>h.kind==='keyboard');
        groups.dashed=keep.filter(h=>h.kind==='dashed');
        groups.toolbar=keep.filter(h=>h.kind==='toolbar');
        groups.type=groups.toolbar.length>1?'keys':'long';
      }
    }else{
      holes=next;
      groups=next[0]?.kind==='toolbar'?{toolbar:[next[0]],dashed:[],type:'long',includeDashed:false}:null;
    }
    started=true;
    setView('source');
    selectedIndex=lastAddedIndex=-1;
    $('gridDialog').close();
    setStatus('已建立格線，請確認孔位');
    setMode('select');
    updateSelectedEditor();
    draw();
  }catch(error){$('gridError').textContent=error.message;}
};

async function download(kind){
  try{
    const trial=kind==='corner';
    if(!trial&&(!holes.length||detecting))return;
    const url={corner:'/api/fit-corner',svg:'/api/export/svg',stl:'/api/print?download=true',template:'/api/template'}[kind];
    const response=await post(url,trial?readDesign():outputDesign());
    const blob=await response.blob();
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download=trial?'aac-trial-corner.stl':kind==='template'?'aac-keyguard-1-to-1.svg':'aac-keyguard.'+(blob.type==='application/zip'?'zip':kind);
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }catch(error){alert(error.message);}
}
$('cornerBtn').onclick=()=>download('corner');
$('templateBtn').onclick=()=>download('template');
$('svgBtn').onclick=()=>download('svg');
$('stlBtn').onclick=()=>download('stl');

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
  setMode('select');
  setView('source');
  syncControls();
  if(new URLSearchParams(location.search).get('rack')==='1')openRack();
  else if(new URLSearchParams(location.search).get('demo')==='1'&&!started&&!detecting){
    $('sampleBtn').click();
    $('slideRange').value=45;
  }
}
function openRack(){
  let board=null;
  if(holes.length&&!detecting){
    try{board=outputDesign();}catch(_){/* Unfinished measurements use the built-in example. */}
  }
  rackDesigner.open(board,$('printer').value,$('body_thickness_mm').valueAsNumber,$('bed_margin_mm').valueAsNumber);
}
const rackDesigner=createRackDesigner(post);
$('rackBtn').onclick=openRack;
init();
