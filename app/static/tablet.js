// All coordinates here use the same millimetres as the unmirrored front of the plate.
// The tablet is a reference surface only. Its pixels never go into a print request.
function tabletGeometry(d, hardware, face) {
  const sw=d.width_mm, sh=d.height_mm;
  const outer=d.outer_width_mm!=null;
  const width=outer?d.outer_width_mm:Math.max(sw, hardware.width||sw);
  const height=outer?d.outer_height_mm:Math.max(sh, hardware.height||sh);
  const left=d.screen_left_mm??(width-sw)/2, top=d.screen_top_mm??(height-sh)/2;
  const plateWidth=outer?width:sw, plateHeight=outer?height:sh;
  const extension={quick:d.clearance_mm+2,clips:d.clearance_mm+d.clip_wall_mm,strap:12,ears:d.ear_extension_mm??16,none:0}[d.mount];
  return {
    width,height,sw,sh,left,top,plateWidth,plateHeight,extension,
    extensionY:d.mount==='quick'?extension:0,
    liftOff:d.mount==='quick',padGap:d.mount==='quick'?d.pad_thickness_mm-1:0,
    x:outer?0:-left,y:outer?0:-top,
    z:d.body_thickness_mm+.02+(d.mount==='quick'?d.pad_thickness_mm-1:0),depth:hardware.depth-.02,
    radius:Math.min(hardware.side?9:12,width/4,height/4),
    mirrorWidth:d.mount==='ears'?plateWidth:null,face,hardware
  };
}

function paintTablet(t, picture) {
  const {width:w,height:h,face,sw,sh,left,top,radius,hardware}=t;
  const scale=2048/Math.max(w,h);
  face.width=Math.round(w*scale);
  face.height=Math.round(h*scale);
  const g=face.getContext('2d');
  g.scale(face.width/w,face.height/h);
  function rect(x,y,w,h,r,fill){
    g.fillStyle=fill;
    g.beginPath();
    g.roundRect(x,y,w,h,r);
    g.fill();
  }
  const edge=g.createLinearGradient(0,0,w,h);
  ['#69737f','#eff3f8','#929dad','#d8e2ea','#718193'].forEach((c,i)=>edge.addColorStop(i/4,c));
  rect(0,0,w,h,radius,edge);
  rect(.7,.7,w-1.4,h-1.4,radius-.7,'#101620');
  const {side,camera,inset}=hardware;
  function circle(which,dist,r,color){
    const x=which==='left'?left-dist:which==='right'?left+sw+dist:left+sw/2;
    const y=which==='top'?top-dist:which==='bottom'?top+sh+dist:top+sh/2;
    g.fillStyle=color;
    g.beginPath();
    g.arc(x,y,r,0,Math.PI*2);
    g.fill();
  }
  const margin={left,top,right:w-left-sw,bottom:h-top-sh};
  if(side){
    const dist=inset??margin[side]/2;
    circle(side,dist,5.55,edge);
    circle(side,dist,4.9,'#090c11');
    circle(side,dist,4.6,'#202933');
  }
  if(camera){
    const dist=(side&&inset!=null)?inset:margin[camera]/2;
    circle(camera,dist,1.55,'#030509');
    circle(camera,dist,.86,'#324963');
    circle(camera,dist,.45,'#172339');
  }
  // Limit the screenshot to the illuminated area. A case adds space outside it.
  g.fillStyle='#f1f5fc';
  g.fillRect(left,top,sw,sh);
  if(picture)g.drawImage(picture,left,top,sw,sh);
}

// Position the editing layer in exactly the active area. Pointer coordinates
// remain relative to the screenshot regardless of case size, mounting or zoom.
function placeTablet(t, wrap, stage, editor, projection, device, editing){
  const {width,height,sw,sh,left,top,plateWidth,plateHeight,extension,extensionY,x,y,face}=t;
  const screenX=x+left,screenY=y+top;
  const minX=device?Math.min(-extension,x):editing?screenX:-extension;
  const minY=device?Math.min(-extensionY,y):editing?screenY:-extensionY;
  const maxX=device?Math.max(plateWidth+extension,x+width):editing?screenX+sw:plateWidth+extension;
  const maxY=device?Math.max(plateHeight+extensionY,y+height):editing?screenY+sh:plateHeight+extensionY;
  const w=maxX-minX,h=maxY-minY;
  const scale=Math.min(wrap.clientWidth*.94/w, Math.max(1,wrap.clientHeight-96)/h);
  stage.style.width=w*scale+'px';
  stage.style.height=h*scale+'px';
  function place(el,x,y,a,b){
    Object.assign(el.style,{left:100*(x-minX)/w+'%',top:100*(y-minY)/h+'%',
      width:100*a/w+'%',height:100*b/h+'%'});
  }
  face.hidden=!device;
  stage.classList.toggle('device',device);
  place(face,x,y,width,height);
  place(editor,screenX,screenY,sw,sh);
  place(projection,-extension,-extensionY,plateWidth+2*extension,plateHeight+2*extensionY);
  projection.style.transform=device&&t.mirrorWidth!=null?'scaleX(-1)':'';
}

// Simple built-in AAC example, drawn once, independent of subsequent edits.
function sampleScreen(boxes){
  const c=document.createElement('canvas');
  c.width=1600;c.height=1200;
  const g=c.getContext('2d');
  g.fillStyle='#eff4f9';g.fillRect(0,0,c.width,c.height);
  g.textAlign='center';g.textBaseline='middle';
  const words=['我想要 …','我','你','要','不要','喝水','吃飯','休息','幫忙','好','再一次','換一個','停止'];
  const colors=['#fefefe','#ffdf99','#ffdf99','#b3e4d1','#b3e4d1','#afdafa','#afdafa','#afdafa','#afdafa','#dcd4fa','#dcd4fa','#dcd4fa','#ffc2b6'];
  boxes.forEach(({x,y,w,h},i)=>{
    g.fillStyle=colors[i];
    g.fillRect(x*c.width-10,y*c.height-10,w*c.width+20,h*c.height+20);
    g.fillStyle='#15384a';
    g.font='bold 68px sans-serif';
    g.fillText(words[i],(x+w/2)*c.width,(y+h/2)*c.height,w*c.width*.9);
  });
  return c;
}
