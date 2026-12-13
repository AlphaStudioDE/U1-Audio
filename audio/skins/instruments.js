const AudioMeter = parent.AudioMeter;
const api = parent.skinPanel,
  c = document.querySelector("canvas"),
  g = c.getContext("2d");
const mode = [
  "tape",
  "phosphor",
  "night",
  "kiln",
  "shortwave",
  "contour",
  "vector",
  "waterfall",
].indexOf(api.skin);
let t = 0,
  last = 0,
  playing = false,
  station = 0;
const designWidth=1100,designHeight=mode===3?322:270;
function line(x, y, X, Y, color, w = 1) {
  g.strokeStyle = color;
  g.lineWidth = w;
  g.beginPath();
  g.moveTo(x, y);
  g.lineTo(X, Y);
  g.stroke();
}
function rect(x, y, w, h, color) {
  g.fillStyle = color;
  g.fillRect(x, y, w, h);
}
function dot(x, y, r, color) {
  g.fillStyle = color;
  g.beginPath();
  g.arc(x, y, r, 0, Math.PI * 2);
  g.fill();
}
function txt(s, x, y, size, color) {
  g.fillStyle = color;
  g.font = size + "px Consolas,monospace";
  g.fillText(s, x, y);
}
let beatPulse = 0;
const lastBass=new Float32Array(32);
function updateRing(frame, dt, reduced) {
  if (reduced) {
    beatPulse = 0;
    lastBass.fill(0);
    return;
  }
  // Detect rising energy across the bass band even when the peak stays steady.
  let rise = 0;
  if (frame.level > 0) {
    for (let i=0; i<32; i++) {
      const delta = frame.bands[i] - lastBass[i];
      rise += Math.max(0, delta - .012);
    }
  }
  lastBass.set(frame.bands.subarray(0,32));
  const hit = Math.min(1, rise * 2.2) * Math.min(1, Math.sqrt(frame.level * 9));
  beatPulse = Math.max(hit, beatPulse * Math.exp(-dt / 145));
  if (beatPulse < .003) beatPulse = 0;
}
function reel(x, y, a) {
  g.save();
  g.translate(x, y);
  const scale = 1 + .115 * beatPulse;
  g.scale(scale, scale);
  dot(0, 3, 111, "#080909");
  let m = g.createLinearGradient(-100, -100, 95, 115);
  m.addColorStop(0, "#e5e3d9");
  m.addColorStop(0.38, "#858882");
  m.addColorStop(0.67, "#d9d4c7");
  m.addColorStop(1, "#686c68");
  dot(0, 0, 106, m);
  for (let r = 65; r < 103; r += 4) {
    g.strokeStyle = "#36393338";
    g.lineWidth = 0.8;
    g.beginPath();
    g.arc(0, 0, r, 0, 7);
    g.stroke();
  }
  g.rotate(a);
  for (let i = 0; i < 3; i++) {
    g.rotate((Math.PI * 2) / 3);
    g.fillStyle = "#252823";
    g.beginPath();
    g.ellipse(0, -54, 34, 21, 0, 0, 7);
    g.fill();
    dot(0, -88, 2, "#494c44");
  }
  dot(0, 0, 19, "#52564f");
  dot(0, 0, 7, "#b3b4a9");
  g.restore();
}
let signal = AudioMeter.visual;
function tape() {
  rect(0, 0, 1100, 270, "#282b27");
  for (let i = 0; i < 270; i += 3) rect(0, i, 1100, 1, "#ffffff05");
  line(152, 226, 340, 248, "#9b7955", 3);
  line(340, 248, 527, 226, "#9b7955", 3);
  reel(205, 131, t * 0.84);
  reel(478, 131, t * 0.84);
  dot(340, 245, 8, "#666960");
  rect(663, 24, 405, 220, "#171a17");

  for (let k = 0; k < 2; k++) {
    let x = 778 + 165 * k;
    g.save();
    g.translate(x, 205);
    for (let j = 0; j <= 30; j++) {
      let a = -2.64 + j * 0.069;
      line(
        Math.cos(a) * 67,
        Math.sin(a) * 67,
        Math.cos(a) * 75,
        Math.sin(a) * 75,
        j > 23 ? "#e68452" : "#c0bba0",
        j % 5 ? 1 : 3,
      );
    }
    let a = -2.64 + 2.07 * Math.min(1, Math.sqrt(signal.rms[k]));
    line(0, 0, Math.cos(a) * 72, Math.sin(a) * 72, "#e48b58", 2);
    dot(0, 0, 5, "#ada992");
    txt(k ? "R" : "L", -5, 24, 13, "#c7c3af");
    g.restore();
  }

}
function scope() {
  rect(0, 0, 1100, 270, "#0b1814");
  for (let x = 45; x < 1080; x += 50) line(x, 30, x, 224, "#223b2c");
  for (let y = 42; y <= 224; y += 36) line(45, y, 1060, y, "#223b2c");
  const {w,h,ratio}=canvasSize;
  const font=Math.min(14,Math.max(10,w*.01));
  g.save();
  g.setTransform(ratio,0,0,ratio,0,0);
  if(w>650)for(let n=0;n<5;n++)txt(n?'-'+n*16:'dB',3,(51+n*41)*h/270,font,'#92d390');
  g.restore();
  for (let i = 0; i < 123; i++) {
    const x = 51 + i * 8.15,
      h = 166 * signal.bands[i];
    if (h < 1) continue;
    for (let j = 0; j < h; j += 6)
      rect(x, 215 - j, 5.9, 4, j > 120 ? "#d6f896" : "#63c59c");
    rect(x, 205 - h, 6, 2, "#e3f7b2");
  }
  g.save();
  g.setTransform(ratio,0,0,ratio,0,0);
  g.textAlign='center';
  for(const hz of (w<480?[32,125,500,2000,16000]:[32,125,500,2000,8000,16000])){
    const x=(51+994*Math.log(hz/32)/Math.log(500))*w/1100;
    txt(hz>=1000?hz/1000+'k':String(hz),Math.min(w-12,x),h*.93,font,'#9ac2a8');
  }
  g.restore();
}
// Keep external artwork separate from the waveform's readable canvas.
let badge, stationLogo;
function drawBadge(x,y){
  if(!badge){
    badge=document.createElement('canvas');
    badge.width=badge.height=160;
    badge.style.cssText='position:absolute;pointer-events:none;width:14.54545%;height:59.25926%;transform:translate(-50%,-50%);';
    badge.style.left=(100*x/designWidth)+'%';
    badge.style.top=(100*y/designHeight)+'%';
    document.body.append(badge);
  }

  const size=Math.round(Math.min(512,160*c.width/designWidth));
  if(stationLogo===api.stationLogo&&badge.width===size)return;
  badge.width=badge.height=size;
  stationLogo=api.stationLogo;
  const pen=badge.getContext('2d');
  pen.setTransform(size/160,0,0,size/160,0,0);
  if(!stationLogo)return;
  pen.save();
  pen.beginPath();
  pen.arc(80,80,76,0,Math.PI*2);
  pen.clip();
  pen.fillStyle='#fff';
  pen.fillRect(0,0,160,160);
  const fit=124/Math.max(stationLogo.naturalWidth,stationLogo.naturalHeight);
  const w=stationLogo.naturalWidth*fit,h=stationLogo.naturalHeight*fit;
  pen.drawImage(stationLogo,80-w/2,80-h/2,w,h);
  pen.restore();
}
function deck() {
  rect(0, 0, 1100, 270, "#101019");
  for (let i = 0; i < 14; i++)
    line(36 + i * 59, 38, 36 + i * 59, 223, "#343144");
  for (let i = 0; i < 380; i++) {
    const x = 36 + i * 2,
      idx = Math.floor((i * signal.left.length) / 380);
    const h =
      78 * Math.max(Math.abs(signal.left[idx]), Math.abs(signal.right[idx]));
    rect(x, 129 - h, 1.8, h * 2, i < 182 ? "#ad8df4" : "#63d5da");
    rect(x, 129 - h * 0.36, 1.8, h * 0.72, "#e3d7fa");
  }
  line(400, 45, 400, 212, "#ffb16d", 2);
  txt("AUDIO     ·     STEREO", 37, 245, 12, "#afa4c6");
  let x = 942,
    y = 133;
  const scale=1+.105*beatPulse;
  g.save();
  g.translate(x,y);
  g.scale(scale,scale);
  g.translate(-x,-y);
  dot(x, y, 108, "#373343");
  if (beatPulse) {
    dot(x,y,108,"rgba(189,148,245," + beatPulse*.28 + ")");
    g.beginPath();
    g.arc(x,y,107,0,Math.PI*2);
    g.strokeStyle="rgba(226,194,255," + beatPulse*.65 + ")";
    g.lineWidth=2;
    g.stroke();
  }
  for (let i = 0; i < 80; i++) {
    let a = (i * Math.PI) / 40 + t * 0.6;
    line(
      x + Math.cos(a) * 94,
      y + Math.sin(a) * 94,
      x + Math.cos(a) * 101,
      y + Math.sin(a) * 101,
      i % 5 ? "#5c526c" : "#f3a978",
      2,
    );
  }
  g.restore();
  dot(x, y, 79, "#15141e");
  drawBadge(x,y);
  if(!stationLogo){
    dot(x,y,8,'#ffe0bd');
    g.strokeStyle='#c2afdc';
    g.lineWidth=5;
    for(const radius of [25,43])for(const side of [0,Math.PI]){
      g.beginPath();
      g.arc(x,y,radius,side-.8,side+.8);
      g.stroke();
    }
  }
}

// The four instruments are drawn locally using the same playback clock as the original gallery.
function path(points, color, width = 1) {
  g.beginPath();
  points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
  g.strokeStyle = color;
  g.lineWidth = width;
  g.stroke();
}
function kiln() {
  rect(0, 0, designWidth, designHeight, "#242322");
  for (let x = -750; x < 1870; x += 39) {
    line(x, designHeight, x + 718, 0, "#393430");
    line(x, designHeight, x - 718, 0, "#393430");
  }
  g.save();
  g.translate(0, 52);
  const angle = t * 0.93,
    center = 550;
  // The tool and the top contour share the same deformed path.
  const layers = Array.from({length:51}, (_,k)=>AudioMeter.bandPeak(signal.bands,k,51));
  const motion = api.reduced() ? 0 : Math.min(1, Math.sqrt(signal.level*6));
  const twist = motion * (layers[7]-layers[31]+.5*beatPulse) * .95;
  function bead(a,k,peak) {
    const z=k/50;
    const base=118+50*Math.cos(k*.071);
    const ripple=(8+base*.34*peak)*Math.cos(8*a+k*.03+twist*Math.sin(z*Math.PI));
    const r=(base+ripple+base*.16*peak)*(1+.19*beatPulse);
    const y=209-k*2.70-10*beatPulse*Math.sin(Math.PI*z);
    return [center+r*Math.cos(a),y+Math.min(54,r*.23)*Math.sin(a)];
  }
  for (let k=0;k<51;k++) {
    const peak=layers[k];
    const pts = Array.from({ length: 109 }, (_, j) =>
      bead((j * Math.PI) / 54, k, peak),
    );
    path(
      pts,
      k === 50
        ? "#ffd3a0"
        : "hsl(" + (14 + k*.34 + 9*peak) + " 89% " + (31 + k*.56 + 18*peak + 9*beatPulse) + "%)",
      1.65 + peak*.85,
    );
  }
  const [x, y] = bead(angle, 50, layers[50]);
  // The head follows the same XY toolpath as the last layer.
  rect(x-24,y-55,48,32,'#100f0e');
  rect(x-22,y-54,44,28,'#dcd7ca');
  rect(x-16,y-26,32,8,'#686056');
  for(let i=0;i<4;i++)rect(x-18+i*3,y-48,1.5,15,'#504c44');
  dot(x+6,y-40,11,'#211f1a');
  dot(x+6,y-40,8,'#ed782f');
  dot(x+6,y-40,5,'#3f3429');
  rect(x-10,y-18,20,7,'#f9a94f');
  path([[x-8,y-10],[x,y-2],[x+8,y-10]],'#ffba6f',3);
  dot(x,y,3+beatPulse*2,'#fff0c1');
    txt("U1  /  TOOLPATH", 50, 196, 13, "#e7cbb0");
  for(let i=0;i<51;i++)rect(50+i*3,237-28*layers[i],2,2+28*layers[i],'#ef9754');
  line(1025,231,1054,231,'#ef9754',2);
  line(1025,231,1025,197,'#eee4d6',2);
  line(1025,231,1007,244,'#c69b72',2);
  dot(1025,231,3,'#eee4d6');
  txt(
    "X   " + (100 + Math.cos(angle) * 38).toFixed(1),
    900,
    209,
    15,
    "#e7cbb0",
  );
  txt(
    "Y   " + (100 + Math.sin(angle) * 38).toFixed(1),
    900,
    234,
    15,
    "#e7cbb0",
  );
  g.restore();
}
function shortwave() {
  rect(0, 0, 1100, 270, "#1c1c18");
  let glow = g.createLinearGradient(0, 30, 0, 232);
  glow.addColorStop(0, "#514736");
  glow.addColorStop(0.55, "#2f2c23");
  glow.addColorStop(1, "#211f1a");
  rect(28, 24, 1044, 222, glow);
  const x = 175 + station * 294;
  for (let i = 0; i < 101; i++) {
    const pos = 60 + 9.8 * i,
      major = i % 10 === 0;
    line(
      pos,
      92,
      pos,
      major ? 137 : i % 5 === 0 ? 122 : 109,
      "#e4d7ac",
      major ? 2 : 1,
    );
    line(pos, 169, pos, major ? 189 : 178, "#af9f7a");
    if (major) txt(String(88 + i * 0.2), pos - 10, 76, 20, "#fff1c4");
  }
  for (let i = 0; i < 8; i++)
    txt(
      ["LW", "160", "190", "220", "250", "280", "310", "kHz"][i],
      59 + i * 137,
      211,
      12,
      "#c9b890",
    );
  line(x, 36, x, 224, "#ff8159", 3);
  dot(x, 37, 4, "#ffd3a5");
  for (let i = 0; i < 5; i++)
    dot(
      913 + i * 17,
      230,
      3,
      i < Math.ceil(Math.min(1, Math.sqrt(signal.level)) * 5)
        ? "#ffcd72"
        : "#655943",
    );
  txt("FM   /   MHz", 44, 238, 11, "#e3cf9b");
}
const contourFloor=new Float32Array(141);
let contourLast=0, contourUntil=0;
const contourEnvelope=new Float32Array(142);
const contourHistory=[];
const propagation=260;
function contour() {
  const {ratio,sy}=canvasSize;
  const bg=g.createLinearGradient(0,0,0,270);
  bg.addColorStop(0,'#1c081e');
  bg.addColorStop(.6,'#390e35');
  bg.addColorStop(1,'#18081d');
  rect(0,0,1100,270,bg);
  // Local spectral changes move the ridges even on compressed broadcasts.
  const now=performance.now(),dt=Math.min(100,now-contourLast);
  const reduced=api.reduced();
  if(reduced||now-contourLast>500){
    contourHistory.length=0;
    contourEnvelope.fill(0);
    contourFloor.fill(0);
  }
  const attack=1-Math.exp(-dt/100),release=1-Math.exp(-dt/350);
  if(signal.level&&!reduced)contourUntil=now+2000;
  const smooth=(j,target)=>{
    const old=contourEnvelope[j];
    contourEnvelope[j]=reduced||Math.abs(old-target)<.0005?target:old+(target-old)*(target>old?attack:release);
  };
  const follow=1-Math.exp(-dt/460);
  contourLast=now;
  const motion=signal.level&&!api.reduced();
  smooth(141,motion?beatPulse:0);
  for(let j=0;j<=140;j++){
    let sum=0;
    for(let n=-6;n<=6;n++)sum+=(7-Math.abs(n))*signal.bands[Math.max(0,Math.min(signal.bands.length-1,Math.round(j*(signal.bands.length-1)/140)+n))];
    const value=sum/49;
    const rise=motion?Math.tanh((value-contourFloor[j])*6):0;
    contourFloor[j]=Math.abs(value-contourFloor[j])<.001?value:contourFloor[j]+follow*(value-contourFloor[j]);
    smooth(j,Math.max(0,value+.42*rise));
  }
  // Sample the envelope by time so the wave speed survives a frame-rate change.
  while(contourHistory.length>1&&contourHistory[1].at<=now-propagation)contourHistory.shift();
  contourHistory.push({at:now,values:contourEnvelope.slice()});
  let cursor=0;
  const grad=g.createLinearGradient(0,0,1100,0);
  grad.addColorStop(0,'#8152bb');grad.addColorStop(.56,'#ff84ca');grad.addColorStop(1,'#ff596a');
  g.strokeStyle=grad;
  const layers=Math.min(78,Math.max(18,Math.round(innerHeight/7.6)));
  for(let k=0;k<layers;k++){
    const d=k/(layers-1),stamp=now-propagation*(1-d);
    while(cursor+1<contourHistory.length&&contourHistory[cursor+1].at<=stamp)cursor++;
    const a=contourHistory[cursor],b=contourHistory[cursor+1]||a;
    const blend=Math.max(0,Math.min(1,(stamp-a.at)/Math.max(1,b.at-a.at)));
    const kick=a.values[141]+blend*(b.values[141]-a.values[141]);
    const bass=a.values[18]+blend*(b.values[18]-a.values[18]);
    const voice=a.values[74]+blend*(b.values[74]-a.values[74]);
    let previousY;
    g.beginPath();
    for(let j=0;j<=140;j++){
      const u=j/140;
      const v=a.values[j]+blend*(b.values[j]-a.values[j]);
      const peak=Math.exp(-((u-.69+.32*d)**2)*13);
      const relief=peak*(13+54*v+20*kick)+Math.sin(10*u+7*d+.85*bass)*(7+18*v+8*kick)+Math.sin(24*u-11*d+1.1*voice)*(3+10*v);
      const y=61+193*d-111*Math.tanh(relief/111)*Math.sin(.16+2.82*d);
      if(!j)g.moveTo(0,y);
      else g.quadraticCurveTo(1100*(j-1)/140,previousY,1100*(j-.5)/140,(previousY+y)/2);
      previousY=y;
    }
    g.lineTo(1100,previousY);
    const intensity=Math.pow(Math.abs(Math.cos(d*8.6+.5)),5);
    g.globalAlpha=.23+.68*intensity;
    g.lineWidth=(.95+.58*intensity)*ratio/sy;
    g.stroke();
  }
  g.globalAlpha=1;
}
function vector() {
  rect(0, 0, 1100, 270, "#102632");
  for (let id = 0; id < 2; id++) {
    const cx = 280 + id * 540,
      cy = 137;
    for (let j = -4; j <= 4; j++) {
      line(cx - 220, cy + j * 25, cx + 220, cy + j * 25, "#234352");
      line(cx + j * 50, cy - 101, cx + j * 50, cy + 101, "#234352");
    }
    const points = [];
    for (let j = 0; j < 512; j++) {
      const l = signal.left[j],
        r = signal.right[j];
      points.push(
        id
          ? [cx + (170 * (l + r)) / 2, cy - (90 * (l - r)) / 2]
          : [cx + 170 * l, cy - 90 * r],
      );
    }
    path(points, "#aefff5", 1.9);
    txt(id ? "MID   /   SIDE" : "L   /   R", cx - 232, 25, 12, "#b1dae1");
  }
}
// Each ridge keeps a measured spectrum and its arrival time. Perspective narrows
// the older ridges, while silence leaves space behind a short chime.
const waterfallRows = [];
const waterfallDuration = 4200;
let lastWaterfallFrame, reducedWaterfall=false, spectrumDirty=true;
new ResizeObserver(()=>{spectrumDirty=true}).observe(document.documentElement);
window.addEventListener('resize',()=>{spectrumDirty=true});
function fitSpectrum() {
  spectrumDirty=false;
  const w=Math.max(1,innerWidth),h=Math.max(1,innerHeight);
  const ratio=Math.min(devicePixelRatio||1,2,Math.sqrt(1500000/(w*h)));
  const cw=Math.round(w*ratio),ch=Math.round(h*ratio);
  if(c.width!==cw||c.height!==ch){c.width=cw;c.height=ch}
  const sx=cw/designWidth,sy=ch/designHeight;
  g.setTransform(sx,0,0,sy,0,0);
  return {ratio,sy,w,h};
}
function waterfall(now,frame){
  const {ratio,sy,w,h}=fitSpectrum();
  while (waterfallRows.length && now-waterfallRows[0].at>=waterfallDuration)
    waterfallRows.shift();
  if (frame !== lastWaterfallFrame && frame.level > 0) {
    const values=frame.bands.map((v,j)=>.5*v+.25*(frame.bands[j-1]??v)+.25*(frame.bands[j+1]??v));
    waterfallRows.push({at:now,values});
  }
  lastWaterfallFrame=frame;

  const background=g.createLinearGradient(0,0,0,270);
  background.addColorStop(0,"#041726");
  background.addColorStop(.58,"#0a3849");
  background.addColorStop(1,"#072432");
  rect(0,0,1100,270,background);
  const xAt=(u,d)=>550+(u-.5)*(1010-420*d)+55*d;
  const yAt=d=>232-(w<540?143:168)*d;
  for(let n=0;n<=8;n++){
    const u=n/8;
    line(xAt(u,0),yAt(0),xAt(u,1),yAt(1),"#285261",.8);
  }
  for(let n=0;n<=4;n++){
    const d=n/4;
    line(xAt(0,d),yAt(d),xAt(1,d),yAt(d),"#2b5361",.8);
  }
  // Oldest to newest for natural occlusion.
  for(const row of waterfallRows){
    const age=(now-row.at)/waterfallDuration;
    const d=1-(1-age)**1.45;
    const base=yAt(d),v=row.values,n=v.length-1;
    const amplitude=90-56*d,dx=(xAt(1,d)-xAt(0,d))/n;
    const x0=xAt(0,d);
    g.beginPath();
    g.moveTo(x0,base);
    let y=base;
    for(let j=1;j<=n;j++){
      // Ease into the perspective grid instead of drawing vertical end caps.
      const edge=Math.min(1,Math.min(j,n-j)/Math.max(3,n*.045));
      const next=base-amplitude*v[j]*edge*edge*(3-2*edge);
      g.quadraticCurveTo(x0+dx*(j-1),y,x0+dx*(j-.5),(y+next)/2);
      y=next;
    }
    g.lineTo(x0+dx*n,base);
    const shade=g.createLinearGradient(0,base-amplitude,0,base);
    shade.addColorStop(0,'#31e7dc');
    shade.addColorStop(.55,'#096585');
    shade.addColorStop(1,'#062236');
    g.globalAlpha=Math.min(1,(1-d)*6);
    g.fillStyle=shade;
    g.fill();
    g.strokeStyle='hsl('+(174+29*d)+' 85% '+(73-31*d)+'%)';
    g.lineWidth=(1.35-.52*d)*ratio/sy;
    g.lineJoin='round';
    g.stroke();
  }
  g.globalAlpha=1;
  g.setTransform(ratio,0,0,ratio,0,0);
  g.textAlign='center';
  const ticks=w<480?[32,125,500,2000,16000]:[32,125,500,2000,8000,16000];
  for(const hz of ticks){
    const x=xAt(Math.log(hz/32)/Math.log(500),0)*w/1100;
    txt(hz>=1000?hz/1000+'k':String(hz),Math.max(15,Math.min(w-15,x)),h*.945,
        Math.min(14,Math.max(10,w/100)),'#a4ced2');
  }
}
let canvasSize=fitSpectrum();
spectrumDirty=true;
function draw() {
  if(spectrumDirty)canvasSize=fitSpectrum();
  [tape, scope, deck, kiln, shortwave, contour, vector][mode]();
}

let previousSnapshot = null, drawCost=0;
function tick(now) {
  requestAnimationFrame(tick);
  const rate=api.reduced()?4:drawCost>7?20:30;
  if (!api.visible() || now-last<1000/rate-1) return;
  const started=performance.now();
  const live = api.read();
  const next = mode===7 ? AudioMeter.visual : AudioMeter.display;
  if(api.skin==="waterfall"){
    if(api.reduced() && now-last<250)return;
    const reduce=api.reduced();
    if(reduce){
      if(spectrumDirty || lastWaterfallFrame!==next || !reducedWaterfall){
        waterfallRows.length=0;
        lastWaterfallFrame=undefined;
        waterfall(now,next);
      }
    }else if(spectrumDirty || waterfallRows.length || lastWaterfallFrame!==next || reducedWaterfall){
      waterfall(now,next);
    }
    drawCost=.88*drawCost+.12*(performance.now()-started);
    reducedWaterfall=reduce;
    last=now;
    return;
  }
  const animated = next.level > 0 && !api.reduced();
  if (!(mode===5 && now<contourUntil && !api.reduced()) && !spectrumDirty && !animated && !beatPulse && previousSnapshot === live && signal === next && (mode!==2 || stationLogo===api.stationLogo)) return;
  if (mode === 0 || mode === 2 || mode === 3 || mode === 5) updateRing(next, Math.min(100, now - last), api.reduced());
  previousSnapshot = live;
  signal = next;
  playing = live.playing || signal.level > 0;
  station = (live.stationIndex / Math.max(1, live.stationCount - 1)) * 2;
  if (animated)
    t +=
      Math.min(0.1, (now - last) / 1000) *
      Math.min(2, 4 * Math.sqrt(signal.level));
  last = now;
  draw();
  drawCost=.88*drawCost+.12*(performance.now()-started);
}
requestAnimationFrame(tick);
