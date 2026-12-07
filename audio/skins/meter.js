// PCM monitor format: 2048 interleaved stereo frames at 48 kHz, signed 16-bit LE.
window.AudioMeter = (() => {
  const size = 2048,
    rate = 48000,
    count = 123;
  function empty() {
    return {
      bands: new Float32Array(count),
      left: new Float32Array(size),
      right: new Float32Array(size),
      rms: [0, 0],
      level: 0,
    };
  }
  const silence = empty();
  const windowFn = Float64Array.from(
    { length: size },
    (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (size - 1)),
  );
  function power(samples) {
    const re = Float64Array.from(samples, (v, i) => v * windowFn[i]),
      im = new Float64Array(size);
    for (let i = 1, j = 0; i < size; i++) {
      let bit = size >> 1;
      while (j & bit) {
        j ^= bit;
        bit >>= 1;
      }
      j ^= bit;
      if (i < j) [re[i], re[j]] = [re[j], re[i]];
    }
    for (let len = 2; len <= size; len *= 2) {
      const angle = (-2 * Math.PI) / len,
        c = Math.cos(angle),
        s = Math.sin(angle);
      for (let pos = 0; pos < size; pos += len) {
        let wr = 1,
          wi = 0;
        for (let j = pos; j < pos + len / 2; j++) {
          const k = j + len / 2,
            tr = wr * re[k] - wi * im[k],
            ti = wr * im[k] + wi * re[k];
          re[k] = re[j] - tr;
          im[k] = im[j] - ti;
          re[j] += tr;
          im[j] += ti;
          const next = wr * c - wi * s;
          wi = wr * s + wi * c;
          wr = next;
        }
      }
    }
    return re.subarray(0, size / 2).map((v, i) => v * v + im[i] * im[i]);
  }
  const binRanges = Array.from({length: count}, (_, i) => {
    const bin = offset => Math.round(32 * (16000 / 32) ** ((i + offset) / (count - 1)) * size / rate);
    const lo = Math.max(1, bin(-0.5));
    return [lo, Math.max(lo, bin(0.5) - 1)];
  });
  function analyse(buffer) {
    if (buffer.byteLength !== size * 4) return silence;
    const pcm = new DataView(buffer),
      frame = empty();
    for (let i = 0; i < size; i++) {
      const l = pcm.getInt16(i * 4, true) / 32768,
        r = pcm.getInt16(i * 4 + 2, true) / 32768;
      frame.left[i] = l;
      frame.right[i] = r;
      frame.rms[0] += l * l;
      frame.rms[1] += r * r;
    }
    frame.rms = frame.rms.map((v) => Math.sqrt(v / size));
    frame.level = Math.sqrt((frame.rms[0] ** 2 + frame.rms[1] ** 2) / 2);
    if (frame.level === 0) return silence;
    const lp = power(frame.left),
      rp = power(frame.right);
    for (let i = 0; i < count; i++) {
      const [lo, hi] = binRanges[i];
      let peak = 0;
      for (let k = lo; k <= hi; k++) peak = Math.max(peak, (lp[k] + rp[k]) / 2);
      const db = 10 * Math.log10(Math.max(1e-14, peak * (4 / size) ** 2));
      frame.bands[i] = Math.min(1, Math.max(0, (db + 64) / 64));
    }
    return frame;
  }
  let frame = silence,
    received = 0;
  function start(visible, notify) {
    async function poll() {
      if (visible()) {
        const cancel = new AbortController();
        const timeout = setTimeout(()=>cancel.abort(), 900);
        try {
          const res = await fetch('/monitor.pcm',{cache:'no-store',signal:cancel.signal});
          frame=res.status===200?analyse(await res.arrayBuffer()):silence;
          received=performance.now();
        } catch { frame=silence; }
        finally { clearTimeout(timeout); }
      } else frame=silence;
      notify(frame);
      setTimeout(poll, visible()?80:250);
    }
    poll();
  }
  return {
    start,
    get frame() {
      return performance.now() - received < 400 ? frame : silence;
    },
    analyse,
    bandPeak(bands, column, columns) {
      const first = Math.floor(column * bands.length / columns);
      const end = Math.floor((column + 1) * bands.length / columns);
      let peak = 0;
      for (let i=first; i<end; i++) peak = Math.max(peak, bands[i]);
      return peak;
    },
  };
})();
