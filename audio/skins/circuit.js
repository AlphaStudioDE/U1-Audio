const AudioMeter = parent.AudioMeter;
const api = parent.skinPanel,
  canvas = document.querySelector("canvas"),
  g = canvas.getContext("2d");
const colors = ["#64ecff", "#ffad61", "#8baaff"],
  tracks = [-8, 0, 8],
  tags = [],
  reduced = matchMedia("(prefers-reduced-motion: reduce)");
let active = -1,
  playing = false,
  camX = 0,
  camZ = 0,
  clock = 0,
  last = 0,
  w,
  h;
function openDevice(i) {
  active = i;
  tags.forEach((b) => (b.hidden = i >= 0));
  api.dock(i);
}
window.openDevice = openDevice;
api.read().names.forEach((name, i) => {
  const b = document.createElement("button");
  b.textContent = name;
  b.onclick = () => openDevice(i);
  document.body.append(b);
  tags.push(b);
});
let resized = true, lastSnapshot, lastMeasurement;
function resize() {
  resized = true;
  w = innerWidth;
  h = innerHeight;
  const d = Math.min(devicePixelRatio, 1.5);
  canvas.width = w * d;
  canvas.height = h * d;
  g.setTransform(d, 0, 0, d, 0, 0);
  // Labels sit on the three gate centres at z=24. Reserve space between
  // neighbours and at the viewport edges, including for longer translations.
  const spacing = Math.min(w * 1.03, h * 1.23) * 8 / 24;
  const maxWidth = Math.min(spacing, w - 2 * spacing) - 6;
  for (const tag of tags) {
    tag.style.maxWidth = Math.max(1, maxWidth) + "px";
    tag.style.overflowWrap = "anywhere";
  }
}
onresize = resize;
resize();
function project(x, y, z) {
  const f = Math.min(w * 1.03, h * 1.23) / (z - camZ);
  return [w * 0.5 + (x - camX) * f, h * 0.43 + (3.8 - y) * f];
}
function poly(points, fill, stroke, width = 1) {
  g.beginPath();
  points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
  if (fill) {
    g.closePath();
    g.fillStyle = fill;
    g.fill();
  }
  if (stroke) {
    g.strokeStyle = stroke;
    g.lineWidth = width;
    g.stroke();
  }
}
function rail(x, y, z, x2, y2, z2, color, width = 1) {
  poly([project(x, y, z), project(x2, y2, z2)], null, color, width);
}
function luminous(points, color, width) {
  g.globalAlpha = 0.12;
  poly(points, null, color, width * 5);
  g.globalAlpha = 0.28;
  poly(points, null, color, width * 2.2);
  g.globalAlpha = 1;
  poly(points, null, color, width);
}
let seed = 402;
function random() {
  seed = (1664525 * seed + 1013904223) >>> 0;
  return seed / 4294967296;
}
const blocks = Array.from({ length: 110 }, () => ({
  x: (random() - 0.5) * 190,
  z: 45 + random() * 70,
  y: 1 + random() ** 2 * 20,
  b: 0.7 + random() * 2,
})).sort((a, b) => b.z - a.z);
function gate(i) {
  const x = tracks[i],
    z = 24,
    c = colors[i],
    base = project(x, 0, z),
    top = project(x, 6.8, z),
    r = (base[1] - top[1]) * 0.49,
    cy = base[1] - r,
    cx = base[0];
  g.save();
  g.translate(cx, cy);
  for (const [radius, thick, colour] of [
    [1.14, 0.2, "#0c202a"],
    [1.09, 0.025, c],
    [0.94, 0.09, "#20404b"],
    [0.89, 0.025, c],
  ]) {
    g.beginPath();
    g.arc(0, 0, r * radius, 0, Math.PI * 2);
    g.lineWidth = Math.max(1, r * thick);
    g.strokeStyle = colour;
    g.stroke();
  }
  for (let k = 0; k < 36; k++) {
    let a = (k * Math.PI) / 18 + 0.08 * clock;
    poly(
      [
        [r * 0.98 * Math.cos(a), r * 0.98 * Math.sin(a)],
        [r * 1.04 * Math.cos(a), r * 1.04 * Math.sin(a)],
      ],
      null,
      c,
      k % 3 ? 1 : 2,
    );
  }
  g.textAlign = "center";
  g.fillStyle = c;
  g.font = "600 " + Math.round(r * 0.62) + "px Segoe UI";
  g.fillText("0" + (i + 1), 0, r * 0.04);
  g.restore();
  tags[i].style.left = cx + "px";
  tags[i].style.top = cy + r * 0.4 + "px";
}
function frame(now) {
  requestAnimationFrame(frame);
  if (!api.visible() || now - last < 40) return;
  const live = api.read();
  playing = live.playing;
  tags.forEach((b, i) => {
    if (b.textContent !== live.names[i]) b.textContent = live.names[i];
  });
  const dt = Math.min(0.09, (now - last) / 1000);
  last = now;
  const measurement = AudioMeter.visual;
  const energy = Math.sqrt(measurement.level);
  const targetX = active < 0 ? 0 : tracks[active], targetZ = active < 0 ? 0 : 13;
  const moving = Math.abs(camX-targetX) + Math.abs(camZ-targetZ) > .0001;
  if (!resized && !moving && (!energy || reduced.matches) &&
      live === lastSnapshot && measurement === lastMeasurement) return;
  lastSnapshot = live;
  lastMeasurement = measurement;
  resized = false;
  if (!reduced.matches) clock += dt * energy * 3;
  const k = reduced.matches ? 1 : 1 - Math.exp(-dt * 3.1);
  camX += (targetX - camX) * k;
  camZ += (targetZ - camZ) * k;
  const sky = g.createLinearGradient(0, 0, 0, h);
  sky.addColorStop(0, "#030910");
  sky.addColorStop(0.42, "#193d4a");
  sky.addColorStop(0.58, "#112735");
  sky.addColorStop(1, "#040c16");
  g.fillStyle = sky;
  g.fillRect(0, 0, w, h);
  for (const { x, z, y, b } of blocks) {
    poly(
      [
        [x, 0],
        [x, y],
        [x + b, y + b * 0.18],
        [x + b, 0],
      ].map(([X, Y]) => project(X, Y, z)),
      "#0a1a24",
      "#254451",
      0.65,
    );
    rail(x + 0.15, y - 0.1, z, x + b * 0.8, y - 0.1, z, "#50717c", 0.75);
  }
  const floor = h * 0.43 + 1;
  g.fillStyle = "#07151e";
  g.fillRect(0, floor, w, h - floor);
  for (let x = -90; x <= 90; x += 2) rail(x, 0, camZ + 1, x, 0, 160, "#173440");
  for (let z = 2; z < 137; z += 2) {
    if (z > camZ + 0.5) rail(-100, 0, z, 100, 0, z, "#183744");
  }
  for (let i = 0; i < 3; i++) {
    const x = tracks[i],
      c = colors[i];
    for (let side of [-1, 1]) {
      const offset = side * 1.4;
      luminous(
        [
          project(x + offset * 1.8, 0, camZ + 0.8),
          project(x + offset, 0, 21),
          project(x + offset, 0, 26),
        ],
        c,
        1.35,
      );
    }
    for (let j = 0; j < 5; j++) {
      let z = 1 + ((clock * 4 + j * 5 + i * 1.4) % 25);
      if (energy > 0 && z > camZ + 0.8)
        luminous(
          [project(x - 0.34, 0.06, z), project(x + 0.34, 0.06, z)],
          c,
          2,
        );
    }
    gate(i);
  }
}
requestAnimationFrame(frame);
