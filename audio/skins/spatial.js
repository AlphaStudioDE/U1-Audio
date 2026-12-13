const AudioMeter = parent.AudioMeter;
const api = parent.skinPanel,
  studio = api.skin === "studio",
  $ = (s) => document.querySelector(s);
let active = -1,
  slide = 0,
  angle = 0.08,
  renderer,
  camera,
  scene,
  focus,
  screenDirty = true;
const devices = [],
  moving = [],
  screens = [],
  pads = [],
  accent = [0xa1ffe0, 0xdfa6ff, 0xffc777];
let live = api.read();
function syncState() {
  const current = api.read();
  if (current !== live) {
    screenDirty = true;
    live = current;
  }
}
function openDevice(i) {
  active = i;
  slide = i < 0 ? 0 : i - 1;
  api.dock(i);
}
window.openDevice = openDevice;
function start() {
  renderer = new THREE.WebGLRenderer({ canvas: $("canvas"), antialias: true });
  renderer.setPixelRatio(Math.min(1.7, devicePixelRatio));
  scene = new THREE.Scene();
  scene.background = new THREE.Color(studio ? 0x3e3732 : 0x101b23);
  camera = new THREE.PerspectiveCamera(36, 1, 0.05, 160);
  focus = new THREE.Vector3();
  const light = new THREE.DirectionalLight(0xffefd7, 3);
  light.position.set(-4, 8, 5);
  scene.add(light, new THREE.HemisphereLight(0xf4f4ff, 0x9d8d85, 1.8));
  function mesh(parent, geo, color, x, y, z) {
    const obj = new THREE.Mesh(
      geo,
      new THREE.MeshStandardMaterial({ color, roughness: 0.65 }),
    );
    obj.position.set(x, y, z);
    parent.add(obj);
    return obj;
  }
  function block(p, w, h, d, c, x, y, z) {
    return mesh(p, new THREE.BoxGeometry(w, h, d), c, x, y, z);
  }
  function knob(p, x, z, r, action) {
    const obj = mesh(
      p,
      new THREE.CylinderGeometry(r, r, 0.18, 36),
      0x212324,
      x,
      0.4,
      z,
    );
    obj.userData.action = action;
    const mark = block(
      obj,
      0.032,
      0.01,
      r * 0.72,
      0xffdba8,
      0,
      0.097,
      -r * 0.45,
    );
    mark.userData.action = action;
    return obj;
  }
  function surface(p, w, h, x, y, z, flat, draw) {
    const c = document.createElement("canvas");
    c.width = 768;
    c.height = Math.round((768 * h) / w);
    const ctx = c.getContext("2d");
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const obj = new THREE.Mesh(
      new THREE.PlaneGeometry(w, h),
      new THREE.MeshBasicMaterial({ map: tex, side: THREE.DoubleSide }),
    );
    p.add(obj);
    obj.position.set(x, y, z);
    if (flat) obj.rotation.x = -Math.PI / 2;
    screens.push(() => {
      draw(ctx, c.width, c.height);
      tex.needsUpdate = true;
    });
    return obj;
  }
  function lettering(ctx, text, x, y, size, color) {
    ctx.fillStyle = color;
    ctx.font = "600 " + size + "px Segoe UI";
    ctx.fillText(text, x, y);
  }
  const leds = [];
  function instrument(p, i) {
    const ivory = 0xbeb9a6;
    block(p, 3.8, 0.5, 2.7, i === 1 ? 0x35373a : ivory, 0, 0, 0);
    for (const x of [-1.94, 1.94])
      block(p, 0.12, 0.58, 2.76, 0x704132, x, 0, 0);
    surface(p, 3.5, 0.53, 0, 0.257, -0.96, true, (g, w, h) => {
      g.fillStyle = i === 1 ? "#343639" : "#bfbba9";
      g.fillRect(0, 0, w, h);
      lettering(
        g,
        ["FM   /   STEREO", "SAMPLE   /   A", "MASTER"][i],
        14,
        34,
        25,
        i === 1 ? "#ecdfcb" : "#36332d",
      );
      lettering(
        g,
        live.names[i].toUpperCase(),
        14,
        h - 8,
        43,
        i === 1 ? "#fff5de" : "#292721",
      );
    });
    if (i === 0) {
      surface(p, 3.45, 0.85, 0, 0.26, -0.12, true, (g, w, h) => {
        g.fillStyle = "#252b27";
        g.fillRect(0, 0, w, h);
        lettering(g, live.station, 24, 55, 42, "#f8cb91");
        for (let j = 0; j < 68; j++) {
          g.fillStyle = "#ded1a0";
          g.fillRect(24 + j * 10.6, 90, 2, j % 5 ? 16 : 33);
        }
        g.fillStyle = "#ff7650";
        g.fillRect(
          116 +
            Math.round(
              (600 * live.stationIndex) / Math.max(1, live.stationCount - 1),
            ),
          69,
          6,
          74,
        );
      });
      knob(p, 1.35, 0.86, 0.28, "station");
      knob(p, -1.37, 0.86, 0.18, "play");
      for (let j = 0; j < 4; j++)
        block(p, 0.34, 0.13, 0.23, 0xa19c8b, -0.75 + j * 0.41, 0.32, 0.88);
    }
    if (i === 1) {
      live.eventNames.forEach((v, k) => {
        let x = ((k % 2) - 0.5) * 1.5,
          z = Math.floor(k / 2) * 0.74 - 0.13;
        const pad = block(p, 1.3, 0.16, 0.6, 0xd18c60, x, 0.32, z);
        pads.push(pad);
        pad.userData.action = k;
        surface(p, 1.18, 0.41, x, 0.405, z, true, (g, w, h) => {
          g.fillStyle = k === live.eventIndex ? "#f8ba70" : "#74665c";
          g.fillRect(0, 0, w, h);
          lettering(g, "0" + (k + 1), 28, 60, 46, "#322b26");
          lettering(g, live.eventNames[k], 28, h - 35, 85, "#211d1a");
        }).userData.action = k;
      });
    }
    if (i === 2) {
      knob(p, 0.95, 0.25, 0.58, "volume");
      surface(p, 1.53, 0.81, -0.83, 0.26, -0.05, true, (g, w, h) => {
        g.fillStyle = "#242824";
        g.fillRect(0, 0, w, h);
        lettering(g, live.output, 28, 90, 60, "#d7cba4");
        lettering(g, live.volume + "%", 28, h - 36, 115, "#f5cb89");
      });
      for (let k = 0; k < 14; k++)
        leds.push(
          block(p, 0.13, 0.02, 0.28, 0x45453c, -1.52 + k * 0.22, 0.26, 0.92),
        );
    }
  }
  function layer(p, i) {
    const col = new THREE.Color(accent[i]);
    for (let k = 3; k >= 1; k--) {
      const o = block(
        p,
        4.0,
        2.63,
        0.045,
        0x344953,
        -0.12 * k,
        0.1 * k,
        -0.24 * k,
      );
      o.material.color.copy(col).multiplyScalar(0.2 + k * 0.045);
    }
    surface(p, 4, 2.63, 0, 0, 0.02, false, (g, w, h) => {
      g.fillStyle = "#19292e";
      g.fillRect(0, 0, w, h);
      const tone = "#" + col.getHexString();
      lettering(g, "U1   /   0" + (i + 1), 32, 48, 21, tone);
      lettering(g, live.names[i], 30, 147, 72, "#f1f5ea");
      lettering(
        g,
        [
          live.station,
          live.eventNames[live.eventIndex] + "   /   " + live.chime,
          live.output + "   /   " + live.volume + "%",
        ][i],
        32,
        h - 38,
        35,
        tone,
      );
      g.strokeStyle = "#35464b";
      for (let j = 0; j < 15; j++) {
        g.beginPath();
        g.moveTo(32 + j * 49, 183);
        g.lineTo(32 + j * 49, h - 100);
        g.stroke();
      }
    });
    for (let n = 0; n < 29; n++) {
      const bar = block(
        p,
        0.077,
        0.48,
        0.06,
        accent[i],
        -1.73 + n * 0.123,
        -0.25,
        0.1,
      );
      moving.push({ bar, n, i });
    }
  }
  const surfacePlane = block(
    scene,
    studio ? 15 : 70,
    0.23,
    studio ? 6 : 40,
    studio ? 0x8c6953 : 0x152932,
    0,
    studio ? -0.49 : -2,
    0,
  );
  if (!studio) {
    const grid = new THREE.GridHelper(60, 70, 0x54747a, 0x29434b);
    grid.position.y = -1.87;
    scene.add(grid);
  } else {
    for (let j = 0; j < 45; j++)
      block(
        surfacePlane,
        14.95,
        0.003,
        0.009,
        0x80614e,
        0,
        0.117,
        -2.9 + j * 0.132,
      );
  }
  for (let i = 0; i < 3; i++) {
    const p = new THREE.Group();
    devices.push(p);
    scene.add(p);
    p.position.set(
      (i - 1) * (studio ? 4.12 : 4.65),
      studio ? 0 : (i - 1) * 0.52,
      studio ? Math.abs(i - 1) * 0.3 : -(i - 1) * 1.22,
    );
    p.rotation.y = studio ? -(i - 1) * 0.09 : -0.19;
    if (studio) instrument(p, i);
    else layer(p, i);
  }
  const ray = new THREE.Raycaster(),
    canvas = $("canvas");
  let down = null,
    x0 = 0,
    s0 = 0;
  canvas.onpointerdown = (e) => {
    down = [e.clientX, e.clientY];
    x0 = e.clientX;
    s0 = studio ? angle : slide;
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if (!down) return;
    const d = (e.clientX - x0) / innerWidth;
    if (studio) angle = Math.min(0.85, Math.max(-0.85, s0 + d * 2));
    else slide = Math.min(1.4, Math.max(-1.4, s0 - d * 3));
  };
  canvas.onpointercancel = () => (down = null);
  canvas.onpointerup = (e) => {
    if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 8) {
      ray.setFromCamera(
        new THREE.Vector2(
          (2 * e.clientX) / innerWidth - 1,
          1 - (2 * e.clientY) / innerHeight,
        ),
        camera,
      );
      const hit = ray.intersectObjects(devices, true)[0];
      if (hit) {
        let root = hit.object;
        while (root && !devices.includes(root)) root = root.parent;
        const i = devices.indexOf(root),
          a = hit.object.userData.action;
        if (i === active && a !== undefined) {
          api.operate(a);
          screenDirty = true;
        } else openDevice(i);
      }
    }
    down = null;
  };
  const desired = new THREE.Vector3(),
    eye = new THREE.Vector3();
  let resized = true, previousFrame;
  function resize() {
    resized = true;
    camera.aspect = innerWidth / innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(innerWidth, innerHeight, false);
  }
  resize();
  window.addEventListener("resize", resize);
  let last = 0,
    first = true;
  function tick(now) {
    requestAnimationFrame(tick);
    if (!api.visible() || now - last < 40) return;
    syncState();
    let dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    const reduced = api.reduced();
    const updateScreens = screenDirty;
    if (screenDirty) {
      screens.forEach((f) => f());
      screenDirty = false;
    }
    const measurement = AudioMeter.visual;
    const close = active >= 0;
    desired.set(
      slide * (studio ? 4.12 : 4.65),
      studio ? 0 : slide * 0.52,
      studio ? 0 : -slide * 1.22,
    );
    let distance = Math.max(
      close ? 4.1 : 7.8,
      (close ? 4.6 : 14.5) / (camera.aspect * 0.64),
    );
    if (studio)
      eye.set(
        Math.sin(angle) * distance * 0.65,
        distance * 0.68,
        Math.cos(angle) * distance * 0.72,
      );
    else
      eye.set(
        distance * (close ? 0.02 : 0.19),
        distance * (close ? 0.05 : 0.18),
        distance,
      );
    eye.add(desired);
    const movingCamera = camera.position.distanceToSquared(eye) > 1e-8 ||
      focus.distanceToSquared(desired) > 1e-8;
    if (!first && !resized && !updateScreens && !movingCamera && previousFrame === measurement) return;
    resized = false;
    if (previousFrame !== measurement) {
      moving.forEach(({ bar, n }) => {
        bar.scale.y = 0.035 + 1.5 * AudioMeter.bandPeak(measurement.bands, n, 29);
      });
      leds.forEach((lamp, index) =>
        lamp.material.emissive.setHex(
          index < Math.ceil(Math.sqrt(measurement.level) * 14) ? 0xeea24b : 0,
        ),
      );
    }
    previousFrame = measurement;
    const k = first || reduced ? 1 : 1 - Math.exp(-dt * 5);
    first = false;
    camera.position.lerp(eye, k);
    focus.lerp(desired, k);
    camera.lookAt(focus);
    renderer.render(scene, camera);
  }
  requestAnimationFrame(tick);
}
try {
  start();
} catch (e) {
  api.unavailable();
  console.error(e);
}
