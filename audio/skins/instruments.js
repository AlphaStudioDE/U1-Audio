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
c.width = 1100;
c.height = 270;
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
function reel(x, y, a) {
  g.save();
  g.translate(x, y);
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
let signal = AudioMeter.frame;
function tape() {
  rect(0, 0, 1100, 270, "#282b27");
  for (let i = 0; i < 270; i += 3) rect(0, i, 1100, 1, "#ffffff05");
  line(152, 226, 340, 248, "#9b7955", 3);
  line(340, 248, 527, 226, "#9b7955", 3);
  reel(205, 131, t * 0.84);
  reel(478, 131, t * 0.84);
  dot(340, 245, 8, "#666960");
  rect(663, 24, 405, 220, "#171a17");
  txt("STEREO   /   VU", 690, 55, 14, "#dcac72");
  for (let k = 0; k < 2; k++) {
    let x = 778 + 165 * k;
    g.save();
    g.translate(x, 165);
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
  txt(
    "MONITOR     ·     " + (playing ? "PLAY" : "STOP"),
    690,
    220,
    12,
    "#dcac72",
  );
}
function scope() {
  rect(0, 0, 1100, 270, "#0b1814");
  for (let x = 45; x < 1080; x += 50) line(x, 30, x, 224, "#223b2c");
  for (let y = 42; y <= 224; y += 36) line(45, y, 1060, y, "#223b2c");
  for (let i = 0; i < 123; i++) {
    const x = 51 + i * 8.15,
      h = 166 * signal.bands[i];
    if (h < 1) continue;
    for (let j = 0; j < h; j += 6)
      rect(x, 215 - j, 5.9, 4, j > 120 ? "#d6f896" : "#63c59c");
    rect(x, 205 - h, 6, 2, "#e3f7b2");
  }
  txt("SPECTRUM     /     MONITOR", 48, 22, 12, "#a5e8bd");
  ["32", "125", "500", "2k", "8k", "16k Hz"].forEach((s, i) =>
    txt(
      s,
      51 +
        (994 * Math.log([32, 125, 500, 2000, 8000, 16000][i] / 32)) /
          Math.log(500),
      247,
      13,
      "#9ac2a8",
    ),
  );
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
  txt("ON AIR    /    WAVEFORM", 37, 25, 12, "#c2afdc");
  txt("AUDIO     ·     STEREO", 37, 245, 12, "#afa4c6");
  let x = 942,
    y = 133;
  dot(x, y, 108, "#373343");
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
  dot(x, y, 79, "#15141e");
  txt("DECK", x - 24, y - 6, 17, "#ac9cbc");
  txt("01", x - 29, y + 36, 44, "#ffe0bd");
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
  rect(0, 0, 1100, 270, "#242322");
  for (let x = -600; x < 1160; x += 39) line(x, 265, x + 520, 32, "#393430");
  for (let x = -150; x < 1700; x += 39) line(x, 265, x - 520, 32, "#393430");
  const angle = t * 0.93,
    center = 550;
  function bead(a, k, peak) {
    const r =
      118 +
      50 * Math.cos(k * 0.071) +
      (8 + 30 * peak) *
        Math.cos(8 * a + k * 0.03);
    return [center + r * Math.cos(a), 224 - 3.1 * k + 0.27 * r * Math.sin(a)];
  }
  for (let k = 0; k < 51; k++) {
    const peak = AudioMeter.bandPeak(signal.bands, k, 51);
    const pts = Array.from({ length: 109 }, (_, j) =>
      bead((j * Math.PI) / 54, k, peak),
    );
    path(
      pts,
      k === 50
        ? "#ffd3a0"
        : "hsl(" + (14 + k * 0.34) + " 79% " + (34 + k * 0.64) + "%)",
      2,
    );
  }
  const [x, y] = bead(angle, 50, AudioMeter.bandPeak(signal.bands, 50, 51));
  path(
    [
      [x - 12, y - 27],
      [x + 12, y - 27],
      [x, y - 3],
      [x - 12, y - 27],
    ],
    "#ffba6f",
    2,
  );
  dot(x, y, 4, "#fff0c1");
  txt("U1  /  TOOLPATH", 25, 31, 13, "#e7cbb0");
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
function contour() {
  const sky = g.createLinearGradient(0, 0, 0, 270);
  sky.addColorStop(0, "#211a36");
  sky.addColorStop(1, "#39243e");
  rect(0, 0, 1100, 270, sky);
  for (let k = 0; k < 47; k++) {
    const pts = [];
    for (let j = 0; j <= 146; j++) {
      const x = j * 7.7 - 8,
        mid = 554 + 99 * Math.sin(k * 0.057 + t * 0.3);
      const envelope = Math.exp(-((x - mid) ** 2) / 57500);
      const band = Math.round((j * 122) / 146);
      const mountains =
        envelope *
        (22 + 95 * signal.bands[band]) *
        (0.75 + 0.25 * Math.cos(k * 0.15 + x * 0.014));
      pts.push([x, 109 + 3.75 * k - mountains]);
    }
    g.beginPath();
    g.moveTo(pts[0][0], 280);
    pts.forEach(([x, y]) => g.lineTo(x, y));
    g.lineTo(1110, 280);
    g.fillStyle = "#241c32";
    g.fill();
    path(
      pts,
      "hsl(" + (273 + k * 1.28) + " 70% " + (72 - k * 0.39) + "%)",
      1.25,
    );
  }
  txt("RELIEF   /   STEREO", 25, 30, 13, "#ebd6ff");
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
let lastWaterfallFrame, reducedWaterfall=false;
function waterfall(now, frame) {
  while (waterfallRows.length && now-waterfallRows[0].at>=waterfallDuration)
    waterfallRows.shift();
  if (frame !== lastWaterfallFrame && frame.level > 0) {
    waterfallRows.push({at:now, bands:frame.bands});
  }
  lastWaterfallFrame=frame;

  const background=g.createLinearGradient(0,0,0,270);
  background.addColorStop(0,"#041726");
  background.addColorStop(.58,"#0a3849");
  background.addColorStop(1,"#072432");
  rect(0,0,1100,270,background);
  const xAt=(u,d)=>550+(u-.5)*(1010-420*d)+55*d;
  const yAt=d=>232-174*d;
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
    const points=Array.from(row.bands,(value,j)=>[
      xAt(j/(row.bands.length-1),d),yAt(d)-value*(102-56*d)
    ]);
    const base=yAt(d);
    polyFill(points,base,d);
    path(points,`hsl(${174+35*d} 76% ${88-49*d}%)`,1.7-.85*d);
  }
  txt("WATERFALL  /  Hz",32,26,13,"#b5eae9");
  for(const hz of [32,125,500,2000,8000,16000]){
    const x=xAt(Math.log(hz/32)/Math.log(500),0);
    txt(hz>=1000?hz/1000+"k":String(hz),x-8,254,12,"#a4ced2");
  }
}
function polyFill(points,baseline,depth){
  g.beginPath();
  g.moveTo(points[0][0],baseline);
  for(const [x,y] of points)g.lineTo(x,y);
  g.lineTo(points[points.length-1][0],baseline);
  g.closePath();
  g.fillStyle=`hsl(${181+26*depth} 61% ${24-13*depth}%)`;
  g.fill();
}
function draw() {
  [tape, scope, deck, kiln, shortwave, contour, vector][mode]();
}

let previousSnapshot = null;
function tick(now) {
  requestAnimationFrame(tick);
  if (!api.visible() || now - last < 50) return;
  const live = api.read();
  const next = AudioMeter.frame;
  if(api.skin==="waterfall"){
    if(api.reduced() && now-last<250)return;
    const reduce=api.reduced();
    if(reduce){
      if(lastWaterfallFrame!==next || !reducedWaterfall){
        waterfallRows.length=0;
        lastWaterfallFrame=undefined;
        waterfall(now,next);
      }
    }else if(waterfallRows.length || lastWaterfallFrame!==next || reducedWaterfall){
      waterfall(now,next);
    }
    reducedWaterfall=reduce;
    last=now;
    return;
  }
  const animated = next.level > 0 && !api.reduced();
  if (!animated && previousSnapshot === live && signal === next) return;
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
}
requestAnimationFrame(tick);
