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
  // A delayed request is not a silent PCM window. Hold only the last real
  // measurement for a bounded interval. A successful silent frame wins immediately.
  const staleMs=400;
  // The printer sends independent PCM snapshots. Smooth display values only.
  const buffers=[empty(),empty()];
  let display=silence, fading=false, recoverUntil=0;
  // Only a missing packet starts this envelope. Explicit silence and stop
  // messages still take the normal path. Never extrapolate a beat.
  function fadeGap(dt){
    if(!display.level||display.level<.00001)return silence;
    const out=display===buffers[0]?buffers[1]:buffers[0];
    const gain=Math.exp(-dt/245);
    out.source=display.source;
    out.level=display.level*gain;
    for(const key of ['rms','bands','left','right']){
      const src=display[key],dst=out[key];
      for(let i=0;i<src.length;i++)dst[i]=src[i]*gain;
    }
    return out;
  }
  function smooth(raw,dt,recovering){
    // Pulse keeps a short visual tail across a quiet PCM window or missed poll.
    // The raw monitor remains untouched, and a new source starts cleanly.
    const pulse=document.documentElement.dataset.design==='pulse';
    if(!raw.level&&(!pulse||display.level<.00002))return silence;
    if(raw.level&&raw.source!==display.source)display=silence;
    const out=display===buffers[0]?buffers[1]:buffers[0];
    const attack=1-Math.exp(-dt/(recovering?105:31)),release=1-Math.exp(-dt/(pulse?(raw.level?145:175):92));
    function follow(a,b){return a+(b-a)*(b>a?attack:release)}
    out.source=raw.level?raw.source:display.source;
    out.level=follow(display.level,raw.level);
    for(let i=0;i<2;i++)out.rms[i]=follow(display.rms[i],raw.rms[i]);
    for(let i=0;i<count;i++)out.bands[i]=follow(display.bands[i],raw.bands[i]);
    // Never mix unrelated waveform phases. Follow their magnitudes.
    const blend=recovering?attack:1-Math.exp(-dt/46);
    for(const channel of ['left','right']){
      const old=display[channel],src=raw[channel],dst=out[channel];
      for(let i=0;i<size;i++){
        const amp=Math.abs(old[i]);
        dst[i]=(src[i]<0?-1:1)*(amp+(Math.abs(src[i])-amp)*blend);
      }
    }
    return out;
  }
  const motion=matchMedia('(prefers-reduced-motion: reduce)');
  function start(visible, notify) {
    let pending=false,last=0,dirty=true,prior=0,budget=30;
    function schedule(){
      if(!pending&&!document.hidden){pending=true;requestAnimationFrame(render)}
    }
    function render(now){
      pending=false;
      if(document.hidden||!visible()){last=0;display=silence;dirty=true;return}
      const raw=now-received<staleMs?frame:silence;
      const limit=motion.matches?4:budget;
      const dt=now-last;
      if(!dirty&&(raw.level||display.level)&&dt<1000/limit-1){if(!motion.matches)schedule();return}
      if(!dirty&&!raw.level&&display===silence){if(!frame.level)fading=false;return}
      const start=performance.now();
      const gap=now-received>=staleMs&&frame.level>0;
      const step=Math.min(90,dt||17);
      if(gap){
        fading=true;
        recoverUntil=0;
      }else if(fading){
        fading=false;
        recoverUntil=raw.level?now+320:0;
      }
      const recovering=now<recoverUntil;
      display=motion.matches?raw:gap?
        (now-received>=staleMs+1350?silence:fadeGap(step)):
        smooth(raw,recovering?Math.min(step,40):step,recovering);
      last=now;dirty=false;
      try{notify(display)}finally{
        const cost=performance.now()-start;
        prior=prior*.86+cost*.14;
        if(prior>7)budget=20;
        else if(prior<4)budget=30;
        if(display.level&&!motion.matches)schedule();
      }
    }
    function invalidate(){dirty=true;schedule()}
    window.addEventListener('resize',invalidate);
    document.addEventListener('change',invalidate);
    document.addEventListener('visibilitychange',invalidate);
    const sources=['','radio','spotify','youtube','podcast','chime'];
    function accept(bytes,source){
      frame=bytes?analyse(bytes):silence;
      if(frame!==silence)frame.source=source;
      received=performance.now();
      schedule();
    }
    let active;
    const watching=()=>!document.hidden&&visible();
    const disconnect=()=>active?.abort();
    document.addEventListener('visibilitychange',()=>{if(document.hidden)disconnect()});
    window.addEventListener('pagehide',disconnect);
    async function stream(reader){
      // HTTP chunks can split a window, or contain several. Render the newest.
      const packet=new Uint8Array(1+size*4);
      let used=0;
      while(watching()){
        const {value,done}=await reader.read();
        if(done)return;
        let newest=null,source=-1;
        for(let i=0;i<value.length;){
          if(!used&&!value[i]){source=0;newest=null;i++;continue}
          const n=Math.min(packet.length-used,value.length-i);
          packet.set(value.subarray(i,i+n),used);
          used+=n;i+=n;
          if(used===packet.length){
            source=packet[0];
            if(!sources[source])throw Error('Invalid PCM source');
            newest=packet.buffer.slice(1);
            used=0;
          }
        }
        if(source>=0)accept(newest,sources[source]);
      }
    }
    async function poll(){
      if(!watching()){
        frame=silence;dirty=true;last=0;
        setTimeout(poll,250);return;
      }
      active=new AbortController();
      const started=performance.now();
      let streaming=false;
      const timer=setInterval(()=>{
        if(!watching()||performance.now()-Math.max(received,started)>1500)disconnect();
      },250);
      try{
        const headers=window.ReadableStream?{'X-Audio-Stream':'pcm-v1'}:{};
        const res=await fetch('/monitor.pcm',{headers,cache:'no-store',signal:active.signal});
        if(res.headers.get('X-Audio-Stream')==='pcm-v1'){
          streaming=true;
          await stream(res.body.getReader());
        }else if(res.status===200||res.status===204){
          accept(res.status===200?await res.arrayBuffer():null,res.headers.get('X-Audio-Source')||'');
        }
      }catch{ /* The 400 ms freshness limit also applies during reconnection. */ }
      finally{clearInterval(timer);disconnect();active=null}
      setTimeout(poll,streaming?120:Math.max(20,80-(performance.now()-started)));
    }
    poll();
  }
  return {
    start,
    get display(){return display},
    get visual(){
      return fading||performance.now()<recoverUntil||performance.now()-received>=staleMs?display:frame;
    },
    get frame() {
      return performance.now() - received < staleMs ? frame : silence;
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
