function buildConsole(current, notes) {
  const designs = {pulse:'Pulse', glass:'Black Glass', resonance:'Resonance', analog:'Analog', mix:'Studio', tape:'Studio Tape',
    phosphor:'Phosphor', night:'Night Shift', kiln:'Kiln', contour:'Contour', waterfall:'Waterfall'};
  const root=document.documentElement;
  const one=selector=>document.querySelector(selector);
  const oldOptions=one('.panelOptions');
  const appearance=document.createElement('div');
  appearance.id='appearanceFields';
  appearance.innerHTML='<label for="design"><span data-i18n="Wygląd"></span><select id="design"></select></label><label for="language"><span data-i18n="Język"></span></label>';
  const choice=appearance.querySelector('select');
  const settingsNames={pl:'Ustawienia',en:'Settings',de:'Einstellungen',it:'Impostazioni',fr:'Réglages',es:'Ajustes',cs:'Nastavení',da:'Indstillinger',el:'Ρυθμίσεις',fi:'Asetukset',he:'הגדרות',hu:'Beállítások',id:'Pengaturan',ja:'設定',ko:'설정',nb:'Innstillinger',nl:'Instellingen',pt:'Ajustes',ro:'Setări',ru:'Настройки',sk:'Nastavenia',sv:'Inställningar',tr:'Ayarlar',uk:'Налаштування',vi:'Cài đặt',zh:'设置','zh-TW':'設定'};
  for(const [key,name] of Object.entries(designs))choice.add(new Option(name,key));
  choice.add(new Option('Classic','classic'));
  let design=skins.has(current)||Object.hasOwn(designs,current)?current:'pulse';
  // Keep old scenes available by explicit links only. A remembered scene
  // from a previous installation must not bypass the current navigation.
  const retired=design!=='native'&&skins.has(design)&&!Object.hasOwn(designs,design);
  const legacy=retired&&new URLSearchParams(location.hash.slice(1)).get('skin')===design;
  if(retired&&!legacy){
    design='pulse';
    try{localStorage.setItem('u1-audio-skin',design)}catch{}
  }
  function translate(){
    appearance.firstChild.firstChild.textContent=t('Wygląd');
    appearance.lastChild.firstChild.textContent=t('Język');
    choice.ariaLabel=t('Wygląd');
  }
  translate();
  choice.value=legacy||design==='native'?'classic':design;
  function save(key){
    try{localStorage.setItem('u1-audio-skin',key)}catch{}
    history.replaceState(null,'','#skin='+key);
  }
  choice.onchange=()=>{
    const key=choice.value==='classic'?'native':choice.value;
    save(key);
    if(legacy){location.reload();return}
    const top=appearance.getBoundingClientRect().top;
    switchDesign(key);
    if(page==='devices')window.scrollBy(0,appearance.getBoundingClientRect().top-top);
  };
  if(legacy)return {translate,visible:()=>false,paint(){},sync(){}};
  appearance.lastChild.append(el('language'));
  one('.output').prepend(appearance);
  const quietNames={
    cs:'Tichý režim',da:'Stille tilstand',de:'Leiser Modus',el:'Αθόρυβη λειτουργία',en:'Quiet mode',
    es:'Modo silencioso',fi:'Hiljainen tila',fr:'Mode discret',he:'מצב שקט',hu:'Halk mód',id:'Mode senyap',
    it:'Modalità silenziosa',nb:'Stille modus',nl:'Stille modus',pl:'Tryb cichy',pt:'Modo silencioso',
    ro:'Mod silențios',ru:'Тихий режим',sk:'Tichý režim',sv:'Tyst läge',tr:'Sessiz mod',uk:'Тихий режим',
    vi:'Chế độ yên tĩnh','zh-CN':'轻声模式','zh-TW':'輕聲模式'
  };
  const quietRow=document.createElement('label');
  quietRow.id='quietRow';
  quietRow.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/></svg><span></span><bdi></bdi><input type="checkbox" role="switch" id="quietMode">';
  appearance.after(quietRow);
  const quiet=el('quietMode');
  quiet.disabled=true;
  quiet.onchange=async()=>{
    quiet.disabled=true;
    try{await set('quiet_mode',quiet.checked)}
    finally{quiet.checked=!!state?.quiet_mode;quiet.disabled=false}
  };
  oldOptions.hidden=true;
  const equalizer=document.createElement('section');
  equalizer.id='equalizer';
  equalizer.innerHTML='<h2>Equalizer</h2><h3 id="eqPresetTitle"></h3><div class="eqModes eqPresets" role="group" aria-labelledby="eqPresetTitle"></div><div class="eqBands"></div><h3 id="eqEffectTitle"></h3><div class="eqModes eqEffects" role="group" aria-labelledby="eqEffectTitle"></div><div class="eqActions"><small role="status"></small><button type="button"></button><button type="button"></button></div>';
  const profiles=['normal','analog','vinyl','concert','tape','voice','night','compact'];
  let loadedLanguage, copy;
  function panelCopy(locale=language){
    const labels=panelLabels[locale]||panelLabels[locale.split('-')[0]]||panelLabels.en;
    if(loadedLanguage!==labels){
      copy=Object.fromEntries(Object.entries(labels).map(([k,v])=>[k,v.split('|')]));
      loadedLanguage=labels;
    }
    return copy;
  }
  const eqWords=()=>panelCopy().effects;
  const [eqReset,eqApply]=equalizer.querySelectorAll('.eqActions button');
  const eqStatus=equalizer.querySelector('small');
  let eqDraft='',eqDirty=false;
  const eqModes=profiles.map(id=>{
    const button=document.createElement('button');
    button.onclick=()=>{eqDraft=id;eqChanged()};
    equalizer.querySelector('.eqEffects').append(button);
    return button;
  });
  const eqBands=['63','160','400','1k','2.5k','6.3k','12k'].map(hz=>{
    const label=document.createElement('label');
    label.innerHTML='<output></output><input type="range" min="-9" max="9" step="1" value="0"><b>'+hz+'<span> Hz</span></b>';
    const input=label.querySelector('input');
    input.ariaLabel=hz+' Hz';
    input.oninput=eqChanged;
    input.ondblclick=()=>{input.value=0;eqChanged()};
    equalizer.querySelector('.eqBands').append(label);
    return input;
  });
  // Seven gains in dB, in slider order. The selected effect is independent.
  const eqCurves=[
    [0,0,0,0,0,0,0],
    [5,4,1,-1,0,0,0],
    [3,2,-1,-2,2,3,2],
    [0,1,-1,2,3,2,1],
    [2,1,1,0,1,2,3],
    [1,0,0,0,1,1,2],
    [4,2,-2,-1,1,3,4],
    [-3,-2,0,2,4,1,0]
  ];
  const presetKeys=eqCurves.map(curve=>{
    const button=document.createElement('button');
    button.type='button';
    button.onclick=()=>{
      eqBands.forEach((input,i)=>input.value=curve[i]);
      eqChanged();
    };
    equalizer.querySelector('.eqPresets').append(button);
    return button;
  });
  function eqRender(){
    const names=panelCopy().presets;
    equalizer.querySelector('h2').textContent=names[10];
    equalizer.querySelector('#eqPresetTitle').textContent=names[0];
    equalizer.querySelector('#eqEffectTitle').textContent=names[1];
    presetKeys.forEach((button,i)=>{
      button.textContent=names[i+2];
      button.setAttribute('aria-pressed',String(eqCurves[i].every((db,j)=>db===+eqBands[j].value)));
    });
    const words=eqWords();
    eqModes.forEach((b,i)=>{b.textContent=words[i];b.setAttribute('aria-pressed',String(eqDraft===profiles[i]))});
    eqBands.forEach(input=>{
      const db=Number(input.value);input.style.setProperty('--value',((db+9)/18*100)+'%');
      input.previousElementSibling.value=(db>0?'+':'')+db+' dB';
      input.setAttribute('aria-valuetext',input.previousElementSibling.value);
    });
    eqReset.textContent=words[8];eqApply.textContent=words[9];eqApply.disabled=!eqDirty;
    eqStatus.textContent=words[10];
  }
  function eqChanged(){eqDirty=true;eqRender()}
  function eqLoad(config){
    eqDraft=config.effect;
    eqBands.forEach((b,i)=>b.value=config.bands[i]);
    eqRender();
  }
  eqReset.onclick=()=>{eqDirty=true;eqLoad({effect:'normal',bands:Array(7).fill(0)})};
  eqApply.onclick=async()=>{
    const value={effect:eqDraft,bands:eqBands.map(b=>Number(b.value))};
    eqApply.disabled=true;
    await set('equalizer',value);
    const ok=state.equalizer?.effect===value.effect&&value.bands.every((n,i)=>state.equalizer.bands[i]===n);
    eqDirty=!ok||value.effect!==eqDraft||eqBands.some((b,i)=>+b.value!==value.bands[i]);
    eqApply.disabled=!eqDirty;
    eqStatus.textContent=eqWords()[ok?11:12]+(ok?' · '+eqWords()[10]:'');
  };
  const podcasts=document.createElement('div');
  podcasts.id='podcasts';
  const podLabels=()=>panelCopy().podcasts;
  let words,podLang,podView=1,podMode=10,podToken=0,podFeed=null,podLib={},podBusy=false,podGenre='';
  const podNode=(tag,txt,cls='')=>{const n=document.createElement(tag);n.className=cls;n.textContent=txt;return n};
  const podBtn=(txt,fn,tip=txt)=>{const b=podNode('button',txt);b.type='button';b.title=b.ariaLabel=tip;b.onclick=fn;return b};
  const podReq=opts=>request('/command',{action:'podcast_lookup',...opts});
  const podTime=s=>[Math.floor(s/3600),Math.floor(s%3600/60),Math.floor(s%60)].map(n=>String(n).padStart(2,'0')).slice(s>=3600?0:1).join(':');
  const podCmd=(op,value,item,following)=>queue(async()=>{
    const result=await request('/command',{action:'podcast',op,value,item,following});
    render(result);
    if(['follow','community','remove','queued','enqueue','play','next'].includes(op)){
      await podLibrary();
      if(podFeed)podEpisodes();else if(podView>=3||podMode===14)podBrowse();
    }
  });
  async function podLibrary(){podLib=await request('/command',{action:'podcast_library'})}
  function podInit(){
    words=podLabels();podLang=language;
    podcasts.innerHTML='<div class="podPlayer"><div class="trackInfo"></div><div class="podKeys"></div><div class="podProgress"><input type="range" min="0" step="1"><output></output></div></div><details class="podOptions"><summary></summary><div class="podPrefs"></div></details><form><input type="search"><select></select></form><div class="podTabs"></div><div class="podModes"></div><div class="podMsg" role="status"></div><div class="podList"></div>';
    const keys=one('#podcasts .podKeys');
    const seek=d=>podCmd('seek',Math.max(0,state.podcast.position+d));
    for(const [op,label,fn] of [['prev','−15',()=>seek(-15)],['play','▶',()=>podCmd('toggle')],['skip','+30',()=>seek(30)],['next','▶|',()=>podCmd('next')],['stop','■',()=>podCmd('stop')]]){
      const b=podBtn(label,fn);b.dataset.op=op;keys.append(b);
    }
    const slider=one('#podcasts input');
    slider.ariaLabel=words[0];
    slider.onchange=()=>{podBusy=false;podCmd('seek',+slider.value)};
    slider.oninput=()=>{podBusy=true;one('#podcasts output').textContent=podTime(+slider.value)};
    slider.onblur=slider.onpointercancel=()=>podBusy=false;
    one('#podcasts summary').textContent=words[40];
    const prefs=one('#podcasts .podPrefs');
    for(const [op,index,values] of [['speed',30,[.75,1,1.25,1.5,1.75,2]],['timer',22,[0,10,15,30,45,60,90,120]],['auto',20],['finish',21]]){
      const l=podNode('label',words[index]),input=podNode(values?'select':'input','');
      input.dataset.pref=op;
      if(values)for(const v of values)input.add(new Option(v?v+(op==='speed'?'×':' min'):words[38],v));
      else input.type='checkbox';
      input.onchange=()=>podCmd(op,values?+input.value:input.checked);
      l.append(input);prefs.append(l);
    }
    const form=one('#podcasts form'), box=form.firstChild, select=form.lastChild;
    box.placeholder=box.ariaLabel=words[6];
    select.ariaLabel=words[9];
    const locales=['pl-PL','de-DE','en-US','it-IT','fr-FR','es-ES','cs-CZ','da-DK','el-GR','fi-FI','he-IL','hu-HU','id-ID','ja-JP','ko-KR','nb-NO','nl-NL','pt-BR','ro-RO','ru-RU','sk-SK','sv-SE','tr-TR','uk-UA','vi-VN','zh-CN','zh-TW','hi-IN','ar-SA','th-TH','en-GB','pt-PT'];
    const names=new Intl.DisplayNames([language],{type:'language'});
    const flag=cc=>Array.from(cc,c=>String.fromCodePoint(c.charCodeAt(0)+127397)).join('');
    for(const [id,title] of [['auto','Auto · '+names.of(language)],['local',words[8]],['all',words[9]],...locales.map(l=>[l,flag(l.slice(-2))+' '+names.of(l)])])select.add(new Option(title,id));
    try{select.value=localStorage.getItem('podLocale')||'auto'}catch{}
    if(!select.value)select.value='auto';
    select.onchange=()=>{
      try{localStorage.setItem('podLocale',select.value)}catch{}
      podBrowse(1,10);
    };
    form.onsubmit=e=>{e.preventDefault();podBrowse(1,7)};
    const submit=podBtn(words[7],()=>form.requestSubmit());form.append(submit);
    for(let i=1;i<=5;i++){const tab=podBtn(words[i],()=>podBrowse(i,10));tab.dataset.tab=i;one('#podcasts .podTabs').append(tab)}
  }
  function podRows(list){
    if(!list)return;

    const out=one('#podcasts .podList');
    out.replaceChildren();
    if(!list.length){out.textContent=words[23];return}
    list.forEach((item,i)=>{
      const row=podNode('div','','podRow');
      const action=podBtn('',()=>item.url?(podView===5?podCmd('queued',i,{id:item.id}):podCmd('play',0,item,list.slice(i+1,i+11))):podOpen(item.feed),item.title);
      const cover=podNode('span',String(i+1).padStart(2,'0'),'podArt');
      if(item.cover&&i<32){
        const img=new Image();img.loading='lazy';img.referrerPolicy='no-referrer';img.alt='';
        img.onerror=()=>cover.textContent='♪';img.src=item.cover;cover.replaceChildren(img);
      }
      const info=podNode('span','');
      info.append(podNode('b',item.title),podNode('small',[item.artist,item.position?podTime(item.position):'',item.duration?podTime(item.duration):'',item.language?.toUpperCase()].filter(Boolean).join(' · ')));
      action.append(cover,info,podNode('span',item.url?'▶':'›'));
      row.append(action);
      if(item.url)row.append(podView===5?podBtn('×',()=>podCmd('remove',i,{id:item.id}),words[29]):podBtn(podLib.queue?.some(e=>e.id===item.id)?'✓':'+',()=>podCmd('enqueue',0,item),words[28]));
      else if(item.apple){
        const a=podNode('a','Apple Podcasts');a.href=item.apple;a.target='_blank';a.rel='noopener noreferrer';row.append(a);
      }
      out.append(row);
    });
  }
  function podEpisodes(){
    const {show,episodes}=podFeed,tools=one('#podcasts .podModes');
    const filter=podNode('input','');filter.placeholder=words[35];filter.type='search';
    filter.oninput=()=>podRows(episodes.filter(e=>e.title.toLowerCase().includes(filter.value.toLowerCase())));
    tools.replaceChildren(podBtn('‹ '+words[26],()=>podBrowse(podView,podMode,podGenre)),podBtn(words[podLib.follows?.[show.feed]?17:16],()=>podCmd('follow',0,show)),podBtn(words[podLib.community?.[show.feed]?19:18],()=>podCmd('community',0,show)),filter);
    const lang=podLanguage().lang;
    one('#podcasts .podMsg').textContent=[show.title,show.language&&show.language!==lang&&lang?words[32]+' · '+show.language:show.language].filter(Boolean).join(' — ');
    podRows(episodes);
  }
  async function podOpen(feed){
    const token=++podToken,msg=one('#podcasts .podMsg');
    msg.textContent=words[31];
    try{
      const data=await podReq({feed});
      if(token!==podToken)return;
      podFeed=data;podEpisodes();
    }catch{if(token===podToken)msg.textContent=words[24]}
  }
  function podLanguage(){
    const v=one('#podcasts form select').value;
    const locale=new Intl.Locale(['auto','all','local'].includes(v)?language:v).maximize();
    return {all:v==='all',country:locale.region,lang:['all','local'].includes(v)?'':locale.language,local:v==='local'};
  }
  async function podBrowse(view=1,mode=10,genre=''){
    const token=++podToken;
    podView=view;podMode=mode;podGenre=genre;podFeed=null;
    const msg=one('#podcasts .podMsg'),tools=one('#podcasts .podModes');
    for(const tab of podcasts.querySelectorAll('[data-tab]'))tab.ariaPressed=String(+tab.dataset.tab===view);
    msg.textContent=words[31];tools.replaceChildren();one('#podcasts .podList').replaceChildren();
    try{
      await podLibrary();
      if(token!==podToken)return;
      msg.textContent='';
      if(view>2)return podRows(view===3?Object.values(podLib.follows):view===4?Object.values(podLib.history).reverse():podLib.queue);
      if(view===1){
        for(let i=10;i<=15;i++){const b=podBtn(words[i],()=>podBrowse(1,i));b.ariaPressed=String(i===mode);tools.append(b)}
        tools.append(podBtn(words[39],()=>podBrowse(1,39)));
      }else{
        const labels=panelCopy().genres;
        [1533,1487,1488,1503,1321,1303,1489,1318,1498,1310,1545].forEach((g,i)=>{const b=podBtn(labels[i],()=>podBrowse(2,10,g));b.ariaPressed=String(g===genre);tools.append(b)});
        if(!genre)return;
      }
      if(mode===14){msg.textContent=words[36];return podRows(Object.values(podLib.community))}
      const left=state.podcast?.remaining;
      if(mode===15&&!left){msg.textContent=words[25];return}
      const {country,lang,local,all}=podLanguage();
      const code=local?(await regionByIP()||country):country;
      if(token!==podToken)return;
      const term=mode===7||mode===39?one('#podcasts form input').value.trim():mode===13?panelCopy(lang?lang+'-'+country:language).podcasts[13]:'';
      if(mode===7&&!term)return podBrowse(1,10);
      if(/^https?:\/\//i.test(term))return podOpen(term);
      msg.textContent=words[31];
      const markets=all?[...new Set([code,'US','DE','FR','ES','JP'])]:[code];
      let list=[];
      const seen=new Set();
      for(let i=0;i<markets.length;i+=2){
        if(token!==podToken)return;
        const batch=await Promise.all(markets.slice(i,i+2).map(country=>podReq({country,term,genre,episodes:mode===39}).catch(err=>{if(!all)throw err;return []})));
        if(token!==podToken)return;
        for(const results of batch)for(const r of results.slice(0,all?8:30)){
          const id=r.url||r.feed;
          if(!seen.has(id)){list.push(r);seen.add(id)}
        }
        if(all&&mode!==15)podRows(list);
      }
      if(token!==podToken)return;
      msg.textContent='';
      if(mode===11)list.sort((a,b)=>(Date.parse(b.date)||0)-(Date.parse(a.date)||0));
      if(mode===12)list.sort(()=>Math.random()-.5);
      if(mode===15){
        msg.textContent=words[34]+' ≈ '+podTime(left);
        const pool=Object.values(podLib.follows).concat(list).slice(0,6);
        const matches=[];
        for(let i=0;i<pool.length;i+=2){
          if(token!==podToken)return;
          const pair=await Promise.all(pool.slice(i,i+2).map(s=>podReq({feed:s.feed}).catch(()=>null)));
          if(token!==podToken)return;
          for(const data of pair)if(data&&(!lang||!data.show.language||lang===data.show.language))matches.push(...data.episodes.filter(e=>e.duration&&e.duration/state.podcast.speed<=left));
          podRows(matches.sort((a,b)=>b.duration-a.duration).slice(0,25));
        }
        return;
      }
      podRows(list);
    }catch{if(token===podToken)msg.textContent=words[24]}
  }
  function podSync(){
    if(!words||podLang!==language){podInit();if(page==='podcast')podBrowse()}
    const p=state.podcast||{},item=p.track;
    if(page==='podcast'&&podView===5&&podLib.queue&&p.queued!==undefined&&p.queued!==podLib.queue.length&&!podFeed){
      const token=podToken;
      podLibrary().then(()=>{if(token===podToken)podRows(podLib.queue)}).catch(()=>{});
    }
    if(page==='podcast'&&state.notice==='playback_error'&&!state.radio)one('#podcasts .podMsg').textContent=t('Błąd odtwarzania');
    const info=one('#podcasts .trackInfo'), keys=one('#podcasts .podKeys');
    const active=item&&state.playing==='podcast';
    one('.podPlayer').hidden=!item;
    if(item){
      info.dataset.song=item.title;
      if(info.dataset.id!==item.id){
        info.dataset.id=item.id;
        info.replaceChildren(podNode('b',item.title),podNode('small',item.artist));
        if(item.cover){const img=new Image();img.alt='';img.referrerPolicy='no-referrer';img.src=item.cover;img.onerror=()=>img.remove();info.prepend(img)}
      }
      const toggle=keys.children[1];
      toggle.dataset.op=active?'pause':'play';toggle.textContent=active?'Ⅱ':'▶';toggle.ariaLabel=words[active?37:27];
      keys.children[3].disabled=!p.queued;
      const bar=one('.podProgress input');
      if(!podBusy){
        bar.disabled=!item.duration;bar.max=item.duration||1;bar.value=p.position;
        one('#podcasts output').textContent=podTime(p.position)+' / '+podTime(item.duration);
      }
    }
    for(const field of podcasts.querySelectorAll('[data-pref]')){
      if(field===document.activeElement)continue;
      const key=field.dataset.pref;
      if(key==='timer'){
        if(!p.timer)field.value=0;
        field.parentNode.firstChild.nodeValue=words[22]+(p.timer?' · '+podTime(p.timer):'');
      }else if(field.type==='checkbox')field.checked=!!p[key];
      else field.value=p[key]||1;
    }
  }

  const panels={podcast:podcasts,radio:one('.radioGroup'),spotify:el('spotifyDeck'),youtube:el('youtubeDeck'),
    alerts:one('.eventsCard'),equalizer,devices:one('.output')};
  const main=one('main');
  const nav=document.createElement('nav');
  nav.id='workspaceNav';
  one('header').append(nav);
  const stage=document.createElement('div');
  stage.id='stage';
  stage.innerHTML='<div id="headline"></div><canvas id="signal" aria-hidden="true"></canvas><div id="dial"><div id="presets"></div><input id="tune" type="range" min="0" value="0"></div>';
  main.before(stage);
  const scope=one('.nativeScope');
  stage.append(scope);
  stage.insertBefore(host,el('dial'));
  const player=document.createElement('footer');
  player.id='transport';
  player.innerHTML='<button id="playingTitle"></button><div id="keys"><button id="prevSource">◀</button><button id="toggleSource"></button><button id="nextSource">▶</button></div><button id="outputLink" data-icon="speaker"></button>';
  el('volume').addEventListener('input',e=>player.style.setProperty('--level',e.target.value*100/e.target.max+'%'));
  player.insertBefore(one('.masterLevel'),player.lastChild);
  document.body.append(player,el('bluetoothDialog'),el('usbDialog'));
  main.append(panels.spotify,panels.youtube,podcasts,equalizer,panels.devices);
  el('routeFields').hidden=false;
  el('routeToggle').hidden=true;
  const workshop=buildWorkshop(()=>panelCopy().workshop);
  const library=one('.libraryCard');
  const radio=one('.radioCard');
  const catalog=one('.catalogCard');
  const directory=document.createElement('div');
  directory.id='stationDirectory';
  catalog.append(directory);

  const bankMessage=document.createElement('small');
  bankMessage.id='bankMessage';
  bankMessage.setAttribute('aria-hidden','true');
  stage.append(bankMessage);
  const statusNode=el('catalogStatus');
  new MutationObserver(()=>{bankMessage.textContent=statusNode.textContent}).observe(statusNode,{subtree:true,characterData:true,childList:true});
  const dial=el('dial');
  el('results').before(dial);
  const knob=el('volume');
  let levelEditing=false;
  knob.addEventListener('input',()=>{levelEditing=true});
  knob.onchange=()=>{
    levelEditing=false;
    send({action:'set',key:knob.dataset.setting||'volume',value:+knob.value,quiet_mode:state?.quiet_mode});
  };
  let drag=null;
  knob.addEventListener('pointerdown',e=>{
    if(design!=='analog'||e.button!==0||drag)return;
    e.preventDefault();
    knob.focus({preventScroll:true});
    knob.setPointerCapture(e.pointerId);
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,value:Number(knob.value)};
  });
  knob.addEventListener('pointermove',e=>{
    if(drag?.id!==e.pointerId)return;
    const dx=e.clientX-drag.x,dy=drag.y-e.clientY;
    knob.value=drag.value+Math.round((Math.abs(dx)>Math.abs(dy)?dx:dy)*knob.max/160);
    knob.dispatchEvent(new Event('input',{bubbles:true}));
  });
  function finishDial(e){
    if(drag?.id!==e.pointerId)return;
    const initial=drag.value;
    drag=null;
    levelEditing=false;
    if(e.type==='pointercancel'){knob.value=initial;knob.oninput();gainSync()}
    else if(Number(knob.value)!==initial)knob.dispatchEvent(new Event('change',{bubbles:true}));
    knob.blur();
  }
  for(const event of ['pointerup','pointercancel','lostpointercapture'])knob.addEventListener(event,finishDial);
  const tracks=[];
  for(const key of Object.keys(cues)){
    const lane=document.createElement('canvas');
    lane.width=480;
    lane.height=60;
    lane.className='waveLane';
    lane.setAttribute('aria-hidden','true');
    el(key).parentNode.append(lane);
    tracks.push({key,lane});
  }
  function drawTracks(){
    for(const track of tracks){
      const value=el(track.key).value;

      const frequencies=notes[value];
      track.lane.hidden=!frequencies;
      if(!frequencies)continue;
      const lane=track.lane,scale=Math.min(devicePixelRatio||1,2);
      const w=Math.round(lane.clientWidth*scale),h=Math.round(lane.clientHeight*scale);
      if(!w||!h||(track.value===value&&w===lane.width&&h===lane.height))continue;
      track.value=value;
      lane.width=w;lane.height=h;
      const pen=lane.getContext('2d');
      pen.setTransform(w/480,0,0,h/60,0,0);
      pen.clearRect(0,0,480,60);
      pen.fillStyle='#a5d2ff';
      frequencies.forEach((hz,n)=>{
        for(let x=0;x<120;x+=2){
          const sample=x*68;
          const gain=Math.max(0,Math.min(1,sample/300,(7200-sample)/900));
          const amplitude=Math.abs(Math.sin(2*Math.PI*hz*sample/48000))*gain*27;
          pen.fillRect(n*120+x,30-amplitude,1.5,2*amplitude);
        }
      });
    }
  }
  const pages={radio:'Radio',spotify:'Spotify',youtube:'YouTube Music',podcast:'Podcasts',alerts:'Dźwięki drukarki',equalizer:'Equalizer',devices:'Settings'};
  let page=new URLSearchParams(location.search).get('page')==='podcast'?'podcast':'radio';
  function navigate(key){
    page=key;
    if(key!=='podcast')podToken++;
    if(key==='podcast'&&words&&!podFeed)podBrowse(podView,podMode,podGenre);
    catalog.style.minHeight='';
    root.dataset.view=key;
    positionStations();
    for(const [id,panel] of Object.entries(panels)){
      panel.hidden=id!==key;
      nav.querySelector('[data-page="'+id+'"]').setAttribute('aria-pressed',String(id===key));
    }
    library.hidden=key!=='alerts';
    stage.hidden=key==='equalizer';
    sync();
    window.scrollTo(0,0);
  }
  for(const id of Object.keys(pages)){
    const button=document.createElement('button');
    button.dataset.page=id;
    button.onclick=()=>navigate(id);
    nav.append(button);
  }
  const paths={
    devices:'M10 2h4l.7 2.7 2 .9 2.5-1.3 2 3.5-2 2 .2 2.2-.2 2.2 2 2-2 3.5-2.5-1.3-2 .9L14 22h-4l-.7-2.7-2-.9-2.5 1.3-2-3.5 2-2L4.6 12l.2-2.2-2-2 2-3.5 2.5 1.3 2-.9ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
    level:'M2 9H6L12 4V20L6 15H2ZM16 8Q20 12 16 16M19 5Q26 12 19 19',
    radio:'M4 4Q-3 12 4 20M8 7Q3 12 8 17M20 4Q27 12 20 20M16 7Q21 12 16 17M10 12a2 2 0 1 0 4 0a2 2 0 1 0-4 0',
    spotify:'M1 7Q11 1 23 7M4 12Q12 7 20 12M7 17Q12 14 17 17',
    podcast:'M9 10a3 3 0 1 1 6 0 3 3 0 1 1-6 0M9 16Q12 14 15 16L14 22H10ZM6 15a8 8 0 1 1 12 0M4 19a11 11 0 1 1 16 0',
    youtube:'M1 12a11 11 0 1 0 22 0a11 11 0 1 0-22 0M10 8L16 12L10 16Z',
    alerts:'M3 19Q6 16 6 9a6 6 0 0 1 12 0Q18 16 21 19ZM10 22Q12 24 14 22M12 1V3',
    heart:'M12 21L3 12C-3 4 7 0 12 7C17 0 27 4 21 12Z',
    search:'M2 10a8 8 0 1 0 16 0a8 8 0 1 0-16 0M16 16L22 22'
  };
  function glyph(id){
    if(design==='kiln'&&id==='level')return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="3"/><path d="M5 10a7 7 0 0 1 11-4M19 14a7 7 0 0 1-11 4"/></svg>';
    if(id==='equalizer')return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"><path d="M3 10v4m4.5-9v14M12 2v20m4.5-15v10M21 10v4"/></svg>';
    return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[id]+'"/></svg>';
  }
  const machineMark=document.createElement('span');
  machineMark.className='kilnMark';
  machineMark.ariaHidden='true';
  machineMark.innerHTML='<svg viewBox="0 0 36 36" width="36" height="36" fill="currentColor"><path d="M7 1h22v4H7zm2 6h18v4H9zm-2 6h22v6H7zm5 8h12l-5 6h-2Z"/><path fill="none" stroke="#fc8338" stroke-width="3" d="M18 28v3H3m18 0h12"/></svg>';
  one('header h1').prepend(machineMark);
  const narrowNav=matchMedia('(max-width: 500px)');
  narrowNav.addEventListener('change',labels);
  const shortAlerts={cs:'Zvuky',da:'Lyde',de:'Töne',el:'Ήχοι',en:'Chimes',es:'Avisos',fi:'Äänet',fr:'Sons',
    he:'צלילים',hu:'Hangok',id:'Nada',it:'Suoni',nb:'Lyder',nl:'Tonen',pl:'Dzwonki',pt:'Sons',ro:'Sunete',
    ru:'Звуки',sk:'Zvuky',sv:'Ljud',tr:'Sesler',uk:'Звуки',vi:'Âm báo',zh:'提示音'};
  function labels(){
    workshop.translate();
    eqRender();
    translate();
    quietRow.querySelector('span').textContent=quietNames[language]||quietNames[language.split('-')[0]]||quietNames.en;
    for(const b of nav.children){
      const id=b.dataset.page;
      b.textContent=id==='equalizer'?panelCopy().presets[10]:id==='podcast'?podLabels()[0]:id==='devices'?(settingsNames[language]||settingsNames[language.split('-')[0]]||'Settings'):
        language==='pl-PL'&&id==='alerts'?'Dzwonki':t(pages[id]);
      b.title=b.ariaLabel=b.textContent;
      if(narrowNav.matches){
        if(id==='equalizer')b.textContent='EQ';
        if(id==='alerts')b.textContent=shortAlerts[language.split('-')[0]]||b.textContent;
        if(id==='devices'&&b.textContent.length>10)b.textContent=({de:'Setup',fr:'Réglages',it:'Opzioni',nl:'Opties',nb:'Oppsett',sv:'Val',uk:'Опції',hu:'Opciók'})[language.split('-')[0]]||b.textContent;
      }
    }
    for(const b of nav.children)b.insertAdjacentHTML('afterbegin',glyph(b.dataset.page));

    randomTab.textContent=language==='zh-TW'?'隨機':({pl:'Losowe',de:'Zufall',es:'Aleatorias',fr:'Au hasard',it:'Casuali',nl:'Willekeurig',pt:'Aleatórias',cs:'Náhodné',sk:'Náhodné',hu:'Véletlen',tr:'Rastgele',uk:'Випадкові',ru:'Случайные',zh:'随机',ja:'ランダム',ko:'무작위',sv:'Slumpmässiga',da:'Tilfældige',fi:'Satunnaiset',ro:'Aleatorii',nb:'Tilfeldig',he:'אקראי',id:'Acak',vi:'Ngẫu nhiên'})[language.split('-')[0]]||'Random';
    searchBack.textContent='← '+t('Wstecz');
    regionLabels();
    knob.ariaLabel=t('Głośność');
    el('tune').ariaLabel=t('Stacja');
    el('prevSource').ariaLabel=t('Wstecz');
    el('nextSource').ariaLabel=t('Dalej');
  }
  // Alternate faceplates share the original station buttons, transport and volume setting.
  const faceNames={pulse:'Pulse',glass:'Black Glass',resonance:'Resonance',native:'Classic',mix:'Studio',night:'Night Shift',phosphor:'Phosphor',tape:'Studio Tape',waterfall:'Waterfall',contour:'Contour'};
  const badge=document.createElement('span');
  badge.id='faceName';
  one('header h1').after(badge);
  const rig=document.createElement('div');
  rig.id='mechanism';
  const gain=document.createElement('label');
  gain.id='gainControl';
  gain.innerHTML='<input type="range" min="0" max="100"><output></output>';
  const gainSlider=gain.firstChild;
  const gainSync=()=>{
    gainSlider.value=knob.value;
    gainSlider.ariaLabel=knob.ariaLabel;
    gain.lastChild.textContent=knob.value+'%';
    gain.style.setProperty('--angle',(-140+280*knob.value/knob.max)+'deg');
    gain.style.setProperty('--amount',knob.value*100/knob.max+'%');
  };
  knob.addEventListener('input',gainSync);
  for(const type of ['input','change'])gainSlider.addEventListener(type,()=>{
    knob.value=gainSlider.value;
    knob.dispatchEvent(new Event(type,{bubbles:true}));
    gainSync();
  });
  let dialDrag;
  gainSlider.onpointerdown=e=>{
    if(!['native','tape','glass'].includes(design)||e.button!==0)return;
    e.preventDefault();gainSlider.focus({preventScroll:true});gainSlider.setPointerCapture(e.pointerId);
    dialDrag=[e.clientX,e.clientY,+knob.value];
  };
  gainSlider.onpointermove=e=>{
    if(!dialDrag)return;
    gainSlider.value=dialDrag[2]+Math.round((e.clientX-dialDrag[0]+dialDrag[1]-e.clientY)*knob.max/200);
    gainSlider.dispatchEvent(new Event('input'));
  };
  gainSlider.onpointerup=gainSlider.onpointercancel=e=>{
    if(!dialDrag)return;
    if(e.type==='pointercancel'){
      levelEditing=false;
      dialDrag=null;
      gainSync();
      sync();
      return;
    }
    dialDrag=null;gainSlider.dispatchEvent(new Event('change'));
  };
  stage.append(rig,gain);
  let reels=[],needles=[],disc,counter,elapsed=0,beat=0,previousLow=null,turn=0,rigTime=0;
  function fitFace(key){
    root.toggleAttribute('data-face',!!faceNames[key]);
    badge.textContent=faceNames[key]||'';
    rig.replaceChildren();
    disc=counter=null;reels=[];needles=[];previousLow=null;beat=0;
    if(key==='tape'){
      rig.innerHTML='<div class="spools">'+('<div class="reel"><i></i><i></i><i></i><b></b></div>').repeat(2)+'<em>Studio Tape</em></div><div class="meters">'+['L','R'].map(ch=>'<div class="vu"><b>−20　−5　0　+3</b><i></i>VU<small>'+ch+'</small></div>').join('')+'</div>';
      counter=document.createElement('time');
      counter.className='tapeClock';
      rig.querySelector('.spools em').append(counter);
      reels=rig.querySelectorAll('.reel');needles=rig.querySelectorAll('.vu i');
    }
    if(key==='night'){
      rig.innerHTML='<button id="platter"><i></i><b>U1</b></button>';
      disc=rig.firstChild;
      disc.onclick=()=>el('toggleSource').click();
    }
    if(key==='mix'){
      for(const [id,title] of [['radio','Radio'],['spotify','Spotify'],['youtube','YouTube Music'],['podcast',podLabels()[0]]]){
        const lane=document.createElement('button');
        lane.dataset.lane=id;lane.textContent=title;lane.onclick=()=>navigate(id);
        rig.append(lane);
      }
    }
    if(key==='resonance'){
      rig.innerHTML='<button id="orbPlay"><span></span></button>';
      rig.firstChild.onclick=()=>transport('toggle');
    }
    if(key==='native')rig.innerHTML='<i>L</i><i>R</i>';
    gain.hidden=!['glass','native','night','waterfall','contour','tape','mix'].includes(key);
    rig.hidden=!rig.childElementCount;
    positionStations();
  }
  function positionStations(){
    // The station bank belongs to the receiver. Only the catalogue below changes tabs.
    const pin=page!=='devices'&&!!faceNames[design]&&(design!=='contour'||(page==='radio'&&(!picker.hidden||['countries','country','favorites'].includes(catalog.dataset.mode))));
    directory.hidden=!pin&&picker.hidden;
    if(pin&&directory.parentNode!==stage)stage.append(directory);
    if(!pin&&directory.parentNode!==catalog)catalog.append(directory);
    stage.toggleAttribute('data-presets',pin);
  }
  function updateFace(track,art,action){
    if(!dialDrag)gainSync();
    if(design==='resonance'){
      const orb=rig.firstChild, label=orb.firstChild;
      orb.ariaLabel=(action.ariaLabel||'')+' '+track;
      const key=JSON.stringify([track,art]);
      if(label.dataset.key!==key){
        label.dataset.key=key;
        label.textContent=track.slice(0,22);
        if(art)radioLogo(label,art);
      }
    }
    if(counter&&counter.title!==track){counter.title=track;elapsed=0;}
    if(disc){
      disc.ariaLabel=action.ariaLabel||track;
      const label=disc.lastChild;
      const id=JSON.stringify([art,track]);
      if(label.dataset.station!==id){
        label.dataset.station=id;
        label.textContent=track.length>22?track.slice(0,21)+'…':track;
        if(art)radioLogo(label,art);
      }
    }
    if(design==='mix'){
      for(const lane of rig.children){
        const id=lane.dataset.lane;
        if(id==='podcast'&&lane.textContent!==words[0])lane.textContent=words[0];
        lane.setAttribute('aria-pressed',String(id===state.playing));
      }
    }
  }
  function renderRig(frame){
    const time=performance.now(),dt=Math.min(100,time-rigTime);
    if(dt<12||stage.hidden||document.hidden)return;
    rigTime=time;
    const reduced=skinPanel.reduced();
    if(counter){
      if(frame.level)elapsed+=dt;
      const seconds=Math.floor(elapsed/1000);
      const timecode=[Math.floor(seconds/3600),Math.floor(seconds/60)%60,seconds%60].map(n=>String(n).padStart(2,'0')).join(' ');
      if(counter.textContent!==timecode)counter.textContent=timecode;
    }
    if(design==='mix'){
      for(const lane of rig.children){
        const active=lane.dataset.lane===(frame.source||state?.playing);
        lane.setAttribute('aria-pressed',String(active));
        lane.style.setProperty('--meter',(active?Math.min(100,Math.sqrt(frame.level)*120):0)+'%');
      }
    }
    if(design==='contour')directory.style.setProperty('--halo',(reduced?0:Math.min(11,Math.sqrt(frame.level)*18))+'px');
    if(design==='tape'||design==='night'){
      let rise=0;
      for(let j=0;j<32;j++)rise+=Math.max(0,frame.bands[j]-(previousLow?.[j]||0)-.012);
      previousLow??=new Float32Array(32);previousLow.set(frame.bands.subarray(0,32));
      beat=reduced||!frame.level?0:Math.max(Math.min(1,rise*2.2)*Math.min(1,Math.sqrt(frame.level*9)),beat*Math.exp(-dt/145));
      if(!reduced&&frame.level)turn+=dt*.055*Math.min(1,4*Math.sqrt(frame.level));
      for(const reel of reels)reel.style.transform='rotate('+turn+'deg) scale('+(1+.11*beat)+')';
      needles.forEach((v,i)=>v.style.transform='rotate('+(-54+108*Math.min(1,Math.sqrt(frame.rms[i])))+'deg)');
      if(disc)disc.firstChild.style.transform='rotate('+turn+'deg) scale('+(1+.085*beat)+')';
    }
    if(design==='native'){
      Array.from(rig.children).forEach((v,i)=>v.style.setProperty('--meter',Math.min(100,Math.sqrt(frame.rms[i])*100)+'%'));
    }
  }

  function switchDesign(key){
    bassFloor=bassEnvelope=0;lastBassHit=-Infinity;ripples.length=0;
    design=key;
    spectrum.fill(0);pulseMean.fill(0);pulseDrive.fill(0);energy=0;
    showWorldPads();
    fitFace(key);
    root.dataset.design=key;
    player.querySelector('.masterLevel svg')?.remove();
    player.querySelector('.masterLevel').insertAdjacentHTML('afterbegin',glyph('level'));
    labels();
    if(key==='night'||key==='tape'){
      applySkin('native');root.dataset.skin=key;el('skin').value=key;
    }else applySkin(skins.has(key)?key:'native');
    scope.hidden=key!=='native';
    el('signal').hidden=!host.hidden||key==='native'||key==='tape';
    dial.hidden=key!=='analog';
    refreshDial();
    panels.radio.prepend(catalog);
    navigate(page);
    if(state&&!canvas.hidden&&!stage.hidden){last=0;paint(AudioMeter.display)}
  }
  const station=el('station');
  const region=document.createElement('select'),dice=document.createElement('button');
  region.id='radioRegion';
  dice.id='rollStations';
  dice.type='button';
  dice.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor"><rect x="3" y="3" width="18" height="18" rx="4" fill="none" stroke="currentColor" stroke-width="1.6" transform="rotate(-10 12 12)"/><g transform="rotate(-10 12 12)"><circle cx="8" cy="8" r="1.6"/><circle cx="16" cy="8" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="8" cy="16" r="1.6"/><circle cx="16" cy="16" r="1.6"/></g></svg>';
  const picker=document.createElement('div');
  picker.id='radioPicker';
  picker.append(region,dice);
  directory.before(picker);
  const feedback=document.createElement('small');
  feedback.setAttribute('role','status');
  picker.prepend(feedback);
  const tabs=el('favorites').parentElement;
  tabs.id='radioTabs';
  const randomTab=document.createElement('button');
  randomTab.id='randomTab';
  randomTab.type='button';
  tabs.append(el('favorites'),randomTab,el('countries'));
  const searchBack=document.createElement('button');
  searchBack.type='button';
  searchBack.id='searchBack';
  tabs.after(searchBack);
  let lastTab='randomTab';
  // Keep the tab strip at the same viewport position when a long list collapses.
  function reserveCatalogSpace(){
    if(page!=='radio'||!scrollY){catalog.style.minHeight='';return}
    const bottomSpace=parseFloat(getComputedStyle(document.body).paddingBottom)||0;
    const needed=innerHeight-bottomSpace-catalog.getBoundingClientRect().top;
    catalog.style.minHeight=Math.max(0,Math.ceil(needed))+'px';
  }
  window.addEventListener('resize',()=>{catalog.style.minHeight=''});
  let worldwide=[],worldPending=false,worldMode=false;
  function showWorldPads(){
    const enabled=(!!faceNames[design]||design==='analog')&&catalog.dataset.mode==='countries';
    const entering=enabled&&!worldMode;
    worldMode=enabled;
    if(entering&&!worldPending)rollWorld();
  }
  let sampledRows,localSample=[];
  function presetBank(){
    if(!faceNames[design]&&design!=='analog')return null;
    if(worldMode)return worldwide;
    if(catalog.dataset.mode==='country'){
      if(sampledRows!==rows){
        sampledRows=rows;
        localSample=worldSample(rows.map(r=>r.item).filter(Boolean));
      }
      return localSample;
    }
    if(catalog.dataset.mode==='favorites'&&faceNames[design]){
      const saved=rows.map(r=>r.item).filter(Boolean);
      return design==='night'?saved:saved.slice(0,5);
    }
    return null;
  }
  function worldSample(pool){
    const unique=new Map(),countries=new Set(),first=[],rest=[];
    const previous=new Set(worldwide.map(r=>r.id));
    const shuffled=pool.slice();
    for(let i=shuffled.length-1;i>0;i--){
      const j=Math.floor(Math.random()*(i+1));
      [shuffled[i],shuffled[j]]=[shuffled[j],shuffled[i]];
    }
    shuffled.sort((a,b)=>Number(previous.has(a.id))-Number(previous.has(b.id)));
    for(const row of shuffled){
      const name=row.name.trim().toLowerCase();
      if(unique.has(name))continue;
      unique.set(name,row);
      if(row.countrycode&&!countries.has(row.countrycode)){
        countries.add(row.countrycode);first.push(row);
      }else rest.push(row);
    }
    return first.concat(rest).slice(0,5);
  }
  async function rollWorld(){
    if(!state)return;
    worldPending=true;
    if(!worldwide.length)worldwide=worldSample(state.stations);
    try{
      const pool=await request('/command',{action:'regional',country:'WORLD'});
      const sample=worldSample(pool);
      worldwide=sample.concat(state.stations.filter(r=>!sample.some(s=>s.id===r.id||s.name===r.name))).slice(0,5);
    }catch{
      worldwide=worldSample(worldwide.length?worldwide:state.stations);
    }finally{
      worldPending=false;
      if(worldMode){refreshDial();drawStationBank();}
    }
  }
  function showCatalog(mode){
    reserveCatalogSpace();
    catalog.dataset.mode=mode;
    showWorldPads();
    if(worldMode)drawStationBank();
    const random=mode==='random';
    const searching=mode==='search';
    if(!searching){
      lastTab=random?'randomTab':mode==='favorites'?'favorites':'countries';
      el('query').value='';
    }
    for(const button of tabs.children)button.setAttribute('aria-pressed',String(!searching&&button.id===lastTab));
    searchBack.hidden=!searching;
    picker.hidden=!random;
    positionStations();
    el('results').hidden=el('catalogStatus').hidden=random;
    if(random){
      generation++;
      catalogue=null;
      results([],mode);
      el('previous').hidden=el('next').hidden=true;
    }
  }
  randomTab.onclick=()=>showCatalog('random');
  searchBack.onclick=()=>el(lastTab).click();
  el('query').addEventListener('input',()=>{
    if(!el('query').value&&catalogue?.mode==='search')searchBack.click();
  });
  showCatalog('random');
  let regional=[],started=false,detected='',manual='';
  try{manual=localStorage.getItem('u1-radio-country')||''}catch{}
  function regionLabels(){
    const pl=language==='pl-PL';
    dice.title=dice.ariaLabel=pl?'Wylosuj 5 stacji':'Shuffle 5 stations';
    region.ariaLabel=t('Kraje');
    const auto=new Option('Auto (IP)','');
    const names=Intl.DisplayNames&&new Intl.DisplayNames([language],{type:'region',fallback:'none'});
    const codes='AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS XK YE YT ZA ZM ZW'.split(' ');
    const options=codes.map(c=>new Option(names?.of(c)||c,c)).sort((a,b)=>a.text.localeCompare(b.text,language));
    if(detected)auto.text='Auto · '+(names?.of(detected)||detected);
    const preferred=new Intl.Locale(language).maximize().region;
    const index=options.findIndex(option=>option.value===preferred);
    if(index>0)options.unshift(options.splice(index,1)[0]);
    region.replaceChildren(auto,...options);
    region.value=manual;
  }
  let detection;
  function regionByIP(){
    return detection??=detectRegion();
  }
  async function detectRegion(){
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),2500);
    try{
      const response=await fetch('https://api.country.is/',{signal:controller.signal,credentials:'omit',referrerPolicy:'no-referrer'});
      const {country}=await response.json();
      if(/^[A-Z]{2}$/.test(country))return country;
    }catch{}finally{clearTimeout(timer)}
    for(const locale of [...navigator.languages,language]){
      try{const code=new Intl.Locale(locale).region;if(code)return code}catch{}
    }
    return new Intl.Locale(language).maximize().region;
  }
  async function roll(){
    if(dice.disabled)return;
    dice.disabled=region.disabled=true;
    feedback.textContent=t('Pobieranie katalogu…');
    try{
      if(!manual&&!detected)detected=await regionByIP();
      regionLabels();
      const pool=await request('/command',{action:'regional',country:manual||detected});
      const previous=new Set([...station.options].map(row=>row.text.toLowerCase()));
      const unique=new Map();
      for(const row of pool)unique.set(row.name.toLowerCase(),row);
      const shuffled=Array.from(unique.values());
      for(let i=shuffled.length-1;i>0;i--){
        const j=Math.floor(Math.random()*(i+1));
        [shuffled[i],shuffled[j]]=[shuffled[j],shuffled[i]];
      }
      const fresh=shuffled.filter(r=>!previous.has(r.name.toLowerCase()));
      const next=[...fresh,...shuffled.filter(r=>previous.has(r.name.toLowerCase()))].slice(0,5);
      if(!next.length)throw Error();
      regional=next;
      station.replaceChildren(...regional.map(s=>new Option(s.name,s.id)));
      if(regional.some(s=>s.id===state.active_station))station.value=state.active_station;
      feedback.textContent=next.length<5?String(next.length)+' / 5':'';
      updatePreset();
    }catch{
      feedback.textContent=language==='pl-PL'?'Brak stacji. Spróbuj ponownie.':'No stations. Try again.';
    }finally{refreshDial();drawStationBank();dice.disabled=region.disabled=false}
  }
  region.onchange=()=>{
    manual=region.value;
    if(!manual){detected='';detection=null}
    try{localStorage.setItem('u1-radio-country',manual)}catch{}
    roll();
  };
  dice.onclick=roll;
  let dialKey='',dialItems=[],dialIndex=0;
  function refreshDial(){
    if(design!=='analog'||!state)return;
    const mode=catalogue?.mode||'random';
    const items=presetBank()??(mode==='random'?Array.from(station.options,o=>({id:o.value,name:o.text})):rows.map(r=>r.item).filter(Boolean));
    dial.hidden=!items.length;
    const key=JSON.stringify([language,mode,items.map(r=>[r.id,r.name]),state.favorites]);
    if(key!==dialKey){
      dialKey=key;
      dialItems=items;
      dialIndex=0;
      el('presets').replaceChildren(...items.map((item,index)=>{
        const slot=document.createElement('div'),b=document.createElement('button'),save=document.createElement('button');
        slot.className='presetSlot';
        b.dataset.number=String(index+1).padStart(2,'0');
        b.ariaLabel=b.title=item.name;
        const caption=document.createElement('span');
        caption.textContent=item.name;
        b.append(caption);
        if(['random','countries','country'].includes(mode)){
          const keycap=document.createElement('i');
          keycap.className='presetKey';
          keycap.setAttribute('aria-hidden','true');
          keycap.dataset.slot=b.dataset.number;
          radioLogo(keycap,regional.find(r=>r.id===item.id)||state.stations.find(r=>r.id===item.id)||item);
          b.append(keycap);
        }
        b.onclick=()=>playback(item.id);
        const saved=state.favorites.includes(item.id);
        save.className='presetHeart';
        save.setAttribute('aria-pressed',String(saved));
        save.ariaLabel=t(saved?'Usuń z ulubionych':'Dodaj do ulubionych')+' · '+item.name;
        save.innerHTML=glyph('heart');
        save.onclick=()=>favorite(item.id);
        slot.append(b,save);
        return slot;
      }));
    }
    const current=items.findIndex(item=>item.id===state.active_station);
    if(state.radio&&current>=0)dialIndex=current;
    el('tune').max=Math.max(0,items.length-1);
    el('tune').disabled=items.length<2;
    if(!el('tune').matches(':active'))el('tune').value=dialIndex;
    el('tune').setAttribute('aria-valuetext',items[dialIndex]?.name||'');
    el('presets').querySelectorAll('[data-number]').forEach((b,i)=>b.setAttribute('aria-pressed',String(i===(state.radio?current:dialIndex))));
  }
  function tune(index){
    if(!station.length)return;
    station.selectedIndex=(index+station.length)%station.length;
    updatePreset();
    if(state.radio&&state.active_station!==station.value)playback(station.value);
  }
  el('tune').oninput=e=>e.target.setAttribute('aria-valuetext',dialItems[e.target.value]?.name||'');
  el('tune').onchange=e=>{
    const item=dialItems[e.target.value];
    if(item&&(!state.radio||state.active_station!==item.id))playback(item.id);
  };
  function source(){
    if(state?.podcast?.track&&(state.playing==='podcast'||!state.playing))return 'podcast';
    return ['spotify','youtube'].includes(state?.playing)?state.playing:'radio';
  }
  function transport(action){
    if(source()==='radio'){
      const bank=presetBank();
      if(bank&&action!=='toggle'&&bank.length<2)return;
      if(bank?.length){
        const index=bank.findIndex(s=>s.id===state.active_station);
        if(action==='toggle'&&state.radio)el('playerToggle').click();
        else{
          const step=action==='prev'?-1:action==='next'?1:0;
          const i=index<0?(step<0?bank.length-1:0):(index+step+bank.length)%bank.length;
          playback(bank[i].id);
        }
        return;
      }
      if(design==='analog'&&page==='radio'&&dialItems.length){
        const index=dialItems.findIndex(r=>r.id===state.active_station);
        if(action==='toggle'){
          if(state.radio)el('playerToggle').click();
          else playback(dialItems[dialIndex].id);
        }else{
          const step=action==='next'?1:-1;
          const target=index<0?(step>0?0:dialItems.length-1):(index+step+dialItems.length)%dialItems.length;
          if(!state.radio||target!==index)playback(dialItems[target].id);
        }
        return;
      }
      if(action==='toggle')el('playerToggle').click();
      else if(state.radio&&!Array.from(station.options).some(o=>o.value===state.active_station))tune(action==='next'?0:station.length-1);
      else tune(station.selectedIndex+(action==='next'?1:-1));
    }else{
      const selector=action==='toggle'?'[data-op=play],[data-op=pause]':'[data-op='+action+']';
      panels[source()].querySelector(selector)?.click();
    }
  }
  el('prevSource').onclick=()=>transport('prev');
  el('nextSource').onclick=()=>transport('next');
  el('toggleSource').onclick=()=>transport('toggle');
  el('outputLink').onclick=()=>navigate('devices');
  el('playingTitle').onclick=()=>navigate(source());
  const headline=el('headline');
  const motion=matchMedia('(prefers-reduced-motion: reduce)');
  let scrollTitle;
  function fitStationTitle(){
    scrollTitle?.cancel();
    const text=headline.querySelector('.stationTitle');
    if(!text||motion.matches)return;
    const distance=text.offsetWidth-text.parentElement.clientWidth;
    if(distance<=1||!text.parentElement.clientWidth)return;
    const travel=Math.max(1800,1000*distance/Math.max(46,text.offsetHeight*.92));
    const duration=travel*2+3000;
    const end='translateX('+(-distance)+'px)';
    scrollTitle=text.animate([
      {transform:'translateX(0)',offset:0},
      {transform:'translateX(0)',offset:1800/duration},
      {transform:end,offset:(1800+travel)/duration},
      {transform:end,offset:(3000+travel)/duration},
      {transform:'translateX(0)',offset:1}
    ],{duration,iterations:Infinity});
  }
  const titleSize=new ResizeObserver(fitStationTitle);
  motion.addEventListener('change',fitStationTitle);
  let previousStations='',lastRadioId='';
  function sync(){
    if(!state)return;
    workshop.sync();
    quietRow.hidden=typeof state.quiet_mode!=='boolean';
    quiet.checked=!!state.quiet_mode;
    quiet.disabled=false;
    quietRow.querySelector('bdi').textContent='≤ '+state.quiet_limit+'%';
    root.toggleAttribute('data-quiet',quiet.checked);
    podSync();
    const cfg=state.equalizer;
    if(!eqDirty&&cfg&&(cfg.effect!==eqDraft||eqBands.some((b,i)=>+b.value!==cfg.bands[i])))eqLoad(cfg);
    const playingId=state.radio?state.active_station:'';
    if(playingId!==lastRadioId){
      lastRadioId=playingId;
      const playingOption=Array.from(station.options).find(o=>o.value===playingId);
      if(playingOption)station.selectedIndex=playingOption.index;
    }
    if(!started&&page==='radio'){started=true;roll()}
    if(design==='mix'&&page==='alerts')drawTracks();
    const playingMusic=['spotify','youtube'].includes(state.playing);
    const setting=page==='alerts'?'volume':
      (playingMusic||state.music_player?.track?.title)?'music_volume':
      (state.radio||state.podcast?.track)?'radio_volume':
      ['spotify','youtube'].includes(page)?'music_volume':
      ['radio','podcast'].includes(page)?'radio_volume':'volume';
    const limit=quiet.checked?state.quiet_limit:100;
    if(+knob.max!==limit||+gainSlider.max!==limit){
      drag=dialDrag=null;
      levelEditing=false;
      gainSlider.max=knob.max=limit;
    }
    if(!drag&&!dialDrag&&!levelEditing){
      knob.dataset.setting=setting;
      knob.value=state[setting];
      knob.oninput();
    }
    knob.ariaLabel=setting==='volume'?t('Głośność')+' · '+t('Dźwięki drukarki'):
      setting==='radio_volume'&&!state.podcast?.track&&page!=='podcast'?t('Głośność radia'):t('Głośność');
    knob.title=gainSlider.title=knob.ariaLabel+' · '+knob.value+'%';
    const music=source()!=='radio';
    const target=panels[source()];
    pages.podcast=words[0];
    const track=music?(target.querySelector('.trackInfo').dataset.song||pages[source()]):el('nowPlaying').textContent;
    const control=music?target.querySelector('[data-op=play],[data-op=pause]'):el('playerToggle');
    const title=el('playingTitle');
    const art=!music?{id:state.radio?state.active_station:station.value,...(state.radio?state.active_art:regional.find(r=>r.id===station.value))}:null;
    if(faceNames[design])updateFace(track,art,control);
    title.classList.toggle('musicTitle',music);
    const titleKey=JSON.stringify([track,art]);
    if(title.dataset.track!==titleKey){
      title.dataset.track=titleKey;
      const trackName=document.createElement('span');
      trackName.className='trackName';
      trackName.textContent=track;
      title.replaceChildren(trackName);
      title.title=track;
      if(art)radioLogo(title,art);
    }
    const overlay=music||state.radio||(faceNames[design]&&design!=='contour');
    const headingView=overlay?'radio':page;
    const heading=overlay?track:page==='alerts'?t('Dźwięki drukarki'):page==='radio'?el('nowPlaying').textContent:pages[page];
    if(headline.title!==heading||headline.dataset.view!==headingView){
      titleSize.disconnect();
      scrollTitle?.cancel();
      const label=document.createElement('span');
      headline.title=heading;
      headline.dataset.view=headingView;
      headline.replaceChildren(label);
      if(headingView==='radio'){
        const text=document.createElement('span');
        text.className='stationTitle';
        text.textContent=heading;
        label.append(text);
        titleSize.observe(label);
        titleSize.observe(text);
      }else label.textContent=heading;
    }
    el('outputLink').textContent=el('outputName').textContent;
    el('toggleSource').dataset.icon=music?(control.dataset.op==='pause'?'pause':'play'):control.dataset.icon;
    el('toggleSource').disabled=control.disabled;
    el('toggleSource').ariaLabel=control.getAttribute('aria-label');

    {
      const output=el('outputLink');
      output.title=output.textContent;
      output.textContent=output.textContent.replace(/ USB Audio( Device)?$/i,'');
      player.style.setProperty('--level',knob.value*100/knob.max+'%');
      const status=music?(track===pages[source()]?'':pages[source()]):state.radio?(state.playing==='radio'&&language==='pl-PL'?'Na żywo':el('playState').textContent):'';
      const radioLabel=!music&&state.playing==='radio'&&state.notice!=='playback_error'&&['native','night','phosphor','waterfall','mix','analog','tape'].includes(design);
      el('headline').dataset.live=headingView==='radio'?(radioLabel?(design==='night'?pages.radio:pages.radio+' \u00b7 '+status):status):'';
      el('playingTitle').dataset.live=status;
      const submit=el('search').querySelector('button');
      if(!submit.querySelector('svg'))submit.insertAdjacentHTML('afterbegin',glyph('search'));
      el('query').placeholder=language==='pl-PL'?'Szukaj stacji':t('Nazwa stacji');
      el('outputLink').dataset.icon=state.bluetooth_output?'bluetooth':'usb';
    }

    refreshDial();
    drawStationBank();
  }
  function drawStationBank(){
    if(!state)return;
    const savedPads=!!faceNames[design]&&catalog.dataset.mode==='favorites';
    const bank=presetBank();
    const count=bank?.length??(design==='analog'&&page==='radio'?dialItems.length:station.length);
    for(const action of ['prev','next']){
      const button=panels[source()].querySelector('[data-op='+action+']');
      el(action+'Source').disabled=source()==='radio'?count<2:!button||button.disabled;
    }
    const options=bank?bank.map((item,index)=>({
      value:item.id,text:item.name,index,item,selected:station.value===item.id
    })):Array.from(station.options);
    const signature=JSON.stringify([design,savedPads,worldMode,language,station.value,state.radio,state.active_station,state.favorites,options.map(o=>[o.value,o.text])]);
    if(signature===previousStations)return;
    previousStations=signature;
    if(directory.dataset.saved!==String(savedPads))directory.scrollTop=0;
    directory.dataset.saved=String(savedPads);

    directory.replaceChildren(...options.map(option=>{
      const button=document.createElement('button');
      button.ariaLabel=option.text;
      button.textContent=option.text;
      button.dataset.icon=state.radio&&state.active_station===option.value?'stop':'play';
      button.onclick=()=>playback(option.value);
      const row=document.createElement('div'),save=document.createElement('button');
      row.className='stationRow';
      const active=state.radio?state.active_station===option.value:option.selected;
      row.classList.toggle('current',active);
      row.dataset.art=option.index%4;
      button.removeAttribute('data-icon');
      const name=document.createElement('strong'),meta=document.createElement('small');
      name.title=name.textContent=option.text;
      if(active&&state.radio)name.insertAdjacentHTML('afterbegin',glyph('radio'));
      const item=option.item||regional.find(s=>s.id===option.value)||state.stations.find(s=>s.id===option.value);
      const genres={'Radio 357':'Muzyka alternatywna · Publicystyka','Radio Nowy Świat':'Muzyka · Kultura · Społeczeństwo','FIP (FR)':'Jazz · Pop · World','Radio Swiss Jazz (CH)':'Jazz · Soul · Blues','KEXP (US)':'Indie · Rock'};
      meta.textContent=(language==='pl-PL'&&genres[option.text])||item?.tags||item?.country||'';
      button.replaceChildren(name);
      if(meta.textContent)button.append(meta);
      radioLogo(button,item||{id:option.value});
      const saved=state.favorites.includes(option.value);
      save.innerHTML=glyph('heart');
      save.ariaLabel=t(saved?'Usuń z ulubionych':'Dodaj do ulubionych')+' · '+option.text;
      save.setAttribute('aria-pressed',String(saved));
      save.onclick=()=>favorite(option.value);
      row.append(button,save);
      if(active)player.dataset.art=row.dataset.art;
      return row;
    }))
    // Reserve unused preset positions so changing tabs cannot resize the display.
    if(['native','mix','waterfall','phosphor'].includes(design)){
      for(let i=options.length;i<5;i++){
        const spacer=document.createElement('div');
        spacer.className='stationRow';
        spacer.style.visibility='hidden';
        spacer.setAttribute('aria-hidden','true');
        spacer.innerHTML='<button><strong>–</strong></button>';
        spacer.inert=true;
        directory.append(spacer);
      }
    }
;
  }
  const canvas=el('signal'),ctx=canvas.getContext('2d');
  // Pulse: a tapered luminous filament, stamped along the stereo envelope.
  const filament=document.createElement('canvas');
  filament.width=64; filament.height=512;
  const brush=filament.getContext('2d');
  for(const [width,color] of [[32,'#ff200409'],[15,'#ff240513'],[6,'#ff21042e'],[2.4,'#ff270bee'],[1,'#ff8356']]){
    const g=brush.createLinearGradient(0,0,0,512);
    for(const [at,c] of [[0,'#ff240000'],[.46,color],[.54,color],[1,'#ff200000']])g.addColorStop(at,c);
    brush.fillStyle=g;
    brush.beginPath();brush.moveTo(32,0);brush.lineTo(32+width,256);
    brush.lineTo(32,512);brush.lineTo(32-width,256);brush.fill();
  }
  const laneHistory=new Map();
  let last=0,energy=0;
  const spectrum=new Float32Array(24);
  let bassFloor=0,bassEnvelope=0,lastBassHit=-Infinity;
  const ripples=[];
  function drawBassRings(frame,unit,dt){
    const now=performance.now();
    // Logarithmic bins 0–31 cover roughly 32–155 Hz.
    let bass=0;
    for(let i=0;i<32;i++)bass+=(frame.bands[i]||0)/32;
    if(!frame.level||skinPanel.reduced()){
      bassFloor=bassEnvelope=0;
      ripples.length=0;
      lastBassHit=-Infinity;
    }else{
      const rise=bass-bassFloor;
      if(bass>.16&&rise>.072&&now-lastBassHit>205){
        ripples.push({at:now,strength:Math.min(1,rise*5)});
        lastBassHit=now;
      }
      bassFloor+=rise*(1-Math.exp(-dt/145));
      const target=Math.min(1,bass*.4+Math.max(0,rise)*4);
      bassEnvelope+=(target-bassEnvelope)*(1-Math.exp(-dt/(target>bassEnvelope?24:130)));
    }
    for(let i=0;i<11;i++){
      ctx.strokeStyle=i===10?'#519aff99':'#347aff50';
      const radius=.182+i*.024+bassEnvelope*(.008+i*.0022);
      ctx.beginPath();ctx.arc(0,0,unit*radius,0,2*Math.PI);ctx.stroke();
    }
    while(ripples.length&&now-ripples[0].at>=780)ripples.shift();
    ctx.save();
    for(const wave of ripples){
      const progress=(now-wave.at)/780;
      ctx.globalAlpha=wave.strength*(1-progress)**1.5;
      ctx.strokeStyle='#66bbff';
      ctx.lineWidth=1.5+progress;
      ctx.shadowColor='#307aff';ctx.shadowBlur=10;
      ctx.beginPath();ctx.arc(0,0,unit*(.18+.31*progress),0,2*Math.PI);ctx.stroke();
    }
    ctx.restore();
  }
  const pulseMean=new Float32Array(3),pulseDrive=new Float32Array(3);
  function lightShow(frame,w,h,dt){
    const power=Math.min(1,Math.sqrt(frame.level*5));
    energy=power?energy+(power-energy)*(power>energy?.63:.19):0;

    for(let i=0;i<spectrum.length;i++){
      const band=AudioMeter.bandPeak(frame.bands,i,spectrum.length);
      spectrum[i]=!power?0:Math.abs(band-spectrum[i])<.0005?band:spectrum[i]*.65+band*.35;
    }
    const sample=x=>{
      const n=x*23,i=Math.floor(n);
      return spectrum[i]+(spectrum[Math.min(i+1,23)]-spectrum[i])*(n-i);
    };
    ctx.save();
    ctx.globalCompositeOperation='lighter';
    if(design==='pulse'){
      const steps=Math.min(170,Math.ceil(w/6));
      // RMS across three logarithmic ranges, with emphasis on new attacks.
      const bounds=[0,32,89,frame.bands.length];
      const drive=Array.from(pulseMean,(mean,n)=>{
        let sum=0;
        for(let i=bounds[n];i<bounds[n+1];i++)sum+=frame.bands[i]**2;
        const level=Math.sqrt(sum/(bounds[n+1]-bounds[n]));
        pulseMean[n]=power?mean+(level-mean)*(1-Math.exp(-dt/460)):0;
        const target=Math.min(1,.92*level+1.85*Math.max(0,level-mean));
        const prev=pulseDrive[n];
        return pulseDrive[n]=power?prev+(target-prev)*(1-Math.exp(-dt/(target>prev?24:145))):0;
      });
      const envelope=Array.from({length:steps+1},(_,i)=>sample(i/steps));
      const [bass,voice,air]=drive;
      for(let layer=0;layer<3;layer++){
        const color=ctx.createLinearGradient(0,0,w,0);
        color.addColorStop(0,'#ff111d');color.addColorStop(.38,'#ff460e');
        color.addColorStop(.68,'#ed0317');color.addColorStop(1,'#ff4508');
        ctx.strokeStyle=color;ctx.lineWidth=.85;
        const strands=w<650?23:32;
        for(let j=0;j<strands;j++){
          const t=j/(strands-1)-.5;
          ctx.globalAlpha=(.16+.69*drive[layer]+.14*energy)*(1-.9*Math.abs(t));
          ctx.beginPath();
          for(let i=0;i<=steps;i++){
            const x=i/steps,u=x*8+layer*2.7;
            const y=.63-.11*x+(.063+.112*bass)*Math.sin(u+2.35*bass)+
              (.057+.06*x+.21*drive[layer])*Math.sin(u*1.36+t*2.9-2.2*voice)+
              t*(.068+.28*envelope[i])+(.008+.105*air)*Math.sin(x*21+air*3+t*4+layer);
            ctx.lineTo(x*w,h*(.50+.47*Math.tanh((y-.5)*2.25)));
          }
          ctx.stroke();
        }
      }
    }else if(design==='glass'){
      const mid=h*(w<690?.39:.63);
      const g=ctx.createLinearGradient(0,mid-h*.24,0,mid+h*.24);
      ['#b7782300','#faae45','#fff3bd','#faae45','#b7782300'].forEach((c,i)=>g.addColorStop(i/4,c));
      ctx.fillStyle=g;
      for(let x=0;x<w;x+=5){
        const u=x/w,bin=Math.floor(u*frame.bands.length);
        const fine=frame.bands[bin],body=sample(u);
        const attack=Math.max(0,fine-body);
        const y=h*(w<690?.45:1)*(.005+.11*body+.13*fine*fine+.085*attack+.018*energy);
        ctx.fillRect(x,mid-y,1.6,2*y);
      }
    }else{
      const unit=Math.min(w,h),r=unit*.203;
      ctx.translate(w/2,h/2);
      drawBassRings(frame,unit,dt);
      const col=ctx.createRadialGradient(0,0,r,0,0,unit*.41);
      col.addColorStop(0,'#1950c4');col.addColorStop(.6,'#418aff');col.addColorStop(1,'#b3edff');
      ctx.strokeStyle=col;ctx.lineWidth=unit/220;ctx.lineCap='round';
      ctx.beginPath();
      // Emphasize spectral contrast instead of lifting every bar equally.
      let peak=0,floor=1;
      for(const value of spectrum){peak=Math.max(peak,value);floor=Math.min(floor,value)}
      const span=Math.max(.12,peak-floor);
      const strength=Math.min(1,peak*1.6);
      const contrast=x=>Math.max(0,(sample(x)-floor)/span);
      for(let i=0;i<192;i++){
        const turn=i/192,a=turn*2*Math.PI;
        const primary=contrast(Math.abs(2*((turn*3)%1)-1));
        const secondary=contrast(Math.abs(2*((turn*2+.19)%1)-1));
        const local=Math.max(primary*primary,secondary*secondary*.56);
        const end=r+unit*(.009+.009*energy+.012*bassEnvelope+.226*strength*local);
        ctx.moveTo(r*Math.cos(a),r*Math.sin(a));ctx.lineTo(end*Math.cos(a),end*Math.sin(a));
      }
      ctx.stroke();
    }
    ctx.restore();
  }
  function paint(frame){
    if(faceNames[design])renderRig(frame);
    if(canvas.hidden||stage.hidden||document.hidden||!ctx)return;
    const now=performance.now();
    if(frame.level&&skinPanel.reduced()&&now-last<250)return;
    const dt=Math.min(100,now-last);last=now;
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if(!w||!h)return;
    const scale=Math.min(devicePixelRatio||1,2,Math.sqrt(1050000/(w*h)));
    const cw=Math.round(w*scale),ch=Math.round(h*scale);
    if(canvas.width!==cw||canvas.height!==ch){canvas.width=cw;canvas.height=ch}
    ctx.setTransform(cw/w,0,0,ch/h,0,0);
    ctx.clearRect(0,0,w,h);
    ctx.fillStyle=getComputedStyle(root).getPropertyValue('--accent');
    if(['pulse','glass','resonance'].includes(design))return lightShow(frame,w,h,dt);
    if(design==='night'||design==='mix'){
      const stream=frame.source||state?.playing;
      const mix=design==='mix'&&stream!=='chime',laneH=mix?h/4:h;
      const active=mix?['radio','spotify','youtube','podcast'].indexOf(stream):0;
      const mid=laneH*(active+.5);
      if(mix){
        ctx.fillStyle='#ffffff12';
        ctx.fillRect(0,laneH*active,w,laneH);
        for(let l=0;l<4;l++)ctx.fillRect(0,laneH*l,w,1);
        const colors=['#ffd044','#46b5ff','#ba83ff','#42eab5'];
        if(frame.level&&active>=0)laneHistory.set(active,{left:frame.left.slice(),right:frame.right.slice()});
        for(const [index,sample] of laneHistory){
          if(index===active)continue;
          ctx.fillStyle=colors[index];ctx.globalAlpha=.48;
          for(let x=0;x<w;x+=3){
            const i=Math.floor(x*sample.left.length/w);
            const size=Math.sqrt(Math.max(Math.abs(sample.left[i]),Math.abs(sample.right[i])))*laneH*.74;
            ctx.fillRect(x,laneH*(index+.5)-size/2,2,size);
          }
          ctx.globalAlpha=1;
        }
        if(active<0)return;
        ctx.fillStyle=colors[active];
      }else{
        const ramp=ctx.createLinearGradient(0,0,w,0);
        for(let k=0;k<9;k++)ramp.addColorStop(k/8,k%2?'#54efff':'#a044ff');
        ctx.fillStyle=design==='mix'?'#ffbd68':ramp;
      }
      for(let x=0;x<w;x+=2){
        const i=Math.floor(x*frame.left.length/w);
        const size=Math.max(1,Math.sqrt(Math.max(Math.abs(frame.left[i]),Math.abs(frame.right[i])))*laneH*.9);
        ctx.fillRect(x,mid-size/2,1.6,size);
      }
      ctx.fillStyle=mix?'#ffcd42':'#fff';ctx.fillRect(w/2,0,1.5,h);
      return;
    }
    const count=Math.floor(w/4);
    for(let i=0;i<count;i++){
      const lo=Math.floor(i*frame.left.length/count),hi=Math.floor((i+1)*frame.left.length/count);
      let peak=0;
      for(let j=lo;j<hi;j++)peak=Math.max(peak,Math.abs(frame.left[j]),Math.abs(frame.right[j]));
      const amp=design==='mix'?frame.bands[Math.floor(i*frame.bands.length/count)]:Math.sqrt(peak);
      const size=Math.max(1,amp*h*.92);
      ctx.fillRect(i*4,design==='mix'?h-size:(h-size)/2,design==='analog'?1:2,size);
    }
  }
  // Layout can settle after a theme switch, including while playback is idle.
  const surfaceObserver=new ResizeObserver(entries=>{
    if(design==='mix'&&page==='alerts')drawTracks();
    if(entries.some(entry=>entry.target===canvas)&&!canvas.hidden&&!stage.hidden){
      last=0;
      paint(AudioMeter.display);
    }
  });
  surfaceObserver.observe(canvas);
  for(const track of tracks)surfaceObserver.observe(track.lane);
  const style=document.createElement('style');
  style.textContent=consoleStyles;
  document.head.append(style);
  labels();
  switchDesign(design);
  return {sync,paint,showCatalog,refreshDial(){refreshDial();drawStationBank()},regionByIP,translate:labels,visible:()=>!stage.hidden&&(!canvas.hidden||!scope.hidden||!rig.hidden)&&stage.getBoundingClientRect().bottom>0};
}

function buildWorkshop(words){
  const threshold=document.createElement('label');
  threshold.id='bedPlan';
  threshold.innerHTML='<span></span><bdi></bdi><select id="bed_threshold"></select>';
  el('events').after(threshold);
  const degrees=el('bed_threshold');
  for(let n=25;n<=80;n++)degrees.add(new Option(n+' °C',n));
  degrees.onchange=async()=>{
    degrees.disabled=true;
    try{await set('bed_threshold',Number(degrees.value))}
    finally{degrees.disabled=false;sync()}
  };
  const clock=document.createElement('bdi');
  clock.id='pauseClock';
  el('reminder').previousElementSibling.append(clock);
  const fan=document.createElement('details');
  fan.id='fanTest';
  fan.innerHTML='<summary><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="12" cy="12" r="2"/><path d="M10 11C1 7 11 0 16 3C18 5 13 6 13 10M14 11C23 6 24 18 18 20C15 21 18 16 13 14M12 14C12 24 1 19 2 13C3 10 5 15 10 12"/></svg><span></span></summary>'+
    '<div class="fanBody"><div><p></p><div id="fanActions"><button type="button" id="fanMeasure"></button><button type="button" id="fanForget"></button></div>'+
    '<div id="fanStatus" role="status"></div><small></small></div><div id="fanPlot" hidden></div></div>';
  el('routeFields').after(fan);
  const measure=el('fanMeasure'),forget=el('fanForget'),status=el('fanStatus'),plot=el('fanPlot');
  let busy=false,problem='',reading=null,lastPlot='',referenceKey='';
  function translate(){
    const w=words();
    threshold.firstChild.textContent=w[2];
    fan.querySelector('summary span').textContent=w[3];
    fan.querySelector('p').textContent=w[4];
    fan.querySelector('small').textContent=w[19];
    forget.textContent=w[7];
    // applyLanguage updates the event label in place.
    el('reminder').previousElementSibling.append(clock);
    sync();
  }
  function draw(ref){
    const id=JSON.stringify([language,ref,reading]);
    if(id===lastPlot)return;
    lastPlot=id;
    plot.hidden=!ref;
    plot.replaceChildren();
    if(!ref)return;
    const add=(tag,text,parent=plot)=>{
      const node=document.createElement(tag);node.textContent=text;parent.append(node);return node;
    };
    const signed=x=>(x>0?'+':'')+x.toFixed(1)+' dB';
    const w=words();
    const values=add('div','');
    add('bdi',w[9]+'  '+ref.level.toFixed(1)+' dBFS',values);
    if(reading)add('strong',w[10]+'  '+signed(reading.level-ref.level),values);
    const bands=add('div','');
    bands.className='fanBands';
    bands.dir='ltr';
    ref.bands.forEach((value,i)=>{
      const col=add('div','',bands);
      const pair=add('div','',col);
      for(const v of [value,reading?.bands[i]]){
        if(v==null)continue;
        const bar=add('i','',pair);
        bar.style.height=Math.min(100,Math.max(1,100+v))+'%';
        bar.title=v.toFixed(1)+' dBFS';
      }
      const edges=['63 Hz','125 Hz','250 Hz','500 Hz','1 kHz','2 kHz','8 kHz'];
      add('span',edges[i],col).title=edges[i]+' – '+edges[i+1];
      if(reading)add('bdi',signed(reading.bands[i]-value),col);
    });
    const channels=Object.entries(ref.fans).map(([name,[pwm,rpm]])=>
      name.replace(/^\w+ /,'').replaceAll('_',' ')+' · '+Math.round(pwm*100)+'%'+(rpm==null?'':' · '+rpm+' RPM'));
    add('small',channels.join('  /  ')).dir='auto';
  }
  function sync(){
    if(!state)return;
    const w=words();
    const seconds=state.reminder_seconds;
    clock.hidden=seconds==null;
    if(!clock.hidden)clock.textContent=Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
    threshold.hidden=state.cooled==='off'||state.bed_threshold==null;
    if(!degrees.disabled)degrees.value=state.bed_threshold;
    threshold.querySelector('bdi').textContent=state.bed_temperature==null?'':state.bed_temperature.toFixed(1)+' °C'+(state.cooling?' ↘':'');
    fan.hidden=!Object.hasOwn(state,'fan_reference');
    const ref=state.fan_reference;
    const id=JSON.stringify([ref,state.resolved_input?.id]);
    if(referenceKey!==id){referenceKey=id;reading=null;problem=''}
    const mic=state.resolved_input?.id;
    const wrong=!mic||(ref&&mic!==ref.input);
    measure.disabled=busy||!!wrong||!!state.playing||!!state.radio;
    measure.textContent=w[busy?8:ref?6:5];
    forget.hidden=!ref;
    forget.disabled=busy;
    const reason=busy?'':wrong?'input':state.playing||state.radio?'idle':problem;
    status.textContent=reason==='busy'?t('Inna aplikacja używa mikrofonu.'):
      reason?w[({input:11,idle:12,telemetry:13,unstable:14,signal:15})[reason]??16]:'';
    draw(ref);
  }
  async function run(op){
    if(busy)return;
    busy=true;problem='';reading=null;sync();
    try{
      const result=await request('/command',{action:'fan_check',op});
      if(result.problem)problem=result.problem;
      else{
        state.fan_reference=result.reference;
        sync();
        reading=result.current||null;
      }
    }catch{problem='failed'}
    finally{busy=false;sync()}
  }
  measure.onclick=()=>run(state.fan_reference?'compare':'reference');
  forget.onclick=()=>{if(confirm(words()[7]+'?'))run('forget')};
  return {translate,sync};
}

const consoleStyles = `
html[data-design] main #radioTabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0;margin:6px 0 0;border-bottom:1px solid var(--line)}
html[data-design] main #radioTabs button{width:100%;margin:0;padding:8px 2px;min-height:44px;background:transparent;border:0;border-radius:0;color:var(--muted);font-size:clamp(13px,3.7vw,16px);overflow-wrap:anywhere;box-shadow:none}
html[data-design] main #radioTabs button:before{display:none}
html[data-design] main #radioTabs button[aria-pressed=true]{color:var(--accent);box-shadow:inset 0 -2px var(--accent)}
#radioPicker[hidden],#stationDirectory[hidden],#searchBack[hidden],#catalogStatus[hidden],#results[hidden]{display:none!important}
#searchBack{align-self:start;margin:8px 0;background:none;color:var(--ink);border:0}
#radioPicker{display:flex;align-items:center;gap:8px;margin:8px 0;min-width:0}
#radioPicker small{flex:1;min-width:0;color:var(--muted);overflow-wrap:anywhere}
#radioPicker #radioRegion{width:auto;max-width:57%;margin:0;height:44px;background:var(--page);color:var(--ink);border:1px solid var(--line);border-radius:8px}
#radioPicker #rollStations{display:grid;place-items:center;flex:0 0 44px;height:44px;padding:0;color:var(--accent);border:1px solid var(--line);background:transparent;border-radius:8px}
#rollStations svg{width:26px}
#rollStations:disabled svg{opacity:.5}
#rollStations:active svg{transform:rotate(35deg)}
.waveLane{display:none}
html[data-design=mix] #events .eventRow .waveLane{display:block;width:100%;height:44px;grid-column:1/-1;background:repeating-linear-gradient(90deg,transparent 0 calc(25% - 1px),#304363 calc(25% - 1px) 25%)}
html[data-design] #stationDirectory button:enabled{display:block;width:100%;text-align:start;border:0;border-bottom:1px solid var(--line);border-radius:0;background:transparent;padding-inline:0}
html[data-design] #stationDirectory button::before{color:var(--accent);margin-inline-end:1rem}
html[data-design] #stationDirectory button:hover{color:var(--accent)}



html[data-design]{--gap:clamp(16px,3vw,48px);--rail:0px;--foot:88px}
html[data-design=pulse]{--page:#0b0b0d;--surface:#19191b;--ink:#faf9f7;--muted:#bbb9b6;--line:#39393a;--accent:#ff5637}
html[data-design=analog]{--page:#f6f1e7;--surface:#ebe5da;--ink:#161710;--muted:#555748;--line:#bbb7aa;--accent:#12633b}
html[data-design=mix]{--page:#081426;--surface:#132540;--ink:#f4f8ff;--muted:#afc3df;--line:#334b69;--accent:#ffe988}
html[data-design]:is([data-design=tape],[data-design=vector],[data-design=analog]){color-scheme:light;--line:#b6ae9f;--muted:#62594f}
html[data-design][data-skin] body{max-width:none;margin:0;padding:0 var(--gap) calc(var(--foot) + 35px) calc(var(--rail) + var(--gap));background:var(--page);color:var(--ink)}
html[data-design] .sourceLinks,html[data-design] .nativeScope,html[data-design] .nativeMeter,html[data-design] .musicDecks,html[data-design] #radioHeading,html[data-design] .catalogCard h2,html[data-design] .player{display:none!important}
html[data-design] main .eventsCard .cardHeading{flex-wrap:wrap;justify-content:space-between}
html[data-design] main .libraryCard #importSounds{margin-top:0}
html[data-design] main .libraryCard #libraryList{max-height:clamp(9rem,33vh,22rem)}
html[data-design]:not([data-design=mix]) main #events .eventRow label{grid-column:1/-1}
html[data-design] main #events .eventRow label{overflow-wrap:anywhere}
html[data-design][data-skin] header{display:flex;justify-content:space-between;margin:0;padding:12px 0;gap:12px}
#workspaceNav{display:flex;gap:clamp(4px,1vw,20px);margin:0;justify-content:center}
html[data-design] :is(#workspaceNav,#keys,#presets,#transport) button:enabled{background:transparent;border:0;border-radius:0;box-shadow:none;color:var(--ink);font-weight:500;min-height:44px}
html[data-design] #workspaceNav button[aria-pressed=true],html[data-design] #presets button[aria-pressed=true]{color:var(--accent);box-shadow:inset 0 -2px var(--accent)}
#stage,html[data-design] main{max-width:1450px;margin:auto;min-width:0}
#headline>span{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;padding-bottom:.07em}
#headline[data-view=radio]>span{display:block;white-space:nowrap;overflow:hidden;direction:ltr}
.stationTitle{display:block;width:max-content;min-width:100%;padding-inline-end:.08em;box-sizing:border-box}
@media(prefers-reduced-motion:reduce){#headline[data-view=radio]>span{overflow-x:auto;scrollbar-width:thin}}
#headline{font-weight:650;font-size:clamp(2rem,5vw,5rem);letter-spacing:-.055em;line-height:1.08;padding:var(--gap) 0 .4em}
html[data-design=pulse] #stage{position:relative;isolation:isolate;min-height:clamp(195px,36vh,410px);overflow:clip;margin-inline:calc(-1 * var(--gap));max-width:none;padding-inline:var(--gap)}
html[data-design=pulse] #headline{font-weight:450;font-size:clamp(2rem,6vw,5rem);padding-top:clamp(18px,7vh,75px);max-width:79%;overflow-wrap:anywhere;text-shadow:0 2px 12px #08080b}
html[data-design=pulse] #signal{position:absolute;inset:0;height:100%;z-index:-1;pointer-events:none}
@media(max-width:700px){html[data-design=pulse] #stage{min-height:clamp(164px,25svh,260px)}html[data-design=pulse] #headline{font-size:clamp(2rem,10vw,3rem);padding-top:16px}}
#signal{display:block;width:100%;height:clamp(95px,17vh,230px)}
html[data-design=native] #stage .nativeScope{display:block!important;margin-bottom:1.5rem}
html[data-design=native] #stage #nativeSpectrum{height:clamp(110px,20vh,240px)}
#stage #skinHost{margin:0 0 1rem}
#stage iframe.instrument{border-radius:0}
html[data-design] main,html[data-design] main>.radioGroup{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--gap);align-items:start}
html[data-design] main>.radioGroup,html[data-design] main>.deck,html[data-design] main>.output{grid-column:1/-1;grid-row:auto}
html[data-design] main section:is(.radioCard,.catalogCard,.eventsCard,.libraryCard,.deck,.output){grid-area:auto;min-width:0;background:transparent;border:0;box-shadow:none;border-radius:0;padding:1.3rem 0;margin:0;color:var(--ink);border-top:1px solid var(--line);color-scheme:inherit}
html[data-design] main section.radioCard{--page:inherit;--ink:inherit;--accent:inherit;--surface:inherit;--line:inherit;--muted:inherit;display:flex;flex-direction:column;gap:.65rem}
html[data-design] main section:is(.deck,.output){grid-column:1/-1;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1.3rem}
html[data-design] main .deckHeading{grid-column:1/-1}
html[data-design] main .deckBrowse{border:0}
html[data-design] main .deckArt{width:clamp(88px,12vw,180px)}
html[data-design] main .radioGroup{grid-row:auto}
html[data-design] main #search,html[data-design] main .radioCard>label{margin:0}
html[data-design] main .radioCard>#savePreset{margin-top:0}
html[data-design] main .routeActions{flex-wrap:wrap;justify-content:end}
html[data-design] main .eventRow{padding:.75rem 0}
#transport{position:fixed;inset:auto 0 0 var(--rail);height:var(--foot);display:grid;grid-template-columns:minmax(0,1fr) auto minmax(100px,.6fr) minmax(0,.7fr);align-items:center;gap:var(--gap);border-top:1px solid var(--line);padding:0 var(--gap);background:var(--page);z-index:5}
#transport .masterLevel{display:flex;gap:8px;min-width:0;margin:0}
#transport .masterLevel span{display:none}
#transport #volume{min-width:0;width:100%}
#keys{display:flex;align-items:center;gap:5px}
#keys button{width:44px;padding:0}
html[data-design] #transport #toggleSource{border-radius:50%;width:52px;height:52px;background:var(--accent);color:var(--page)}
#toggleSource::before{margin:0}
#toggleSource[data-icon=pause]::before{mask:none;clip-path:polygon(15% 5%,40% 5%,40% 95%,15% 95%,15% 5%,60% 5%,85% 5%,85% 95%,60% 95%,60% 5%)}
#transport :is(#playingTitle,#outputLink){overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding-inline:0;text-align:start}
#outputLink{text-align:end!important}
html[data-design=analog] #headline{font:800 clamp(3rem,8vw,8rem)/1 'Arial Narrow',sans-serif;letter-spacing:-.065em}
#dial{display:grid;gap:12px;padding:1rem 0 2rem;direction:ltr}
html[data-design=analog] .catalogCard[data-mode=random] #tune{display:none}
html[data-design=analog] .catalogCard[data-mode=random] #dial{padding-bottom:0}
#tune{width:100%;accent-color:#ea5920;background:repeating-linear-gradient(90deg,currentColor 0 1px,transparent 1px 12px) 0 0/100% 12px no-repeat}
html[data-design=analog] #stationDirectory,html[data-design=analog] .catalogCard:not([data-mode=country]) #results:not(.countryGrid),#dial[hidden]{display:none!important}
html[data-design=analog] main .catalogCard #radioTabs{order:-3}
html[data-design=analog] main .catalogCard #radioPicker{order:-1}
html[data-design=analog] main .catalogCard #search{order:-2;margin-top:8px}

html[data-design=analog] main .catalogCard #searchBack{order:-1}
html[data-design=analog]{
 & #results.countryGrid{row-gap:10px;padding-bottom:6px}
 & #results.countryGrid button,& .presetKey{
  background:linear-gradient(#fffdf5,#e5dfd1 82%,#d1caba);
  border:1px solid #a69e8c;border-radius:7px;color:#262820;
  box-shadow:inset 0 1px 2px #fff,0 2px #b5ad9b,0 4px #817b6e,0 5px 5px #39311e42;
 }
 & #results.countryGrid button:hover,& [data-number]:hover .presetKey{border-color:var(--accent)}
 & #results.countryGrid button:active,& [data-number]:active .presetKey,& [data-number][aria-pressed=true] .presetKey{
  transform:translateY(3px);box-shadow:inset 0 2px 4px #584f3933,0 1px #817b6e; border-color:var(--accent)
 }
 & .presetKey{display:none}
}
@media(min-width:761px){
 html[data-design=analog] .catalogCard[data-mode=random] #presets{
  & .presetSlot{align-items:start;border:0;container-type:inline-size}
  & .presetHeart{margin-top:5px}
  & button[data-number]:enabled{box-shadow:none;padding-bottom:12px;position:relative;padding-block-end:calc(clamp(72px,11vh,112px) + 24px)}
  & .presetKey{display:grid;place-items:center;position:absolute;bottom:6px;left:50%;translate:-50% 0;width:min(70cqw,150px);box-sizing:border-box;height:clamp(72px,11vh,112px);border-radius:10px}
  & .presetKey:before{content:attr(data-slot);font:600 25px monospace;color:#736c5c}
  & .presetKey:has(.ready):before{display:none}
  & .presetKey .radioLogo.ready{display:block;width:74%;height:64%;position:absolute;object-fit:contain;inset:14% 13% auto;margin:0}
  & .presetKey:after{content:'';position:absolute;bottom:7%;width:24%;height:4px;border-radius:4px;background:#a49e8c;box-shadow:inset 0 1px 2px #463e32}
  & [aria-pressed=true] .presetKey:after{background:#298551;box-shadow:0 0 5px #2c925980}
 }
}
#presets{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px}
.presetSlot{display:grid;grid-template-columns:minmax(0,1fr) 36px;align-items:center;border-bottom:1px solid var(--line);min-width:0}
#presets button[data-number]{min-width:0;padding:6px;display:grid;grid-template-columns:minmax(0,1fr);justify-items:center;gap:4px}
#presets [data-number]:before{content:attr(data-number);font:600 16px/1.1 monospace;letter-spacing:.08em}
#presets button span{width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
html[data-design=analog] #presets button.presetHeart{padding:0;box-shadow:none}
.presetHeart svg{width:18px;vertical-align:middle}
.presetHeart[aria-pressed=true] svg{fill:currentColor}
html[data-design=analog] #presets [data-number][aria-pressed=true]:enabled{color:var(--accent);box-shadow:inset 0 -3px var(--accent)}
@media(max-width:760px){
 #dial{grid-template-columns:minmax(0,1fr);gap:8px;padding:.25rem 0 .75rem}
 #presets{grid-template-columns:minmax(0,1fr);gap:0}
 .presetSlot{grid-template-columns:minmax(0,1fr) 44px}
 html[data-design=analog] #presets button[data-number]{grid-template-columns:32px minmax(0,1fr);align-items:center;justify-items:start;text-align:start;padding:7px 10px;min-height:44px}
 #presets [data-number]:before{font-size:13px;color:var(--accent)}
 #presets button span{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;white-space:normal;overflow-wrap:anywhere;line-height:1.28;font-size:15px}
 html[data-design=analog] #dial #presets [data-number][aria-pressed=true]:enabled{box-shadow:inset 3px 0 var(--accent);background:color-mix(in srgb,var(--accent) 7%,transparent)}
}
html[data-design] main #radioPicker #radioRegion{width:min(57%,280px);flex:0 1 auto}


html[data-design=analog] #signal{height:42px}
html[data-design=mix] #signal{background:repeating-linear-gradient(90deg,#20314a 0 1px,transparent 1px 5%);height:120px}
html[data-design=mix] main:has(.eventsCard:not([hidden])){grid-template-columns:2fr 1fr}
html[data-design=mix] #events .eventRow{grid-template-columns:1fr 2fr auto;align-items:center}
html[data-design=mix] #events .eventRow>*{grid-area:auto}
html[data-design=tape] #stage:not([hidden]){display:grid;grid-template-columns:minmax(0,1fr);margin:12px 0;background:#282b27;container-type:inline-size}
html[data-design=tape] #stage #skinHost{grid-area:1/1;margin:0}
html[data-design=tape] #stage iframe.instrument{display:block;width:100%;height:auto;aspect-ratio:1100/270;min-height:110px}
html[data-design=tape] #stage #headline{grid-area:1/1;z-index:1;align-self:start;margin:0 4% 0 61.5%;padding:0;position:relative;top:12%;color:#ffe7c0;font-size:clamp(14px,2.7cqw,42px)}
html[data-design=tape] #stage #headline:not([data-live=""]):after{font:500 clamp(10px,1.35cqw,18px)/1.2 system-ui;color:#edbb80;letter-spacing:0;margin:0;background:none;padding:0;white-space:nowrap}
html:is([data-design=mix],[data-design=analog]) #stage:not([hidden]){display:grid;grid-template-columns:minmax(0,1fr);margin-block:12px}
html:is([data-design=mix],[data-design=analog]) #stage #signal{grid-area:1/1;height:clamp(106px,13vw,165px)}
html:is([data-design=mix],[data-design=analog]) #stage #headline{grid-area:1/1;z-index:1;padding:12px 22% 0 2%;font-size:clamp(30px,5vw,68px);background:linear-gradient(100deg,var(--page) 4%,color-mix(in srgb,var(--page) 90%,transparent) 39%,transparent 83%)}
html[data-design=analog] #stage #headline{background:linear-gradient(100deg,color-mix(in srgb,var(--page) 65%,transparent) 4%,color-mix(in srgb,var(--page) 45%,transparent) 39%,transparent 83%)}
html:is([data-design=mix],[data-design=analog],[data-design=tape]) #headline:not([data-view=radio]){display:none}
html:is([data-design=mix],[data-design=analog]) #stage #headline:not([data-live=""]):after{font-size:clamp(13px,1.3vw,18px);margin-top:5px;color:var(--ink)}
html[data-design=tape] #headline{font-family:Georgia,serif;font-style:italic}
html[data-design=phosphor] body{font-family:Consolas,monospace}
html[data-design=phosphor] #headline{font:600 clamp(2rem,4vw,4rem)/1 monospace;color:var(--accent);text-transform:uppercase}
html[data-design=phosphor] main .radioGroup{grid-template-columns:minmax(0,2fr) minmax(0,3fr)}
html[data-design=night] #stage{display:flex;flex-direction:column-reverse;padding-top:24px}
html[data-design=night] #headline{padding:0 0 24px;text-align:center}
html[data-design=kiln] #headline{font-family:Georgia,serif;font-weight:400}
html[data-design=kiln] main .radioGroup{grid-template-columns:1fr}
html[data-design=kiln] main .radioCard{flex-flow:row wrap;align-items:center}
html[data-design=kiln] .radioCard label{flex:1 1 270px;min-width:0}
html[data-design=contour] #headline:not([data-view=radio]){display:none}
html[data-design=contour] #stage:not([hidden]):has(#headline[data-view=radio]){
 display:grid;grid-template-columns:minmax(0,1fr);isolation:isolate;margin-bottom:1rem;background:#211a36;
 & #skinHost{grid-area:1/1;align-self:end;margin:0}
 & iframe.instrument{display:block;width:100%;height:auto;aspect-ratio:1100/270}
 & #headline{grid-area:1/1;z-index:1;align-self:stretch;text-align:start;font-weight:350;color:var(--accent);font-size:clamp(28px,4.4vw,64px);padding:clamp(12px,2vw,32px) 5% 55px 3%;text-shadow:0 2px 8px #150f22;background:radial-gradient(ellipse 52% 85% at 0 0,#211a36 48%,transparent 100%),linear-gradient(180deg,#211a36aa,transparent 58%)}
 & #headline:not([data-live=""]):after{width:fit-content;margin:4px 0 0;padding-left:17px;font:400 clamp(14px,1.3vw,19px)/1.4 system-ui;letter-spacing:0;color:#fff4ff;background:radial-gradient(circle at 5px 50%,var(--accent) 4px,transparent 5px)}
}
html:is([data-design=waterfall],[data-design=native],[data-design=night],[data-design=phosphor]){
 & #stage:not([hidden]){display:grid;grid-template-columns:minmax(0,1fr);isolation:isolate;margin-bottom:16px;padding:0}
 & #stage :is(#skinHost,.nativeScope){grid-area:1/1;margin:0;min-width:0}
 & #stage iframe.instrument{display:block;width:100%;height:auto;aspect-ratio:1100/270;min-height:124px}
 & #stage #headline{grid-area:1/1;z-index:1;align-self:start;pointer-events:none;text-align:start;padding:clamp(9px,1.35vw,22px) 25% 35px 3%;font-size:clamp(21px,3vw,48px);text-shadow:0 1px 5px #000;background:radial-gradient(ellipse 96% 95% at top left,var(--shade) 32%,transparent 100%)}
 & #headline:not([data-view=radio]){display:none}
 & #stage #headline:not([data-live=""]):after{font:500 clamp(12px,1.1vw,17px)/1.4 system-ui;letter-spacing:0;text-transform:none;color:#fff;margin-top:3px;padding-left:14px;background:radial-gradient(circle at 5px 50%,var(--accent) 4px,transparent 4px)}
}
html[data-design=waterfall]{--shade:#041726ed}
html[data-design=night]{--shade:#101019ef}
html[data-design=night] #stage #skinHost iframe.instrument,html[data-design=tape] #stage #skinHost iframe.instrument{min-height:0}
html[data-design=night] #stage #headline{font-size:clamp(17px,4vw,48px);padding-top:2%;padding-bottom:0}
html[data-design=night] #stage #headline:not([data-live=""]):after{font-size:clamp(10px,2.4vw,16px);margin-top:0}
@media(max-width:420px){html[data-design=tape] #stage #headline{font-size:13px;top:10%;letter-spacing:0}}
html[data-design=phosphor]{--shade:#0b1814ed}
html[data-design=native]{--shade:#14231eef}
html[data-design=native] #stage #headline{border-radius:.65rem}
@media(prefers-reduced-motion:reduce){#stage #headline .stationTitle{pointer-events:auto}}
@media(min-width:1050px){
 html:is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]){--rail:214px}
 html[data-design]:is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) header{position:fixed;inset:0 auto 0 0;width:var(--rail);padding:32px 18px;flex-direction:column;align-items:stretch;justify-content:start;border-inline-end:1px solid var(--line);background:var(--surface)}
 html[data-design] header:has(#workspaceNav){flex-wrap:wrap}
 html[data-design] header h1{font-size:1.45rem}

 :is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) #workspaceNav{display:grid;grid-template-columns:1fr;margin-top:2rem;gap:.65rem}
 :is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) #workspaceNav button{text-align:start}
}
@media(max-width:1049px){
 html[data-design]{--foot:118px}
 html[data-design] #workspaceNav{position:fixed;bottom:0;left:0;right:0;display:grid;grid-template-columns:repeat(7,minmax(0,1fr));background:var(--surface);height:58px;z-index:6;gap:0;overflow:auto}
 #workspaceNav button{padding:3px;font-size:clamp(.65rem,2.7vw,.95rem);line-height:1.12}
 #transport{bottom:58px;height:60px;grid-template-columns:minmax(0,1fr) auto minmax(75px,.5fr);gap:8px;padding:0 10px}
 #transport #outputLink,#transport output{display:none}
 #keys{gap:0}#keys button{width:36px;font-size:.8rem}
 html[data-design] #transport #toggleSource{width:42px;height:42px;min-height:42px}
 #playingTitle{font-size:.83rem}
}
@media(max-width:760px){
 html[data-design] main,html[data-design] main .radioGroup,html[data-design] main section:is(.deck,.output),html[data-design=mix] main:has(.eventsCard:not([hidden])),html[data-design=tape] #stage{grid-template-columns:minmax(0,1fr);gap:0}
 html[data-design] main .routeActions{justify-content:start;margin-block:1rem}
 html[data-design=mix] #events .eventRow{grid-template-columns:minmax(0,1fr) auto}
 html[data-design=mix] #events .eventRow label{grid-column:1/-1}
 html[data-design] main section.radioCard{flex-flow:column;align-items:stretch}
 html[data-design=kiln] .radioCard label{flex:auto}
 #stage #skinHost{min-width:0}
 #stage iframe.instrument{width:100%;min-height:105px}
 #headline{font-size:clamp(2rem,8vw,3rem)}
}

html[data-design=pulse]{--accent:#ff4422;--surface:#101012}
html[data-design] #headline{overflow-wrap:anywhere;min-width:0}
#search button svg,#transport .masterLevel svg{display:none}
html[data-design] header h1 .brandMark,html[data-design] #transport output{display:none}
html[data-design] #transport .masterLevel svg{display:block;width:24px;flex:none}
html[data-design] #transport .masterLevel{align-items:center}
html[data-design] #transport #volume{appearance:none;height:34px;background:linear-gradient(to right,var(--accent) var(--level),#49494b var(--level)) center/100% 4px no-repeat;flex:1}
html[data-design] #volume::-webkit-slider-thumb{appearance:none;background:#fff;border-radius:50%;width:15px;height:15px}
html[data-design] #keys #prevSource:before,html[data-design] #keys #nextSource:after{content:'';display:inline-block;width:3px;height:18px;background:currentColor;vertical-align:-2px}
html[data-design] #workspaceNav button:enabled{font-weight:400}
html[data-design] header{border-bottom:none}
html[data-design] .stationRow small{font-weight:400}
html[data-design] #stationDirectory .stationRow strong:only-child{align-self:center;grid-row:1/3}
@media(min-width:1050px){
 html:is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) header #workspaceNav button[aria-pressed=true]:enabled{box-shadow:inset 4px 0 var(--accent)}
 html:is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) header h1{padding-left:12px}
}
@media(max-width:1049px){
 html[data-design] #transport #playingTitle{overflow:hidden;text-overflow:ellipsis}
 html[data-design] #transport #playingTitle:not([data-live=""]):after{font-size:13px}
}

html[data-design]{
 --foot:112px;
 & header h1{font-size:30px;letter-spacing:-.04em}
 & #workspaceNav button{display:flex;align-items:center;gap:18px;font-size:17px}
 & #workspaceNav svg{width:26px;flex:none}
 & #workspaceNav button[aria-pressed=true]{box-shadow:none;color:var(--accent)}
 & main>.radioGroup{display:flex;flex-direction:column;gap:1rem}
 & main section.catalogCard{display:flex;flex-direction:column;width:100%;padding:0;border:0}
 & main section.radioCard{display:none}
 & main #search{display:flex;flex-direction:row-reverse;align-items:center;border-bottom:1px solid #777;padding:6px 0;gap:8px}
 & main #search:focus-within{border-color:var(--accent)}
 & main #search button,& main #query{background:none;border:none;box-shadow:none;color:var(--ink);margin:0}
 & main #query{font-size:19px;flex:1;min-width:0}
 & main #search button{font-size:0;width:44px;padding:8px}
 & main #search svg{display:block;width:25px}

 & #catalogStatus:empty,& #results:empty,& .catalogCard>nav:not(:has(button:not([hidden]))){display:none}
 & #stationDirectory{margin-top:14px}
 & .stationRow{position:relative;display:grid;grid-template-columns:minmax(0,1fr) 44px;align-items:center;border-bottom:1px solid var(--line);--artSize:clamp(68px,8vw,95px)}
 & .stationRow:last-child{border-bottom:0}
 & .current:before{content:'';position:absolute;inset:10% auto 10% 0;width:4px;border-radius:4px;background:var(--accent)}
 & #stationDirectory .stationRow button:enabled{border:0;background:none;color:var(--ink);padding:10px;min-width:0}
 & #stationDirectory .stationRow button:first-child{display:grid;grid-template-columns:var(--artSize) 1fr;column-gap:28px;padding-left:26px}
 & .stationRow strong{font-size:21px;font-weight:600;align-self:end;overflow-wrap:anywhere}
 & .stationRow small{font-size:16px;color:var(--muted);align-self:start;margin-top:6px}
 & .stationRow svg{width:23px;vertical-align:middle}
 & .stationRow strong svg{color:var(--accent);margin-right:16px}
 & .stationRow [aria-pressed=true] svg{fill:var(--accent);color:var(--accent)}
 & #stationDirectory .stationRow button:hover{color:var(--accent)}
 & [data-art]{--art:repeating-radial-gradient(circle at 50% 117%,#111113 0 6px,#eee 7px,#111113 8px)}
 & [data-art="1"]{--art:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%20100%2085%22%3E%3Crect%20width%3D%22100%22%20height%3D%2285%22%20fill%3D%22%23fd793a%22/%3E%3Cpath%20fill%3D%22%23d94a22%22%20d%3D%22M0%2049L36%2033L52%2039L78%2025L100%2036V85H0Z%22/%3E%3Cpath%20fill%3D%22%23932820%22%20d%3D%22M0%2042L18%2040L42%2028L64%2049L100%2056V85H0Z%22/%3E%3Cpath%20fill%3D%22%23611f20%22%20d%3D%22M0%2054L18%2049L59%2063L100%2046V85H0Z%22/%3E%3Cpath%20fill%3D%22%23351617%22%20d%3D%22M0%2080L55%2060L100%2069V85H0Z%22/%3E%3C/svg%3E") center/cover}
 & [data-art="2"]{--art:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%20100%2085%22%3E%3Crect%20width%3D%22100%22%20height%3D%2285%22%20fill%3D%22%23121213%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%221%22%20d%3D%22M-5%20-10%20C42%2020%2056%20-44%20105%20-18%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%221.7999999999999998%22%20d%3D%22M-5%200%20C42%2030%2056%20-34%20105%20-8%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%222.8%22%20d%3D%22M-5%2010%20C42%2040%2056%20-24%20105%202%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%223.8%22%20d%3D%22M-5%2020%20C42%2050%2056%20-14%20105%2012%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%224.8%22%20d%3D%22M-5%2030%20C42%2060%2056%20-4%20105%2022%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%225.8%22%20d%3D%22M-5%2040%20C42%2070%2056%206%20105%2032%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%225.2%22%20d%3D%22M-5%2050%20C42%2080%2056%2016%20105%2042%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%224.2%22%20d%3D%22M-5%2060%20C42%2090%2056%2026%20105%2052%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%223.2%22%20d%3D%22M-5%2070%20C42%20100%2056%2036%20105%2062%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%222.2%22%20d%3D%22M-5%2080%20C42%20110%2056%2046%20105%2072%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%221.2000000000000002%22%20d%3D%22M-5%2090%20C42%20120%2056%2056%20105%2082%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%221%22%20d%3D%22M-5%20100%20C42%20130%2056%2066%20105%2092%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22%23f8eee2%22%20stroke-width%3D%221%22%20d%3D%22M-5%20110%20C42%20140%2056%2076%20105%20102%22/%3E%3C/svg%3E") center/cover}
 & [data-art="3"]{--art:linear-gradient(163deg,transparent 74%,#111 75%),linear-gradient(14deg,#f5eadd 38%,transparent 39%),radial-gradient(circle at 65% 45%,#ee391b 37%,#161515 38%)}
 & #stationDirectory .stationRow button:first-child:before,& #playingTitle:before{content:'';display:block;width:var(--artSize);aspect-ratio:1.16;background:var(--art);border-radius:7px;grid-row:1/3;align-self:center;mask:none}
 & #stationDirectory .stationRow button:first-child:has(.radioLogo.ready):before,& #playingTitle:has(.radioLogo.ready):before{display:none}
 & #stationDirectory .stationRow .radioLogo.ready,& #playingTitle .radioLogo.ready{display:block;width:var(--artSize);height:var(--artSize);background:white;object-fit:contain;grid-column:1;grid-row:1/3;align-self:center;border-radius:8px}
 & #headline:not([data-live=""]):after,& #playingTitle:not([data-live=""]):after{content:attr(data-live);display:block;font:400 15px/1.5 system-ui;letter-spacing:0;padding-left:18px;background:radial-gradient(circle at 6px 50%,var(--accent) 5px,transparent 6px)}
 & #headline:not([data-live=""]):after{font-size:20px;margin-top:10px}
 & #playingTitle{--artSize:68px;display:grid;grid-template-columns:68px minmax(0,1fr);column-gap:18px;align-content:center;font-size:20px;font-weight:600}
 & #transport{grid-template-columns:minmax(0,1fr) auto minmax(110px,.65fr) minmax(0,.52fr);gap:20px}
 & #keys{gap:16px}
 & #keys button{font-size:21px}
 & #keys #toggleSource{width:68px;height:68px;background:var(--accent);color:var(--page);border-radius:50%}
 & #keys #toggleSource:before{width:24px;height:24px}
 & #keys #toggleSource[data-icon=stop]:before{mask:none;background:linear-gradient(90deg,currentColor 30%,transparent 30% 70%,currentColor 70%)}
 & #transport #outputLink{display:block;border-left:1px solid var(--line);padding-left:12px}
 & #volume{accent-color:var(--accent)}
}
@media(min-width:1050px){
 html:is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) header #workspaceNav{margin-inline:-24px}
 html:is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) #workspaceNav button{padding:16px 10px 16px 24px}
 html:is([data-design=pulse],[data-design=phosphor],[data-design=contour],[data-design=waterfall]) #workspaceNav button[aria-pressed=true]{box-shadow:inset 4px 0 var(--accent)}
}
@media(max-width:1049px){
 html[data-design]{
 --safe-bottom:env(safe-area-inset-bottom,0px);
 --nav-height:calc(68px + var(--safe-bottom));
 --play-size:clamp(48px,7svh,72px);
 --foot:calc(var(--nav-height) + var(--play-size) + 130px);
 & header h1{font-size:24px}
 & #workspaceNav{box-sizing:border-box;height:var(--nav-height);padding-bottom:var(--safe-bottom);border-top:1px solid var(--line)}
 & #workspaceNav button{flex-direction:column;justify-content:center;gap:5px;font-size:clamp(9px,2.7vw,13px);padding:2px}
 & #workspaceNav svg{width:23px}
 & #transport{height:auto;bottom:var(--nav-height);grid-template-columns:minmax(0,1fr) minmax(90px,34%);grid-template-rows:auto auto minmax(44px,auto);gap:10px 12px;padding:12px 18px 10px}
 & #transport #playingTitle,& #keys{display:block;grid-column:1/-1;text-align:center;padding:0}
 & #transport #playingTitle:before{display:none}
 & #transport #playingTitle:has(.radioLogo.ready){display:grid;grid-template-columns:38px minmax(0,auto);justify-content:center;column-gap:10px;text-align:left;--artSize:38px}
 & #transport #playingTitle:has(.radioLogo.ready):after{margin:0}
 @media(max-height:680px){& #transport #playingTitle:has(.radioLogo.ready){display:block}& #transport #playingTitle .radioLogo.ready{display:none}}
 & #transport #playingTitle:after{width:fit-content;margin:auto;font-size:12px}
 & #keys{display:flex;justify-content:center;gap:22px}
 & #keys #toggleSource{width:var(--play-size);height:var(--play-size)}
 & #transport #outputLink{font-size:13px;position:relative;border-left:0}
 & #transport #outputLink:after{content:'';position:absolute;inset:10px auto 10px 0;width:1px;background:var(--line)}
 & #transport .masterLevel{margin:0;padding:0}
 & #transport #volume{margin:0}
 & #transport #playingTitle{line-height:1.2}
 @media(max-height:680px){
   --foot:calc(var(--nav-height) + 130px);
   & #transport{grid-template-rows:auto auto;padding:10px 14px;gap:8px}
   & #transport #playingTitle{grid-column:1;grid-row:1;text-align:left;font-size:16px}
   & #transport #playingTitle:after{margin:0}
   & #transport #keys{grid-column:2;grid-row:1;justify-self:end;gap:4px}
   & #transport{grid-template-columns:minmax(0,1fr) 132px}
 }
 & .stationRow{--artSize:58px}
 & #stationDirectory .stationRow button:first-child{column-gap:14px;padding:7px 0 7px 12px}
 & .stationRow strong{font-size:17px}
 & .stationRow small{font-size:13px;margin-top:3px}
 & .stationRow strong svg{width:18px;margin-right:8px}
 & #headline:not([data-live=""]):after{font-size:15px}
 & main #query{font-size:16px}
 & main #search{padding:0}
 & #stationDirectory{margin-top:6px}
 }
}

html[data-design=pulse] #keys #toggleSource{color:white}
html[data-design] #stationDirectory .stationRow button:first-child{grid-template-columns:var(--artSize) minmax(0,1fr)}
html[data-design] #playingTitle{min-width:0}

html[data-design] #transport #playingTitle.musicTitle:before{display:none}
html[data-design] #transport #playingTitle.musicTitle{grid-template-columns:minmax(0,1fr)}
@media(max-width:480px){html[data-design] main .deckMedia .deckArt{width:clamp(60px,19vw,84px)}}
html[data-design] #stationDirectory .stationRow strong{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;line-height:1.28;min-width:0}
@media(max-width:360px){html[data-design] #stationDirectory .stationRow{--artSize:44px}html[data-design] #stationDirectory .stationRow button:first-child{column-gap:8px}}
html[data-design] #playingTitle .trackName{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:block}
html[data-design] #transport #volume::-webkit-slider-thumb{box-shadow:0 0 0 1px var(--line)}
html[data-design=phosphor] .stationRow,html[data-design=mix] .stationRow{--artSize:52px}
html:is([data-design=phosphor],[data-design=mix]) #stationDirectory .stationRow strong{font:600 16px/1.3 monospace}
html[data-design=phosphor] #stationDirectory .stationRow button:first-child:before,html[data-design=phosphor] #stationDirectory .radioLogo{border-radius:0}
html:is([data-design=tape],[data-design=kiln]) .stationRow strong{font-family:Georgia,serif}
html[data-design=tape] #stationDirectory .stationRow button:first-child:before,html[data-design=tape] #stationDirectory .stationRow .radioLogo.ready{border-radius:50%;aspect-ratio:1}
html[data-design=analog] #stationDirectory .stationRow strong{font-weight:750;letter-spacing:-.02em}
html[data-design=analog]:not([data-view=radio]) #dial{display:none}
html:is([data-design=night],[data-design=waterfall],[data-design=contour]) .stationRow.current{background:linear-gradient(90deg,color-mix(in srgb,var(--accent) 9%,transparent),transparent)}
@media(min-width:1050px){
 html:is([data-design=native],[data-design=analog],[data-design=mix],[data-design=tape],[data-design=night],[data-design=kiln]) #workspaceNav button{gap:8px;padding-inline:9px;font-size:15px}
 html[data-design] #workspaceNav button svg{width:23px}
 html[data-design] #stationDirectory .stationRow{--artSize:64px}
 html[data-design=pulse] #stationDirectory .stationRow{--artSize:clamp(68px,8vw,95px)}
 html[data-design] #stationDirectory .stationRow:last-child{border-bottom:0}
}

html[data-design=analog] #transport{
 --metal:linear-gradient(#fffdf6,#d4cfc3 55%,#bbb5a9 96%,#e0dbd0);
 --diameter:62px;
 background:repeating-linear-gradient(0deg,#fff1 0 1px,transparent 1px 3px),linear-gradient(#e9e5da,#d8d3c7 85%,#c4bfb3);
 border-top:1px solid #aba699;box-shadow:inset 0 2px #fff9,inset 0 -3px #847f7366,0 -3px 12px #352e2012;
 grid-template-columns:minmax(0,1fr) auto 165px minmax(100px,16%);
 & #playingTitle:enabled{
  display:flex;flex-direction:column;justify-content:center;align-items:stretch;
  height:68px;padding:8px 16px;gap:3px;text-align:left;
  color:#e7f6bf;background:linear-gradient(165deg,#ffffff14 0 30%,transparent 31%),linear-gradient(#17271f,#284337);
  border:3px solid #797569;border-radius:6px;box-shadow:inset 0 3px 8px #000b,0 1px 1px #fff;
  text-shadow:0 0 8px #caff8044;font:600 19px/1.2 Consolas,monospace;
 }
 & #playingTitle:before,& #playingTitle .radioLogo.ready,& .masterLevel svg,& #outputLink:after{display:none}
 & #playingTitle:enabled:not([data-live=""]):after{margin:0;color:#aed89b;font:12px/1.1 Consolas,monospace;letter-spacing:.08em;text-transform:uppercase;background:radial-gradient(circle at 5px 50%,#baff83 3px,transparent 4px);padding-left:15px}
 & #keys{gap:4px;padding:4px 4px 7px;background:#423e36;border-radius:6px;box-shadow:inset 0 2px 3px #111,0 1px 1px #fff}
 & #keys button,& #outputLink:enabled{
  display:flex;align-items:center;justify-content:center;border-radius:3px;border:1px solid #aba699;background:var(--metal);color:#33362f;
  height:48px;min-height:44px;width:62px;box-shadow:inset 0 1px white,0 3px #888477,0 4px 3px #0006;font-size:16px;
 }
 & #keys #toggleSource{width:78px;background:linear-gradient(#35785c,#12533b);color:#fffce8;border-color:#164c34;box-shadow:inset 0 1px #ffffff57,0 3px #123b2d}
 & #keys #toggleSource:before{width:17px;height:17px}
 & #keys button:active:enabled,& #outputLink:active:enabled{transform:translateY(3px);box-shadow:inset 0 2px 5px #0004}
 & #outputLink:enabled{display:block;width:100%;text-align:center!important;padding:0 8px;font:600 14px Consolas,monospace;letter-spacing:.02em;border-radius:5px}
 & .masterLevel{position:relative;justify-content:center;gap:16px}
 & .masterLevel:before{content:'';position:absolute;left:calc(50% - 31px);top:50%;transform:translate(-50%,-50%);width:calc(var(--diameter) + 18px);aspect-ratio:1;border-radius:50%;background:repeating-conic-gradient(from -135deg,#58564b 0deg 2deg,transparent 2deg 13.5deg);clip-path:polygon(0 0,100% 0,100% 100%,50% 50%,0 100%);pointer-events:none}
 & .masterLevel output{display:block;width:46px;color:#30352b;font:600 15px Consolas,monospace;text-align:center}
 & .masterLevel #volume{

  position:relative;flex:none;width:var(--diameter);height:var(--diameter);margin:0;padding:0;border-radius:50%;border:1px solid #8a8477;
  box-shadow:0 3px 0 #847f72,0 5px 8px #453d3066,inset 0 1px #fff;
  background:radial-gradient(circle at calc(50% + 37% * sin(var(--dial-angle))) calc(50% - 37% * cos(var(--dial-angle))),#123e30 0 5%,transparent 6%),repeating-radial-gradient(circle,#fff3 0 1px,transparent 1px 3px),conic-gradient(#999589,#fffdf4,#afa99c,#fffdf4,#999589);
  cursor:grab;touch-action:none
 }
 & #volume:active{cursor:grabbing}
 & .masterLevel #volume::-webkit-slider-thumb{opacity:0}
 & .masterLevel #volume::-moz-range-thumb{opacity:0}
 & .masterLevel #volume::-moz-range-track{background:transparent}
 & .masterLevel #volume::-moz-range-progress{background:transparent}
 & .masterLevel #volume::-webkit-slider-runnable-track{background:transparent}
 & .masterLevel #volume:focus:not(:focus-visible){outline:none}
 & .masterLevel #volume:focus-visible{outline-offset:9px}
 & #keys button:disabled{opacity:.55}
}
@media(max-width:1049px){
 html[data-design=analog]{--foot:calc(var(--nav-height) + 158px)}
 html[data-design=analog] #transport{
  --diameter:48px;grid-template-columns:minmax(0,1fr) 108px;grid-template-rows:52px 68px;gap:8px 10px;padding:10px 14px;
  & #playingTitle:enabled{grid-area:1/1;height:52px;padding:4px 9px;font-size:15px}
  & #keys{grid-area:2/1;justify-self:start;gap:3px}
  & #keys button{width:clamp(42px,12vw,60px);height:44px}
  & #keys #toggleSource{width:clamp(53px,16vw,76px);height:44px}
  & #outputLink:enabled{grid-area:1/2;font-size:13px}
  & .masterLevel{grid-area:2/2}
 }
}
@media(max-width:350px){
 html[data-design=analog] #transport{padding-inline:8px;gap:6px}
}

.kilnMark{display:none}
html[data-design=kiln][data-skin]{
 color-scheme:dark;--page:var(--anvil);--surface:#302f2c;--ink:#fff7e7;--muted:#c7c0b5;--line:#57544e;--accent:var(--hot);
 --anvil:#242322;--hot:#ff9145;--steel:#494844;
 & body{background-color:var(--page);background-image:radial-gradient(#ffe4bd0e .8px,transparent 1px);background-size:16px 16px}
 & header{background:#242322;color:#fff9ed;margin-inline:calc(-1 * var(--gap));padding:10px var(--gap);border-bottom:1px solid #494640}
 & .kilnMark{display:inline-flex;margin-inline-end:10px;vertical-align:middle}
 & header h1{font-size:23px;font-weight:650;letter-spacing:-.04em}
 & header .brandAudio{color:#fff9ed}
 & #workspaceNav button:enabled{color:#e0dbd1}
 & #workspaceNav button[aria-pressed=true]:enabled{color:var(--hot);box-shadow:inset 0 -3px var(--hot)}
 & #workspaceNav button:hover{background:#373632}
 & #stage{max-width:none;background:var(--anvil);padding:0 0 12px;margin:0 calc(-1 * var(--gap)) 22px;position:relative}
 & #stage:after{content:'';position:absolute;inset:auto 0 0;height:10px;border-top:2px solid #fc8338;background:repeating-linear-gradient(90deg,#9c9585 0 1px,transparent 1px 12px) 0 0/100% 4px no-repeat,repeating-linear-gradient(90deg,#c5beaf 0 1px,transparent 1px 60px)}
 & #stage:not([hidden]){display:grid;grid-template-columns:minmax(0,1fr)}
 & #headline{grid-area:1/1;align-self:start;z-index:1;margin-inline:var(--gap);width:40%;color:#fff7e7;font:550 clamp(18px,3.3vw,48px)/1.13 system-ui;letter-spacing:-.04em;padding:clamp(8px,1.5vw,24px) 0 0;text-shadow:0 1px 5px #171613}
 & #headline:not([data-view=radio]){display:none}
 & #headline:not([data-live=""]):after{font:clamp(10px,1.1vw,14px)/1.3 Consolas,monospace;text-transform:uppercase;letter-spacing:.04em;color:var(--hot);margin-top:3px;padding-left:13px;background:radial-gradient(circle at 4px 50%,var(--hot) 3px,transparent 4px)}
 & #stage #skinHost{grid-area:1/1;width:100%;max-width:none;margin:0 auto;background:var(--anvil);border:0}
 & #stage iframe.instrument{display:block;width:100%;height:auto;max-height:none;aspect-ratio:1100/322}
 & main :is(button,input:not([type=range]),select){border-radius:4px}
 & main #search{background:var(--surface);border:1px solid var(--line);border-left:4px solid var(--accent);padding-block:1px}
 & main #radioTabs{gap:2px;background:var(--line);margin-top:12px;border:1px solid var(--line)}
 & main #radioTabs button{background:var(--surface);color:var(--ink);font-weight:600}
 & main #radioTabs button[aria-pressed=true]{background:var(--anvil);color:var(--hot);box-shadow:inset 0 -3px #f57a28}
 & #radioPicker #rollStations{background:var(--anvil);color:#ff994e;border-radius:4px}
 & #stationDirectory{counter-reset:slot}
 & .stationRow{counter-increment:slot;padding-inline-start:42px}
 & .stationRow:after{content:counter(slot,decimal-leading-zero);position:absolute;left:8px;font:14px Consolas,monospace;color:var(--muted)}
 & .stationRow.current{background:#413329}
 & #stationDirectory .stationRow strong{font:600 17px/1.25 system-ui}
 & #stationDirectory .stationRow .radioLogo.ready,& #stationDirectory .stationRow button:first-child:before{border-radius:3px}
 & main .eventRow,& main .deckRow{border-bottom:1px solid var(--line);border-radius:0}
 & main .eventRow{border-inline-start:3px solid #cd6225;padding-inline:12px}
 & main .deckArt{border-radius:5px;border:3px solid #494844}
 & main :is(.deckTools,.routeActions) button{border-radius:4px}
 & main .deckTools button:enabled{background:#34322e;color:#fff7e7}
 & main .deckTools button[data-op=play]:enabled{background:#fa8737;color:#251f19}
 & #transport{background:linear-gradient(#413e38,#282724 6px,#232220);border-top:3px solid #121210;color:#fff6e8;--ink:#fff6e8;--line:#686258;--accent:var(--hot);--page:#242322}
 & #transport #playingTitle{color:var(--ink);font:600 17px/1.3 system-ui}
 & #transport #playingTitle:not([data-live=""]):after{color:var(--hot);font:12px/1.4 Consolas,monospace;letter-spacing:.07em;text-transform:uppercase}
 & #transport #playingTitle .radioLogo.ready,& #transport #playingTitle:before{border-radius:3px}
 & #transport #keys{gap:6px}
 & #transport #keys button{width:48px;height:44px;background:linear-gradient(#514e48,#383630);border:1px solid #69665d;border-radius:4px;color:#fff6e8;box-shadow:0 3px #111;font-size:16px}
 & #transport #keys #toggleSource{background:linear-gradient(#ffa55b,#f77620);color:#241b15;border-color:#ffb071;width:64px;height:48px}
 & #transport #keys #toggleSource:before{width:18px;height:18px}
 & #transport #keys button:active{box-shadow:inset 0 2px 6px #0007;transform:translateY(2px)}
 & #transport .masterLevel{gap:12px}
 & #transport .masterLevel svg{color:#ff9b54}
 & #transport #volume{background:repeating-linear-gradient(to right,#a49d90 0 1px,transparent 1px 10%) center top 4px/100% 5px no-repeat,linear-gradient(to right,var(--hot) var(--level),#777166 var(--level)) center/100% 4px no-repeat}
 & #transport #volume::-webkit-slider-thumb{width:14px;height:21px;border-radius:2px;background:#ff9549;border:2px solid #ffc08c;box-shadow:0 1px 4px #0008;margin-top:-8px}
 & #transport #outputLink{font-family:Consolas,monospace;color:#fff7e7}
}
@media(max-width:1049px){
 html[data-design=kiln] #workspaceNav{background:#242322;border-top:1px solid #514e46}
 html[data-design=kiln][data-skin] #transport #keys button{width:42px}
 html[data-design=kiln][data-skin] #transport #keys #toggleSource{width:54px}
 html[data-design=kiln][data-skin] #transport #keys{gap:3px}
 html[data-design=kiln][data-skin] .stationRow{padding-inline-start:24px}
 html[data-design=kiln][data-skin] .stationRow:after{font-size:12px}
 html[data-design=kiln][data-skin] #stationDirectory .stationRow strong{font-size:15px}
 html[data-design=kiln][data-skin] #stage{margin-bottom:14px}
}
#faceName,#mechanism,#gainControl{display:none}
html[data-face][data-design][data-skin]{
 --rail:0px;--gap:clamp(12px,2.4vw,36px);--foot:92px;--panel:var(--surface);--edge:1px solid var(--line);color-scheme:dark;
 & body{background:var(--page);color:var(--ink)}
 & header{position:relative;inset:auto;width:auto;height:auto;flex-direction:row;align-items:center;margin:0 calc(-1 * var(--gap)) 16px;padding:10px var(--gap);background:var(--panel);color:var(--ink);border:0;border-bottom:var(--edge);gap:14px}
 & header h1{font-size:clamp(21px,2vw,32px);white-space:nowrap;padding:0}
 & header h1 .brandAudio{color:inherit}
 & #faceName{display:block;color:var(--accent);border-left:var(--edge);padding-left:14px;font-size:clamp(16px,1.55vw,24px);white-space:nowrap;margin-right:auto}
 & header #workspaceNav{margin:0;gap:4px;background:var(--panel)}
 & header #workspaceNav button[aria-pressed=true]:enabled{color:var(--accent);box-shadow:inset 0 -2px var(--accent);background:color-mix(in srgb,var(--accent) 10%,transparent)}
 & #stage:not([hidden]){display:grid;position:relative;isolation:isolate;grid-template-columns:minmax(0,1fr);align-items:stretch;gap:0;max-width:1540px;margin:0 auto 12px;padding:0;min-width:0;background:var(--panel);border:var(--edge);border-radius:12px}
 & #stage #headline{grid-area:1/1;align-self:start;position:relative;z-index:1;margin:0;width:auto;padding:16px 12px;min-width:0;line-height:1.13;font-size:clamp(24px,3vw,46px);pointer-events:none}
 & #stage #headline:not([data-view=radio]){display:none}
 & #stage #headline:not([data-live=""]):after{font:500 14px/1.4 system-ui;letter-spacing:0;padding-left:16px;color:inherit;margin-top:3px;background:radial-gradient(circle at 5px 50%,var(--accent) 4px,transparent 4px)}
 & #stage #skinHost{grid-area:1/1;min-width:0;align-self:stretch;margin:0;border-radius:inherit;overflow:hidden}
 & #stage #skinHost iframe.instrument{display:block;aspect-ratio:auto;height:100%;width:100%;min-height:0}
 & #stage #mechanism:not([hidden]){display:grid;min-width:0}
 & #stage #gainControl:not([hidden]){display:flex;position:relative;flex-direction:column;align-items:center;justify-content:center;gap:8px;margin:0;min-width:0;color:var(--accent);font:600 16px monospace}
 & #gainControl input{appearance:none;writing-mode:vertical-lr;direction:rtl;width:24px;min-height:110px;height:68%;padding:0;margin:0;border:1px solid var(--line);background:linear-gradient(to top,var(--accent) var(--amount),#ffffff14 var(--amount));border-radius:20px;cursor:pointer}
 & #gainControl input::-webkit-slider-thumb{appearance:none;background:white;width:16px;height:16px;border-radius:50%;box-shadow:0 0 10px var(--accent)}
 & #stage #stationDirectory:not([hidden]){display:grid;grid-template-columns:repeat(5,minmax(0,1fr));min-width:0;gap:10px;padding:14px;counter-reset:memory;z-index:2}
 & #stage #stationDirectory .stationRow{counter-increment:memory;display:grid;position:relative;grid-template-columns:minmax(0,1fr) 34px;border:var(--edge);border-radius:6px;min-width:0;background:var(--surface);align-items:center}
 & #stage #stationDirectory .stationRow.current{border-color:var(--accent);box-shadow:0 0 12px color-mix(in srgb,var(--accent) 35%,transparent)}
 & #stage #stationDirectory button:enabled{display:block;min-width:0;width:100%;color:inherit;background:transparent;padding:6px;border:0;box-shadow:none;min-height:44px;text-align:center;margin:0}
 & #stage #stationDirectory button:first-child:before,& #stage .stationRow :is(small,.radioLogo,strong svg){display:none}
 & #stage #stationDirectory strong{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font:600 15px/1.35 system-ui}
 & #stage #stationDirectory button:hover{color:var(--accent)}
 & #stage .stationRow:active{transform:translateY(2px)}
 & #stage #stationDirectory svg{width:17px}
 & main{max-width:1540px}
 & main section.catalogCard{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr) minmax(0,.8fr);gap:10px;align-items:start;align-content:start;padding:8px 0}
 & main #search{grid-area:1/1;min-width:0;padding:0}
 & main #radioTabs{grid-area:1/2;margin:0}
 & main #radioPicker{grid-area:1/3;min-width:0;margin:0}
 & main #radioPicker #radioRegion{min-width:0;max-width:100%;flex:1}
 & main .catalogCard>:not(#search,#radioTabs,#radioPicker){grid-column:1/-1}
 & #transport{background:var(--panel);border-top:var(--edge);color:var(--ink);height:var(--foot);gap:14px;grid-template-columns:minmax(0,1fr) auto minmax(120px,.6fr) minmax(90px,.45fr)}
 & #transport #keys{gap:8px}
 & #transport #keys button:enabled{border:var(--edge);box-shadow:inset 0 1px #fff3,0 3px 4px #0006;border-radius:6px;background:linear-gradient(#fff1,#0002);color:var(--ink);width:62px;height:46px}
 & #transport #keys #toggleSource:enabled{color:var(--accent);box-shadow:inset 0 1px #fff4,0 0 10px color-mix(in srgb,var(--accent) 26%,transparent);border-color:var(--accent)}
 & #transport #keys button:active{transform:translateY(2px)}
 & #transport #playingTitle{min-width:0}
 & #transport #playingTitle:not([data-live=""]):after{color:var(--accent)}
 @media(min-width:1050px){
  & header #workspaceNav{display:flex;position:static;width:auto;flex-direction:row}
  & header #workspaceNav button:enabled{font-size:clamp(14px,1.2vw,18px);padding:10px;gap:8px;white-space:nowrap}
 }
 @media(max-width:1049px){
  --foot:calc(118px + var(--nav-height));
  & header{gap:9px;padding-block:6px;margin-bottom:10px}
  & header #workspaceNav{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));position:fixed;inset:auto 0 0;width:100%;gap:0;z-index:12}
  & header #workspaceNav button:enabled{font-size:clamp(9px,2.6vw,13px);padding:2px;gap:4px;line-height:1.1}
  & #transport{grid-template-columns:minmax(0,1fr) auto;grid-template-rows:48px 44px;gap:4px 10px;height:112px;padding:6px 12px;bottom:var(--nav-height)}
  & #transport #playingTitle{grid-area:1/1;display:block;text-align:left;padding:0;font-size:14px}
  & #transport #playingTitle:before,& #transport #playingTitle .radioLogo.ready{display:none}
  & #transport #playingTitle:not([data-live=""]):after{margin:0;font-size:11px}
  & #transport #keys{grid-area:1/2;display:flex;gap:4px}
  & #transport #keys button:enabled,& #transport #keys #toggleSource:enabled{width:42px;height:42px}
  & #transport .masterLevel{grid-area:2/1}
  & #transport #outputLink{grid-area:2/2}
  & #stage #headline{font-size:23px;padding:12px}
  & main section.catalogCard{grid-template-columns:minmax(0,1fr);gap:6px}
  & main #radioTabs{grid-area:1/1/2/-1}
  & main #search{grid-area:2/1}
  & main #query{width:0;font-size:15px}
  & main #radioPicker{grid-area:3/1;max-width:100%}
  & main #radioPicker #radioRegion{padding:4px;font-size:13px}
  & #stage #stationDirectory:not([hidden]){grid-template-columns:minmax(0,1fr);gap:6px;padding:10px}
 }
}

html[data-face][data-design=tape][data-skin],html[data-face][data-design=native][data-skin]{
 --brushed:repeating-linear-gradient(0deg,#fff1 0 1px,#1510090c 1px 2px,transparent 2px 4px),linear-gradient(112deg,#9c968b,#eee9df 29%,#b5afa4 60%,#dfdad1);
 & #stage #gainControl input{writing-mode:horizontal-tb;direction:ltr;touch-action:none;width:80%;height:auto;min-height:0;aspect-ratio:1;border:3px solid #201f1e;border-radius:50%;box-shadow:0 6px 9px #0008,inset 0 0 0 2px #fff5;background:repeating-radial-gradient(circle,#fff1 0 1px,#0001 1px 2px),conic-gradient(#888,#eee,#777,#ccc,#777,#fff,#888);transform:rotate(var(--angle));cursor:ns-resize}
 & #stage #gainControl input::-webkit-slider-thumb{opacity:0}
 & #stage #gainControl input::-moz-range-thumb{opacity:0}
 & #stage #gainControl{--tick:#b72816}
 & #stage #gainControl input{background:linear-gradient(var(--tick),var(--tick)) center 4%/4px 16% no-repeat,repeating-radial-gradient(circle,#fff1 0 1px,#0001 1px 2px),conic-gradient(#888,#eee,#777,#ccc,#777,#fff,#888)}
}
html[data-face][data-design=tape][data-skin]{
 --page:#252220;--panel:#1a1817;--surface:#332d28;--accent:#ff684d;--ink:#fff5df;--line:#615346;--muted:#d6c3ad;
 & #faceName{font:italic 22px Georgia;color:var(--ink)}
 & #stage:not([hidden]){background:var(--brushed);grid-template-columns:56% 26% 18%;border-inline:10px solid #553422;border-radius:6px;box-shadow:inset 0 0 0 3px #35322e,0 4px 10px #0008;padding:1.6%}
 & #stage #mechanism{grid-area:1/1/3/4;grid-template-columns:56% 44%;pointer-events:none}
 & .spools{position:relative;display:flex;align-items:flex-start;justify-content:space-evenly;aspect-ratio:2/1}
 & .spools:before{content:'';position:absolute;inset:30% 11% 3%;border:5px solid #58341d;border-top:0;border-radius:0 0 16% 16%;box-shadow:0 3px 4px #0004}
 & .spools em{position:absolute;bottom:0;background:#201f1c;padding:1% 5%;font:italic clamp(14px,2vw,32px) Georgia;border:3px ridge #928978;border-radius:8px;box-shadow:0 3px 4px #0007}
 & .reel{position:relative;width:41%;aspect-ratio:1;border-radius:50%;background:repeating-radial-gradient(circle,#ffffff28 0 1px,#0001 1px 2px),conic-gradient(#777,#eee,#888,#eee,#999,#fff,#777);box-shadow:0 0 0 2px #50473e,0 4px 9px #0009,inset 0 0 0 3px #fff7}
 & .reel i{position:absolute;left:34%;top:6%;width:32%;height:24%;border-radius:48% 48% 30% 30%;transform-origin:50% 183%;background:repeating-radial-gradient(circle at 50% 183%,#493223 0 1px,#694a32 1px 2px);box-shadow:inset 0 4px 6px #000b,0 1px 2px white}
 & .reel i:nth-child(2){transform:rotate(120deg)}
 & .reel i:nth-child(3){transform:rotate(240deg)}
 & .reel b{position:absolute;inset:36%;border-radius:50%;background:radial-gradient(circle,#171512 20%,#fff8 23%,transparent 33%),conic-gradient(#777,#eee,#777,#eee,#777);box-shadow:0 1px 5px #0009}
 & .meters{display:flex;align-self:start;margin:5% 2%;padding:4%;gap:3%;background:#272522;border:4px ridge #4e4b45;border-radius:9px;box-shadow:0 3px 5px #0007}
 & .vu{flex:1;position:relative;overflow:hidden;aspect-ratio:1.58;border-radius:4px;background:radial-gradient(#fffbe4,#ffde9e);box-shadow:inset 0 3px 10px #4f2e12;color:#241e14;display:grid;place-items:center;font:bold clamp(11px,1.3vw,20px) Georgia}
 & .vu b{position:absolute;top:10%;font:600 clamp(8px,1vw,16px) monospace;border-bottom:2px solid #402519}
 & .vu i{position:absolute;bottom:-6%;width:2px;height:85%;background:#231b12;transform-origin:bottom;transition:transform 75ms linear}
 & .vu small{position:absolute;bottom:5%}
 & #stage #headline{grid-area:2/2;align-self:center;background:#171615;color:#fff4d8;font:600 clamp(18px,2vw,34px)/1.2 system-ui;padding:10px;border:3px inset #817766;border-radius:5px}
 & #stage #gainControl{grid-area:2/3;color:#251f17;flex-direction:row}
 & #stage #gainControl input{width:44%;max-width:100px}
 & #stage #stationDirectory:not([hidden]){grid-area:3/1/4/-1;padding-inline:0;border-top:1px solid #776f62;margin-top:12px;
  /* Reserve the preset keys even while the catalogue is empty or loading. */
  font-size:clamp(16px,1.6vw,24px);
  grid-template-rows:calc(2.4em + 24px);
  @media(max-width:1049px){grid-template-rows:repeat(5,calc(2.4em + 24px))}
  @media(max-width:760px){grid-template-rows:repeat(5,calc(2.4em + 18px))}
 }
 & #stage #stationDirectory .stationRow{background:linear-gradient(105deg,#d9bc8f,#fff3d7,#ead2aa);border:6px ridge #62594f;box-shadow:0 3px 5px #0008;color:#182844}
 & #stage #stationDirectory .current{border-color:#d23a23}
 & #stage #stationDirectory strong{font:italic 600 clamp(16px,1.6vw,24px) 'Segoe Print',Georgia}
 & #transport #keys button:enabled{background:var(--brushed);color:#171513;border:2px outset #bab6a9}
 & #transport #keys #toggleSource:enabled{color:#b71e0c}
 @media(max-width:760px){
  & #stage:not([hidden]){grid-template-columns:65% 35%;padding:12px;border-inline-width:5px}
  & #stage #mechanism{grid-area:1/1/2/-1;grid-template-columns:1fr}
  & .meters{margin:8px 0;padding:8px 12%;border-width:2px}
  & #stage #headline{grid-area:2/1;padding:6px;font-size:16px}
  & #stage #gainControl{grid-area:2/2;font-size:12px}
  & #stage #stationDirectory:not([hidden]){margin-top:5px;padding:7px 0}
  & #stage #stationDirectory .stationRow{border-width:3px}
 }
}
html[data-face][data-design=native][data-skin]{
 --page:#151311;--panel:#221e19;--surface:#30291f;--accent:#ffb752;--ink:#fff1d9;--line:#60503c;--muted:#cbbfa9;
 & header h1,& #faceName{font-family:Georgia}
 & #stage:not([hidden]){grid-template-columns:minmax(0,2fr) minmax(0,1fr);padding:4%;gap:18px;background:repeating-linear-gradient(#ffffff04 0 1px,#0001 1px 3px),linear-gradient(100deg,#191714,#39332d,#171615);border:4px solid #625b50;box-shadow:0 7px 14px #0009}
 & #stage .nativeScope{grid-area:1/1;padding:clamp(82px,8vw,112px) 25% 20px 4%;margin:0;border:4px solid transparent;border-radius:12px;background:linear-gradient(160deg,#281b0f,#0b0805) padding-box,linear-gradient(155deg,#40392e,#91826d) border-box;box-shadow:inset 0 0 24px #000}
 & #stage #nativeSpectrum{height:clamp(90px,9vw,162px);background:none;border:0}
 & .nativeScopeScale{color:#e4ac59;font-size:10px}
 & #stage #headline{color:var(--accent);font-family:monospace;text-shadow:0 0 9px #fa93096e;background:none;padding:18px 5%}
 & #stage #mechanism{grid-area:1/1;align-self:end;margin:0 3% 55px auto;width:20%;gap:10px;color:var(--accent)}
 & #mechanism i{font:14px monospace;display:flex;align-items:center;gap:8px}
 & #mechanism i:after{content:'';height:18px;flex:1;background:repeating-linear-gradient(90deg,transparent 0 5px,#150c05 5px 7px),linear-gradient(90deg,#ffb443 var(--meter),#462c0c var(--meter))}
 & #stage #gainControl{grid-area:1/2/3/3;--tick:#ffbf59;font-size:24px}
 & #stage #gainControl input{max-width:300px;background:linear-gradient(var(--tick),var(--tick)) center 4%/4px 14% no-repeat,repeating-radial-gradient(circle,#fff1 0 1px,#0001 1px 2px),conic-gradient(#111,#57534e,#151311,#494641,#111);outline:6px dotted #c6b99f;outline-offset:7px;margin:18px}
 & #stage #stationDirectory:not([hidden]){grid-area:2/1;padding:0;gap:5px}
 & #stage #stationDirectory .stationRow{background:linear-gradient(#413b34,#151310);box-shadow:inset 0 1px #fff3,0 3px 5px black}
 & #stage #stationDirectory .stationRow.current{color:var(--accent);border-color:var(--accent)}
 @media(max-width:900px){
  & #stage:not([hidden]){grid-template-columns:minmax(0,1fr);padding:12px;gap:8px}
  & #stage #gainControl{grid-area:2/1;font-size:18px}
  & #stage #gainControl input{width:min(48vw,190px)}
  & #stage #stationDirectory:not([hidden]){grid-area:3/1;grid-template-columns:repeat(6,minmax(0,1fr))}
  & .stationRow{grid-column:span 2}
  & .stationRow:nth-child(n+4){grid-column:span 3}
 }
}

html[data-face][data-design=night][data-skin]{
 --page:#0d0b14;--panel:#17141f;--surface:#241d33;--accent:#d398ff;--ink:#faf6ff;--line:#4a365f;--muted:#c5b6d6;
 & #stage:not([hidden]){grid-template-columns:46% 9% 45%;background:radial-gradient(#ffffff09 1px,transparent 1px) 0 0/4px 4px,#14121b}
 & #stage #headline{grid-area:1/1/2/-1;padding:12px 18px;font-size:26px;background:none}
 & #stage #signal{grid-area:2/1/3/-1;height:clamp(72px,11vh,125px);background:transparent}
 & #stage #mechanism{grid-area:3/3;place-items:center;padding:5%}
 & #platter{position:relative;width:min(100%,44vh);aspect-ratio:1;border:0;border-radius:50%;background:#15121d;box-shadow:0 6px 12px black;margin:0;padding:0;display:grid;place-items:center}
 & #platter i{position:absolute;inset:3%;border-radius:50%;background:repeating-radial-gradient(circle,#ffffff0a 0 1px,#0001 1px 3px),conic-gradient(#101019,#553675,#191222,#895bab,#0e0c18,#60417b,#101019);border:5px double #b29dcb;box-shadow:0 0 12px #a354ea99,inset 0 0 20px black}
 & #platter i:before{content:'';position:absolute;inset:4%;border-radius:50%;background:repeating-conic-gradient(#ebbaff 0 1.1deg,transparent 1.1deg 15deg);mask:radial-gradient(transparent 62%,black 63%);filter:drop-shadow(0 0 5px #ad48ff)}
 & #platter b{position:absolute;inset:29%;display:grid;place-items:center;overflow:hidden;border:2px solid #d5a5ff;border-radius:50%;background:#100c19;box-shadow:0 0 18px #a33eda;color:white;font-size:clamp(12px,1.8vw,22px);overflow-wrap:anywhere}
 & #platter .radioLogo.ready{display:block;position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:white}
 & #stage #gainControl{grid-area:3/2}
 & #stage #gainControl input{border-radius:2px;width:10px}
 & #stage #gainControl input::-webkit-slider-thumb{border-radius:3px;width:32px;height:20px;background:linear-gradient(#999,#222 48%,white 50%,#333 54%,#888)}
 & #stage #stationDirectory:not([hidden]){grid-area:3/1;grid-template-columns:repeat(6,minmax(0,1fr));align-self:center;gap:12px;padding:22px}
 & #stage #stationDirectory .stationRow{grid-column:span 2;display:block;background:linear-gradient(145deg,color-mix(in srgb,var(--pad) 80%,white),color-mix(in srgb,var(--pad) 52%,black));border:2px solid var(--pad);box-shadow:inset 0 0 14px #fff4,0 3px 6px black;border-radius:14px;--pad:#a956ff}
 & #stage #stationDirectory .stationRow:nth-child(n+4){grid-column:span 3}
 & .stationRow:nth-child(2){--pad:#f35974!important}
 & .stationRow:nth-child(3){--pad:#00c1a8!important}
 & .stationRow:nth-child(4){--pad:#377cff!important}
 & .stationRow:nth-child(5){--pad:#cb43bd!important}
 & #stage #stationDirectory .stationRow.current{border-color:white;box-shadow:0 0 17px var(--pad),inset 0 0 16px var(--pad)}
 & #stage #stationDirectory .stationRow button:first-child{height:clamp(100px,15vh,185px);color:white;text-shadow:0 1px 3px #0009;padding-top:22px}
 & #stage #stationDirectory .radioLogo.ready{display:block;width:45px;height:45px;object-fit:contain;margin:0 auto 6px;border-radius:7px}
 & #stage #stationDirectory button:last-child{position:absolute;right:2px;top:0;width:30px;min-height:30px}
 @media(max-width:760px){
  & #stage:not([hidden]){grid-template-columns:85% 15%}
  & #stage #mechanism{grid-area:3/1;padding:12px}
  & #platter{width:min(54vw,260px)}
  & #stage #stationDirectory:not([hidden]){grid-area:4/1/5/-1;padding:10px;gap:6px}
  & #stage #stationDirectory .stationRow button:first-child{height:76px;padding:20px 4px 3px}
  & #stage #stationDirectory .radioLogo.ready{width:26px;height:26px}
  & #stage #stationDirectory strong{font-size:12px}
 }
}
html[data-face][data-design=phosphor][data-skin]{
 --page:#111510;--panel:#1a2019;--surface:#15251b;--accent:#e7fb56;--ink:#8bf9a1;--line:#49553e;--muted:#96bf94;font-family:Consolas,monospace;
 & #stage:not([hidden]){grid-template-columns:minmax(0,3fr) minmax(230px,1fr);border:10px solid transparent;border-radius:20px;background:linear-gradient(#031709,#031709) padding-box,linear-gradient(145deg,#626655,#30352b 55%,#535946) border-box;overflow:hidden;box-shadow:inset 0 0 0 4px #080c07,inset 0 0 28px black}
 & #stage #skinHost{grid-area:2/1;height:clamp(290px,44vh,540px)}
 & #stage #headline{grid-area:1/1;font:600 clamp(21px,2.4vw,36px) Consolas,monospace;background:none;color:var(--ink);text-shadow:0 0 8px #46ff7288}
 & #stage #stationDirectory:not([hidden]){grid-area:1/2/3/3;grid-template-columns:minmax(0,1fr);padding:10px;gap:0;border-left:1px solid #356e40}
 & #stage #stationDirectory .stationRow{border:0;border-bottom:1px solid #244c30;box-shadow:none;background:none;border-radius:0}
 & #stage #stationDirectory .current{color:var(--accent)}
 & #stage #stationDirectory button:first-child{display:flex;align-items:center;text-align:left;gap:9px}
 & #stage #stationDirectory button:first-child:before{display:grid;place-items:center;content:counter(memory);background:linear-gradient(#ded4bd,#857b67);color:#171712;border:2px outset #9e9584;box-shadow:0 3px 4px black;flex:0 0 34px;height:36px;border-radius:5px;margin:0;mask:none}
 & #stage #stationDirectory strong{font:600 17px Consolas,monospace;text-transform:uppercase}
 & #stage:not([data-presets]) #skinHost,& #stage:not([data-presets]) #headline{grid-column:1/-1}
 & #stage:after{content:'';position:absolute;inset:0;pointer-events:none;background:repeating-linear-gradient(#0001 0 1px,transparent 1px 3px)}
 @media(max-width:760px){
  & #stage:not([hidden]){grid-template-columns:minmax(0,1fr);border-width:5px}
  & #stage #skinHost{height:24vh}
  & #stage #stationDirectory:not([hidden]){grid-area:3/1;padding:0 8px}
  & #stage #stationDirectory button:first-child:before{display:none}
  & #stage #stationDirectory strong:before{content:counter(memory)'. '}
 }
}
html[data-face][data-design=waterfall][data-skin],html[data-face][data-design=contour][data-skin]{
 & #stage:not([hidden]){grid-template-columns:23% minmax(0,1fr) 68px;grid-template-rows:minmax(0,1fr);height:clamp(430px,62vh,790px);overflow:hidden}
 & #stage #headline{grid-area:1/2;z-index:1;align-self:start;padding:22px 4% 50px}
 & #stage #skinHost{grid-area:1/2;min-height:0}
 & #stage #gainControl{grid-area:1/3;min-height:0}
 & #stage #stationDirectory:not([hidden]){grid-area:1/1;grid-template-columns:minmax(0,1fr);gap:0;padding:14px}
 & #stage #stationDirectory .stationRow{border:0;border-radius:0;border-bottom:var(--edge);background:transparent}
 & #stage #stationDirectory .current{color:var(--accent);box-shadow:inset 0 0 23px #00e9ff44;border-radius:8px}
 & #stage #stationDirectory button:first-child{text-align:left}
 & #stage:not([data-presets]) :is(#skinHost,#headline){grid-column:1/3}
 & #transport{background:color-mix(in srgb,var(--panel) 90%,transparent);backdrop-filter:blur(16px);border:var(--edge);border-radius:24px}
 & #transport #keys button:enabled{border-radius:50%;width:48px;height:48px}
 @media(max-width:760px){
  & #stage:not([hidden]){grid-template-columns:minmax(0,1fr) 46px;grid-template-rows:clamp(240px,36vh,340px) auto;height:auto}
  & #stage #gainControl{grid-area:1/2}
  & #stage #skinHost,& #stage #headline,& #stage:not([data-presets]) :is(#skinHost,#headline){grid-area:1/1}
  & #stage #stationDirectory:not([hidden]){grid-area:2/1/3/-1;padding:0 10px}
 }
}
html[data-face][data-design=waterfall][data-skin]{
 --page:#02121c;--panel:#062933;--surface:#05313c;--line:#1e5962;--ink:#efffff;--accent:#5dfff5;--muted:#a2d2db;
 & #stage #gainControl input{background:linear-gradient(90deg,#fff5,transparent 40%,#0004 80%,#fff5),linear-gradient(to top,#00e5ee var(--amount),#031b26 var(--amount));box-shadow:0 0 16px #00d9eb44;border-color:#96ebf3}
 & #stage #stationDirectory button:first-child:before{display:block;content:'';width:16px;height:16px;background:repeating-radial-gradient(circle,#4de8ec 0 1px,transparent 2px 4px);float:left;margin-right:8px;mask:none}
}
html[data-face][data-design=contour][data-skin]{
 --page:#16081b;--panel:#260d28;--surface:#381531;--line:#663958;--accent:#ff8dcc;--ink:#fff5fe;--muted:#ddb7d5;
 & #stage:not([hidden]){display:grid;grid-template-columns:minmax(0,1fr) 52px;grid-template-rows:minmax(0,1fr);height:clamp(440px,65svh,840px);border:0}
 & #stage #skinHost,& #stage:not([data-presets]) #skinHost{grid-area:1/1/2/-1}
 & #stage #headline,& #stage:not([data-presets]) #headline{grid-area:1/1;padding:4% 5%;font-weight:350;background:none;font-size:clamp(26px,4vw,62px)}
 & #stage #gainControl{grid-area:1/2;min-height:0}
 & #stage #gainControl input{width:3px}
 & #stage #stationDirectory:not([hidden]){grid-area:1/1;position:relative;margin-top:clamp(112px,9vw,152px);display:block;padding:0}
 & #stage #stationDirectory .stationRow{position:absolute;width:max-content;max-width:35%;grid-template-columns:minmax(0,1fr) 44px;border:0;background:none;box-shadow:none;text-shadow:0 1px 6px black}
 & #stage #stationDirectory .stationRow.current:before{display:none}
 & .stationRow:nth-child(1){top:38%;left:36%}
 & .stationRow:nth-child(2){top:15%;left:9%}
 & .stationRow:nth-child(3){top:0;left:62%}
 & .stationRow:nth-child(4){top:64%;left:60%}
 & .stationRow:nth-child(5){top:78%;left:6%}
 & #stage #stationDirectory button:first-child{display:flex;align-items:center;gap:12px;text-shadow:0 1px 5px #170511}
 & #stage #stationDirectory button:first-child:before{display:block;content:'';flex:0 0 12px;height:12px;background:#401433;border:2px solid white;border-radius:50%;mask:none;margin:0}
 & #stage #stationDirectory .current button:first-child:before{background:white;box-shadow:0 0 12px 6px #ff5a96,0 0 0 10px #ffc0e061,0 0 0 20px #ffc0e035}
 & #stage #stationDirectory strong{font-size:clamp(15px,1.5vw,24px)}
 @media(max-width:760px){
  & #stage #stationDirectory .stationRow{max-width:75%;left:6%}
  & #stage #stationDirectory .stationRow:nth-child(odd){left:22%}
  & .stationRow:nth-child(2){top:19%}
  & .stationRow:nth-child(4){top:57%}
  & .stationRow:nth-child(5){top:76%}
 }
}

html[data-face][data-design=mix][data-skin]{
 --page:#10161e;--panel:#1b2633;--surface:#233040;--line:#3a4859;--ink:#f0f6ff;--muted:#aebfd1;--accent:#51b6ff;
 & #stage:not([hidden]){grid-template-columns:22% minmax(0,1fr) 12%;grid-template-rows:auto clamp(300px,42vh,520px) auto;border-radius:4px;overflow:hidden}
 & #stage #headline{grid-area:1/1/2/-1;background:linear-gradient(#253441,#17232f);font-size:26px}
 & #stage #signal{grid-area:2/2;align-self:stretch;height:clamp(300px,42vh,520px);background:repeating-linear-gradient(90deg,#ffffff10 0 1px,transparent 1px 6.25%),#111922}
 & #stage #mechanism{grid-area:2/1;grid-template-rows:repeat(4,1fr)}
 & #mechanism button{min-width:0;margin:0;padding:6px 12px;border:0;border-left:5px solid var(--track);border-radius:0;border-bottom:var(--edge);text-align:left;color:var(--ink);background:linear-gradient(100deg,#ffffff0a,transparent);--track:#ffcb33}
 & #mechanism button:nth-child(2){--track:#2da1ff}
 & #mechanism button:nth-child(3){--track:#cf79ff}
 & #mechanism button:nth-child(4){--track:#51eac1}
 & #mechanism button[aria-pressed=true]{background:color-mix(in srgb,var(--track) 22%,transparent);color:var(--track)}
 & #stage #gainControl{min-height:0;grid-area:2/3;background:repeating-linear-gradient(transparent 0 11px,#ffffff17 11px 12px);border-left:var(--edge)}
 & #stage #gainControl input{width:10px;border-radius:4px}
 & #stage #gainControl input::-webkit-slider-thumb{width:36px;height:24px;border-radius:3px;background:linear-gradient(#eee,#888 46%,#171a22 48% 52%,#ddd 55%,#888)}
 & #stage #stationDirectory:not([hidden]){grid-area:3/1/4/-1}
 & #stage #stationDirectory .current{background:linear-gradient(#3399ff,#0959a3)}
 @media(max-width:760px){
  & #stage:not([hidden]){grid-template-columns:29% minmax(0,1fr) 14%;grid-template-rows:auto 240px auto}
  & #stage #signal{height:240px}
  & #mechanism button{padding:4px;font-size:12px;overflow-wrap:anywhere}
  & #stage #stationDirectory:not([hidden]){grid-template-columns:repeat(2,minmax(0,1fr))}
 }
}
html[data-face][data-design][data-skin] #stage [hidden]{display:none!important}

html[data-face][data-design][data-skin] #stage #skinHost{align-self:stretch;border:0;max-height:none}
html[data-face][data-design][data-skin] #stage #skinHost iframe.instrument{border:0;max-height:none}
html[data-face][data-design=contour][data-skin] #stage #skinHost{position:absolute;inset:0;grid-area:auto;height:100%}
html[data-face][data-design=contour][data-skin] #stage #headline{color:white}
html[data-face][data-design=tape][data-skin] #stage #gainControl:not([hidden]){flex-direction:row;color:#33291c}
html[data-face][data-design][data-skin] #stage #gainControl input{flex:none}
html[data-face][data-design][data-skin] #stage #gainControl output{font:600 16px monospace;color:inherit}
html[data-face][data-design][data-skin] #stage #stationDirectory:not([hidden]) button:first-child strong{min-width:0}
html[data-face][data-design][data-skin] #stage .stationRow.current button:last-child{color:inherit}
html[data-face][data-design=tape][data-skin] #stage .vu:after{content:'';position:absolute;width:74%;height:28%;border-top:2px solid #482912;border-radius:50%;top:26%;left:13%}
html[data-face][data-design=tape][data-skin] #stage .vu b{border:0}
html[data-face][data-design=night][data-skin] #stage #gainControl input,html[data-face][data-design=mix][data-skin] #stage #gainControl input{width:12px}
html[data-face][data-design=night] #stage:not([data-presets]) #mechanism{grid-column:1/3}
html[data-face][data-design=night] #stage:not([data-presets]) #gainControl{grid-column:3}
@media(max-width:760px){
 html[data-face][data-design=night] #stage:not([data-presets]) #mechanism{grid-column:1}
 html[data-face][data-design=night] #stage:not([data-presets]) #gainControl{grid-column:2}
 html[data-face][data-design][data-skin] #stage #gainControl output{font-size:13px}
}

html[data-face][data-design][data-skin] #stage #gainControl input[type=range]{min-width:0;max-height:100%}
html[data-face][data-design=night][data-skin] #stage #gainControl input[type=range]{height:clamp(150px,30vh,310px)}
html[data-face][data-design=night][data-skin] #stage:not([hidden]){grid-template-rows:auto auto minmax(0,auto)}
html[data-face][data-design=night][data-skin] #stage #gainControl{min-height:0}
html[data-face][data-design=night][data-skin] #stage #mechanism{min-height:0}
html[data-face][data-design=night][data-skin] #platter b{font-size:clamp(11px,1.3vw,20px)}
html[data-face][data-design=tape][data-skin] #stage #gainControl:not([hidden]) input[type=range]{width:49%;flex:none;min-width:0}
html[data-face][data-design=tape][data-skin] #stage #gainControl:not([hidden]) output{color:#211d18}
html[data-face][data-design=contour][data-skin] #stage #headline{background:transparent}
html[data-face][data-design=contour][data-skin] #stage #stationDirectory .stationRow.current{box-shadow:none}
html[data-face][data-design=contour][data-skin] #stage #stationDirectory .stationRow.current button:first-child:before{box-shadow:0 0 16px 9px #ff5a96,0 0 0 calc(10px + var(--halo,0px)) #ffc0e061,0 0 0 calc(18px + 2 * var(--halo,0px)) #ffc0e01c;transition:box-shadow .12s}
html[data-face][data-design][data-skin] #stage #stationDirectory .stationRow button:first-child strong{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow-wrap:anywhere;line-height:1.2}
html[data-face][data-design=tape][data-skin] .reel{transition:transform 90ms linear}
html[data-face][data-design=night][data-skin] #platter i{transition:transform 90ms linear}
html[data-face][data-design][data-skin] #stage #stationDirectory .stationRow button:first-child:focus-visible{outline:2px solid currentColor}
@media(max-width:760px){
 html[data-face][data-design=night][data-skin] #stage #gainControl input[type=range]{height:min(40vw,185px)}
 html[data-face][data-design=night][data-skin] #stage:not([hidden]){grid-template-rows:auto auto clamp(178px,60vw,290px) auto}
 html[data-face][data-design=night][data-skin] #platter{width:min(52vw,248px)}
 html[data-face][data-design=night][data-skin] #stage #stationDirectory .stationRow button:first-child strong{font-size:12px}
 html[data-face][data-design=native][data-skin] #stage #stationDirectory .stationRow{grid-template-columns:minmax(0,1fr) 24px}
 html[data-face][data-design=native][data-skin] #stage #stationDirectory .stationRow button:first-child strong{font-size:13px}
 html[data-face][data-design=native][data-skin] #stage #stationDirectory .stationRow button:last-child{padding:0}
 html[data-face][data-design=waterfall][data-skin] #stage #stationDirectory .stationRow button:first-child strong{font-size:14px}
 html[data-face][data-design][data-skin] #stage #headline:not([data-live=""]):after{font-size:12px}
 html[data-face][data-design][data-skin] #stage #gainControl:not([hidden]) output{font-size:12px}
 html[data-face][data-design][data-skin] #stage #stationDirectory button:first-child{min-width:0}
}

html[data-face][data-design=mix][data-skin] #mechanism button:after{content:'';display:block;margin:10px 0 0;height:6px;border-radius:1px;background:#111720}
html[data-face][data-design=mix][data-skin] #mechanism button[aria-pressed=true]:after{background:repeating-linear-gradient(90deg,transparent 0 5px,#141820 5px 7px),linear-gradient(90deg,#4deb8d var(--meter,0%),#111720 var(--meter,0%))}
html[data-face][data-design=tape][data-skin]{
 & .spools em{bottom:4%;display:grid;justify-items:center;gap:4px;padding:5px 3%;border:2px solid #928978;white-space:nowrap;background:linear-gradient(#322f2c,#100e0b);font-size:clamp(14px,1.8vw,26px)}
 & .tapeClock{display:block;color:#fff7e6;font:600 clamp(9px,1.1vw,18px) Consolas,monospace;letter-spacing:.13em;background:repeating-linear-gradient(90deg,#161412 0 .72em,#655c52 .72em .80em);border:2px inset #736b5e;padding:1px 5px}
 & #stage:before,& #stage:after{content:'';position:absolute;top:8px;width:10px;height:10px;background:linear-gradient(45deg,transparent 40%,#191612 42% 54%,transparent 56%),radial-gradient(#eee,#59534a);border-radius:50%;box-shadow:0 1px 2px #14130e}
 & #stage:before{left:8px}
 & #stage:after{right:8px}
 & #stage #stationDirectory .stationRow.current{border-color:#e33518;box-shadow:0 0 7px #ec3419}
 & #stage #stationDirectory button:hover{color:#962c20}
 & #stage #gainControl:not([hidden]){padding-left:6px;gap:4px}
}
html[data-face][data-design=night][data-skin] #platter b:has(.ready){font-size:0}
html[data-face][data-design=night][data-skin] #stage #stationDirectory .stationRow:not(:has(.ready)) button:first-child:before{display:block;content:counter(memory,decimal-leading-zero);font:500 22px Consolas,monospace;opacity:.85;background:none;mask:none;width:auto;height:1.15em;aspect-ratio:auto;margin:0 auto 2px}
html[data-face][data-design=waterfall][data-skin] #stage #stationDirectory .current button:first-child:before{box-shadow:0 0 12px #00f1ff;border-radius:50%}
html[data-face][data-design=phosphor][data-skin] #stage #stationDirectory .stationRow.current button:first-child:before{background:#e5f663;box-shadow:0 0 11px #a5e44487}
html[data-face][data-design][data-skin] #stage #gainControl input[type=range]:focus-visible{outline:2px solid currentColor;outline-offset:3px}
@media(max-width:760px){
 html[data-face][data-design=tape][data-skin] .spools em{bottom:5%;padding:3px 4%;gap:2px}
 html[data-face][data-design=tape][data-skin] #stage #gainControl:not([hidden]){justify-content:space-evenly}
 html[data-face][data-design=night][data-skin] #stage #stationDirectory .stationRow:not(:has(.ready)) button:first-child:before{font-size:16px}
}

html[data-design]{scrollbar-gutter:stable}
html[data-design] main .catalogCard{overflow-anchor:none;box-sizing:border-box}
html[data-face]:is([data-design=native],[data-design=tape],[data-design=mix]) #stage #stationDirectory .stationRow button:first-child strong{min-height:2.4em;align-content:center}
html[data-face][data-design=native][data-skin] #stage #stationDirectory:not([hidden]){align-self:center}
@media(min-width:901px){
 html[data-face][data-design=native][data-skin] #stage #stationDirectory:not([hidden]){grid-template-columns:repeat(5,minmax(0,1fr))}
}

#bankMessage{display:none}
html[data-design=night][data-face][data-skin]{
 & .catalogCard[data-mode=favorites] #results{display:none!important}
 & #stage #stationDirectory:not([hidden]){height:calc(2 * clamp(100px,15vh,185px) + 64px);overflow-y:auto;align-content:center;align-content:safe center;box-sizing:border-box;grid-auto-rows:calc(clamp(100px,15vh,185px) + 4px)}
 & #stage #stationDirectory[data-saved=true] .stationRow:nth-child(n+6){grid-column:span 2}
 & #stage:has(#stationDirectory[data-saved=true]:empty) #bankMessage{display:block;grid-area:3/1;place-self:center;color:var(--muted);padding:10px;text-align:center}
 @media(max-width:760px){
  & #stage #stationDirectory:not([hidden]){height:186px;grid-auto-rows:80px}
  & #stage:has(#stationDirectory[data-saved=true]:empty) #bankMessage{grid-area:4/1/5/-1}
 }
}
html[data-face]:is([data-design=phosphor],[data-design=waterfall])[data-skin] #stage #skinHost,html[data-face][data-design=phosphor][data-skin] #stage #skinHost iframe.instrument,html[data-face][data-design=waterfall][data-skin] #stage #skinHost iframe.instrument{border-radius:0}

html[data-face][data-skin]:is([data-design=pulse],[data-design=glass],[data-design=resonance]){
 --page:#050506;--ink:#fafafa;--surface:#101012;--panel:var(--page);--line:#ffffff26;--muted:#aaaab1;--accent:#ff193d;
 & #faceName{display:none}
 & #stage:not([hidden]){--hero:clamp(310px,51svh,650px);grid-template-rows:var(--hero) auto;overflow:hidden;border:0;border-radius:0;background:none;margin:0 auto 18px;min-height:0}
 & #stage #signal{position:absolute;inset:0;width:100%;height:var(--hero);z-index:0;pointer-events:none}
 & #stage #headline{font:700 clamp(38px,7vw,112px)/1.1 'Segoe UI',sans-serif;letter-spacing:-.055em;padding:3% 2%;max-width:95%;color:white;text-shadow:0 2px 15px #0009}
 & #stage #headline:after{font-size:clamp(14px,1.4vw,21px);text-align:left}
 & #stage #stationDirectory:not([hidden]){grid-area:2/1;grid-template-columns:repeat(5,minmax(0,1fr));height:clamp(92px,12vh,135px);padding:4px 1%;gap:1vw;margin:0}
 & #stage #stationDirectory .stationRow{display:block;border:none;background:none;min-width:0;box-shadow:none}
 & #stage #stationDirectory .stationRow button:first-child{width:100%;height:100%;display:grid;place-items:center;position:relative;padding:4px 12%;color:white}
 & #stage #stationDirectory .stationRow button:last-child{position:absolute;right:0;top:0;width:30px;min-height:32px;padding:3px;color:var(--muted)}
 & #stage #stationDirectory .stationRow button:last-child[aria-pressed=true]{color:var(--accent)}
 & #stage #stationDirectory .radioLogo.ready{display:block;position:absolute;inset:12% 18%;width:64%;height:70%;object-fit:contain;filter:drop-shadow(0 7px 8px #ffffff20)}
 & #stage #stationDirectory button:has(.ready) strong{visibility:hidden}
 & #stage #stationDirectory .stationRow.current:after{content:'';position:absolute;bottom:0;left:15%;width:70%;height:3px;background:var(--accent);box-shadow:0 1px 14px 2px var(--accent);border-radius:8px;pointer-events:none}
 & #stage #stationDirectory .stationRow:hover{background:#ffffff0b}
 & main #search{background:#ffffff0d;border:1px solid var(--line);border-radius:28px;padding:0 12px}
 & #transport #keys button:enabled{background:none;box-shadow:none;border:0;border-radius:50%}
 & #transport #keys #toggleSource:enabled{background:var(--accent);color:white;width:54px;height:54px;border-radius:50%}
 @media(min-width:1050px){
  --rail:clamp(190px,16vw,248px);
  & header{position:fixed;inset:0 auto 0 0;width:var(--rail);height:100dvh;margin:0;display:flex;flex-direction:column;align-items:start;gap:28px;padding:36px 16px;border-right:1px solid var(--line);background:#09090ae6}
  & header #workspaceNav{display:flex;flex-direction:column;align-items:stretch;width:100%;background:none}
  & header #workspaceNav button:enabled{display:flex;justify-content:start;padding:16px 6px;font-size:clamp(14px,1.15vw,19px);box-shadow:none}
  & #transport{left:var(--rail);width:auto;right:0}
 }
 @media(max-width:1049px){
  & #stage:not([hidden]){--hero:clamp(210px,37svh,460px)}
  & #stage #stationDirectory:not([hidden]){height:88px}
  & #stage #stationDirectory .stationRow button:first-child strong{font-size:12px}
  & #stage #stationDirectory .stationRow button:last-child{top:auto;bottom:1px;right:50%;transform:translateX(50%)}
  & #stage #stationDirectory .stationRow button:first-child{padding:0 2px;height:60%}
  & #transport #keys #toggleSource:enabled{width:44px;height:44px}
 }
}
html[data-face][data-design=glass][data-skin]{
 --accent:#efbd72;--page:#121213;--surface:#222224;
 & #stage:not([hidden]){background:linear-gradient(115deg,#161617,#2a29272b 42%,#fff1 47%,transparent 55%),#0a0a0b;border-radius:14px}
 & #stage #headline{font-size:clamp(30px,5vw,86px);max-width:56%;padding-top:8%}
 & #stage #gainControl:not([hidden]){grid-area:1/1;align-self:center;justify-self:end;width:min(34%,calc(var(--hero)*.76));aspect-ratio:1;margin-right:6%;border-radius:50%;background:conic-gradient(from 220deg,var(--accent) calc(var(--amount)*.778),#464443 0 280deg,transparent 0)}
 & #stage #gainControl input{writing-mode:horizontal-tb;direction:ltr;touch-action:none;width:90%;height:90%;min-height:0;border:6px double #66625a;border-radius:50%;transform:rotate(var(--angle));background:linear-gradient(#ffe3a3,#ffe3a3) center 6%/1.5% 13% no-repeat,repeating-radial-gradient(circle,#fff1 0 1px,#0001 1px 2px),conic-gradient(#101011,#504e4a,#151517,#090909,#484643,#151515,#101011);box-shadow:0 0 0 3px #151515,inset 0 0 18px black;cursor:ns-resize}
 & #gainControl input::-webkit-slider-thumb{opacity:0}
 & #gainControl input::-moz-range-thumb{opacity:0}
 & #gainControl output{position:absolute;bottom:16%;font-size:clamp(15px,2vw,32px);pointer-events:none}
 & #stage #stationDirectory .stationRow{background:linear-gradient(140deg,#484746,#191919 30%,#272727 52%,#090909 53%);border:1px solid #fff3;border-radius:12px;box-shadow:inset 0 1px #fff5,0 4px 6px black}
 & #transport #keys #toggleSource:enabled{color:#21170a}
 @media(max-width:690px){
  & #stage #headline{max-width:98%;padding-top:2%}
  & #stage #gainControl:not([hidden]){align-self:end;justify-self:center;width:min(48%,calc(var(--hero)*.58));margin:0 0 10px}
 }
}
html[data-face][data-design=resonance][data-skin]{
 --accent:#387fff;--page:#040912;--surface:#0b1528;
 & #stage:not([hidden]){--hero:min(85vw,54svh,650px);grid-template-rows:80px var(--hero);padding-bottom:18px;background:radial-gradient(circle at 50% 56%,#10378588,transparent 58%)}
 & #stage #headline{font-size:clamp(23px,3vw,40px);padding:0;text-align:center;max-width:95%;justify-self:center}
 & #stage #headline:after{width:fit-content;margin-inline:auto}
 & #stage #signal{top:80px;left:50%;right:auto;translate:-50% 0;width:min(100%,var(--hero));height:var(--hero)}
 & #stage #mechanism:not([hidden]){grid-area:2/1;place-items:center;pointer-events:none;z-index:1}
 & #stage #orbPlay{pointer-events:auto;background:#030916;border:2px solid #90ceff;box-shadow:0 0 18px #197cff,inset 0 0 26px #1251dd;border-radius:50%;width:calc(var(--hero)*.34);aspect-ratio:1;padding:0;display:grid;place-items:center;overflow:hidden}
 & #orbPlay span{position:relative;display:grid;place-items:center;width:100%;height:100%;overflow-wrap:anywhere;font:bold calc(var(--hero)*.042)/1.1 system-ui;color:white}
 & #orbPlay span:has(.ready){font-size:0}
 & #orbPlay img.ready{display:block;position:absolute;width:74%;height:74%;object-fit:contain}
 & #stage #stationDirectory:not([hidden]){position:relative;justify-self:center;display:block;width:var(--hero);height:var(--hero);padding:0;pointer-events:none}
 & #stage #stationDirectory .stationRow{position:absolute;width:15%;aspect-ratio:1;border-radius:50%;background:#0b1528;border:1px solid #85baff;translate:-50% -50%;pointer-events:auto;box-shadow:0 0 16px #2467ff55}
 & #stage #stationDirectory .stationRow.current{box-shadow:0 0 18px 4px var(--accent)}
 & #stage #stationDirectory .stationRow.current:before,
 & #stage #stationDirectory .stationRow.current:after{display:none}
 & .stationRow:nth-child(1){left:10%;top:64%}
 & .stationRow:nth-child(2){left:26%;top:85%}
 & .stationRow:nth-child(3){left:50%;top:94%}
 & .stationRow:nth-child(4){left:74%;top:85%}
 & .stationRow:nth-child(5){left:90%;top:64%}
 & #stage #stationDirectory .stationRow button:first-child{height:100%;border-radius:50%;padding:0;overflow:hidden}
 & #stage #stationDirectory .stationRow button:first-child strong{font-size:clamp(10px,1vw,15px)}
 & #stage #stationDirectory .stationRow button:last-child{top:-13px;right:-11px;bottom:auto;transform:none;min-height:26px;width:26px;border-radius:50%;background:#101d39}
}
html[data-face]:is([data-design=resonance],[data-design=glass],[data-design=pulse]) main #radioPicker{
 display:grid;grid-template-columns:minmax(0,1fr) 44px;
 & #radioRegion{width:100%;max-width:none;grid-area:1/1}
 & #rollStations{grid-area:1/2}
 & small{grid-area:2/1/3/-1}
 & small:empty{display:none}
 &:has(small:empty){row-gap:0}
}
html[data-face]:is([data-design=phosphor],[data-design=waterfall])[data-skin] #stage #stationDirectory .stationRow button:first-child strong{min-height:2.4em;align-content:center}
html[data-design] main #equalizer{
 grid-column:1/-1;width:min(100%,1040px);margin:0 auto;padding:clamp(10px,2vw,26px);color:var(--ink);background:transparent;border:0;box-shadow:none;
 --cap:var(--accent);--bed:var(--surface);--radius:12px;
 & h2{font-size:clamp(24px,3vw,42px);letter-spacing:-.04em;margin:0 0 18px}
 & h3{margin:0 0 9px;color:inherit;font-size:15px;font-weight:600}
 & .eqEffects{margin-bottom:18px}
 & .eqModes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}
 & button{font:inherit;font-size:clamp(12px,1.3vw,16px);min-height:44px;background:var(--bed);border:1px solid var(--line);border-radius:var(--radius);color:inherit;padding:5px;overflow-wrap:anywhere}
 & button[aria-pressed=true],& .eqActions button:last-child:enabled{color:var(--accent);border-color:currentColor;box-shadow:inset 0 -3px currentColor;background:color-mix(in srgb,var(--accent) 12%,var(--surface))}
 & .eqBands{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));margin:22px 0;padding:16px 0;background:var(--bed);border:1px solid var(--line);border-radius:var(--radius)}
 & label{display:grid;grid-template-columns:minmax(0,1fr);justify-items:center;gap:12px;margin:0;min-width:0;font:600 clamp(10px,1.25vw,15px) monospace}
 & label b{font:inherit;white-space:nowrap;letter-spacing:-.05em}
 & output{color:var(--accent);white-space:nowrap;min-width:0;width:100%;margin:0;text-align:center;justify-self:center}
 & input{appearance:none;writing-mode:vertical-lr;direction:rtl;width:100%;height:clamp(150px,30svh,310px);margin:0;padding:0;cursor:ns-resize;touch-action:none;border:0;background:linear-gradient(var(--accent),var(--accent)) center/70% 1px no-repeat,repeating-linear-gradient(to bottom,var(--line) 0 1px,transparent 1px 10%) center/42% 90% no-repeat}
 & input::-webkit-slider-runnable-track{width:5px;border-radius:4px;background:linear-gradient(to top,var(--accent) var(--value),var(--line) var(--value))}
 & input::-webkit-slider-thumb{appearance:none;width:24px;height:20px;margin-left:-9.5px;border:1px solid var(--line);border-radius:var(--radius);background:var(--cap);box-shadow:0 2px 6px #0006}
 & input::-moz-range-track{width:5px;background:var(--line)}
 & input::-moz-range-thumb{width:24px;height:20px;border-radius:var(--radius);background:var(--cap)}
 & .eqActions{display:flex;align-items:center;gap:10px}
 & .eqActions button{padding-inline:18px}
 & small{margin-right:auto;max-width:62%;line-height:1.45;color:var(--muted)}
 @media(max-width:650px){
  padding:0;
  & .eqModes{grid-template-columns:repeat(4,minmax(0,1fr))}
  & .eqActions{display:grid;grid-template-columns:1fr 1fr}
  & small{grid-column:1/-1;max-width:none}
  & label b,& output{font-size:clamp(8px,2.4vw,12px)}
 }
}
html:is([data-design=tape],[data-design=analog],[data-design=native]) main #equalizer{
 --radius:4px;--cap:linear-gradient(#fff,#afa999 43%,#28221d 44% 56%,#ded7c3 57%,#80796c);
 & .eqBands{box-shadow:inset 0 2px 8px #0004}
 & label{border-inline-end:1px solid var(--line)}
 & label:last-child{border:0}
}
html[data-design=tape] main #equalizer{--bed:linear-gradient(110deg,#c7bcaa,#f6f0dc,#b7b0a4);color:#281c13;--accent:#93281f;--muted:#422a20;background:#d6cdbd;border:5px solid #634739;padding:10px}
html[data-design=native] main #equalizer{--bed:linear-gradient(#302b24,#120f0a);--cap:linear-gradient(#665a47,#161410 40%,#ffb342 41% 55%,#161410 56%,#514838)}
html[data-design=phosphor] main #equalizer{--radius:1px;--bed:repeating-linear-gradient(#041408 0 3px,#102917 3px 4px);--cap:linear-gradient(#184d29,#aff976,#184d29);text-shadow:0 0 7px #65ff8566}
html[data-design=kiln] main #equalizer{--radius:3px;--bed:repeating-linear-gradient(45deg,#393633 0 1px,#252321 1px 14px);--cap:linear-gradient(#ffab48,#f65c12)}
html[data-design=mix] main #equalizer{--radius:5px;--cap:linear-gradient(#657886,#253644 40%,white 42% 55%,#1d303e 57%);& label:nth-child(odd){--accent:#fead45}}
html[data-design=night] main #equalizer{--bed:linear-gradient(145deg,#272338,#110e1e);--cap:radial-gradient(circle,#fff6c1,#ffad58 45%,#4b344d 50%)}
html[data-design=glass] main #equalizer{--bed:linear-gradient(145deg,#353535,#131314 48%,#232322 49%,#080809);--cap:linear-gradient(#ffebb7,#bf8841)}
html[data-design=waterfall] main #equalizer{--bed:linear-gradient(#083953,#031b29);--cap:linear-gradient(#97fff0,#07aacb)}
html[data-design=contour] main #equalizer{--bed:repeating-radial-gradient(ellipse at 30% 160%,#34203e 0 1px,#1c162b 2px 12px);--cap:linear-gradient(90deg,#bc8cff,#ff73bc)}
html[data-design=resonance] main #equalizer{--bed:radial-gradient(circle at center,#0d2858,#050c1a);--cap:radial-gradient(circle,#061029 40%,#82cfff 47%,#286bfc 64%,#09122a 70%);--radius:22px}
html[data-design=pulse] main #equalizer{--bed:linear-gradient(#111,#080809);--cap:linear-gradient(120deg,#ff6331,#ff002e);--radius:22px}
@media(max-width:1049px){
 html[data-design][data-skin] header #workspaceNav button[data-page]:enabled{min-width:0;font-size:clamp(9px,2.1vw,12px);padding-inline:1px;overflow-wrap:anywhere}
}
html[data-design=tape] main #equalizer :is(button[aria-pressed=true],.eqActions button:last-child:enabled){background:#812919;color:#fff4db;box-shadow:inset 0 1px 5px #32180b}
@media(max-width:650px){
 html[data-design] main #equalizer{
  & h2{margin-bottom:10px;font-size:21px}
  & .eqModes{gap:4px}
  & .eqModes button{min-height:44px;font-size:clamp(10px,2.85vw,13px);padding:3px 1px}
  & h3{margin-bottom:5px;font-size:13px}
  & .eqEffects{margin-bottom:10px}
  @media(max-width:360px){& .eqModes{grid-template-columns:repeat(2,minmax(0,1fr))}}
  & .eqBands{padding:10px 0;margin:12px 0}
  & label{gap:6px}
  & input{height:clamp(120px,calc(100svh - 660px),235px)}
  & .eqActions small{grid-row:2;font-size:12px}
  & .eqActions{gap:6px}
 }
}
html[data-design][data-skin][data-view=equalizer]{
 & body{display:flex;flex-direction:column;box-sizing:border-box;min-height:100dvh;padding-bottom:calc(var(--foot) + 10px)}
 & header{margin-bottom:0;flex-shrink:0}
 & main{flex:1;display:flex;min-width:0;margin-block:0}
 & main #equalizer{display:flex;flex-direction:column;padding-block:10px 0;align-self:stretch;max-height:850px}
 & main #equalizer h2{margin:0 0 6px;font-size:clamp(23px,2.1vw,34px)}
 & main #equalizer h3{margin:0 0 5px}
 & main #equalizer .eqBands{flex:1;margin:12px 0;padding:10px 0}
 & main #equalizer label{grid-template-rows:auto minmax(100px,1fr) auto;gap:7px}
 & main #equalizer input{height:100%;min-height:100px;contain:size}
 & main #equalizer .eqActions{margin:0}
 & main #equalizer .eqEffects{margin-bottom:10px}
 @media(min-width:1050px){
  & main #equalizer .eqModes{grid-template-columns:repeat(8,minmax(0,1fr))}
  & main #equalizer .eqModes button{font-size:clamp(12px,1vw,15px);padding:3px}
 }
 @media(max-width:1049px){
  & main #equalizer{padding-block:5px}
  & main #equalizer .eqBands{margin:6px 0;padding:6px 0}
  & main #equalizer .eqModes{grid-template-columns:repeat(4,minmax(0,1fr))}
  & main #equalizer .eqModes button{min-height:38px}
  & main #equalizer h3{font-size:13px;margin:0 0 3px}
  & main #equalizer .eqActions{gap:4px}
 }
}
@media(max-width:650px) and (max-height:870px){
 html[data-design][data-skin][data-view=equalizer] main #equalizer{
  & h2{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  & .eqBands{flex:1 0 140px;min-height:0;padding:4px 0}
  & label{gap:4px;grid-template-rows:auto minmax(96px,1fr) auto}
  & input{height:100%;min-height:96px;max-height:100%;width:100%;min-width:0}
  & .eqEffects{margin-bottom:5px}
  & .eqActions small{font-size:11px;line-height:1.2}
  & .eqActions button{min-height:38px}
 }
}
html[data-design] main #events .eventRow[data-event=reminder] label::before{background:var(--accent);clip-path:none;border-radius:50%;box-shadow:0 0 0 2px var(--surface),0 0 0 3px var(--accent)}
html[data-design] main #events .eventRow[data-event=cooled] label::before{background:var(--accent);clip-path:polygon(0 10%,50% 62%,100% 10%,100% 48%,50% 100%,0 48%)}
html[data-design] #pauseClock{color:var(--accent);font-variant-numeric:tabular-nums}
html[data-design] main #bedPlan:not([hidden]){
 display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:.88rem;margin:.5rem 0;
 & span{flex:1;min-width:6em}
 & bdi{color:var(--accent);font-variant-numeric:tabular-nums}
 & select{margin:0;width:104px}
}
html[data-design] main #fanTest{
 grid-column:1/-1;min-width:0;border-top:1px solid var(--line);padding-block:4px 16px;
 & summary{display:flex;align-items:center;gap:12px;min-height:48px;cursor:pointer;font-weight:600;list-style:none}
 & summary::-webkit-details-marker{display:none}
 & svg{flex:0 0 23px;width:23px;color:var(--accent)}
 & summary:after{content:'';margin-inline-start:auto;width:8px;height:8px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:rotate(45deg)}
 &[open] summary:after{transform:rotate(225deg)}
 & .fanBody{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;align-items:center;line-height:1.45}
 & p{margin:0;font-size:.93rem;max-width:62ch}
 & small{display:block;color:var(--muted);overflow-wrap:anywhere}
 & #fanActions{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}
 & button{margin:0;min-height:44px;white-space:normal;overflow-wrap:anywhere}
 & #fanMeasure{color:var(--ink);border:1px solid var(--accent)}
 & #fanStatus:not(:empty){font-size:.9rem;font-weight:550;margin-bottom:8px}
 & #fanPlot{font-variant-numeric:tabular-nums;font-size:.86rem;min-width:0}
 & #fanPlot>div:first-child{display:flex;gap:8px 18px;flex-wrap:wrap;justify-content:space-between}
 & #fanPlot strong{color:var(--accent)}
 & .fanBands{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:4px;text-align:center;margin:10px 0;font-size:clamp(10px,2.4vw,12px)}
 & .fanBands>div>div{height:74px;border-bottom:1px solid var(--line);display:flex;align-items:end;justify-content:center;gap:3px;background:repeating-linear-gradient(transparent 0 calc(25% - 1px),var(--line) calc(25% - 1px) 25%)}
 & .fanBands i{background:var(--muted);width:min(28%,18px);border-radius:2px 2px 0 0}
 & .fanBands i+i{background:var(--accent)}
 & .fanBands bdi{display:block;color:var(--ink)}
 @media(max-width:850px){& .fanBody{grid-template-columns:minmax(0,1fr)}}
}
html[data-design] main #quietRow:not([hidden]){
 display:grid;grid-column:1/-1;align-items:center;gap:12px;grid-template-columns:22px minmax(0,1fr) auto 44px;
 margin:0;padding:0 0 12px;border-bottom:1px solid var(--line);min-height:48px;cursor:pointer;
 & svg{width:22px;height:22px}
 & bdi{font-variant-numeric:tabular-nums;font-weight:600;direction:ltr}
 & input{appearance:none;display:block;width:44px;height:26px;min-height:0;margin:0;padding:3px;
  cursor:pointer;border:1px solid currentColor;border-radius:20px;background:transparent;color:inherit}
 & input::before{content:'';display:block;width:18px;height:18px;border-radius:50%;background:currentColor}
 & input:checked{background:var(--accent);border-color:var(--accent)}
 & input:checked::before{margin-inline-start:auto;background:var(--surface)}
 & input:focus-visible{outline:2px solid currentColor;outline-offset:4px}
 & input:disabled{opacity:.6}
}
html[data-design][data-quiet] #quietRow :is(svg,bdi){color:var(--accent)}
html[data-design][data-quiet] #workspaceNav [data-page=devices] svg{color:var(--accent)}
html[data-design][data-quiet] #transport .masterLevel output{display:block;min-width:3ch;text-align:center;font-variant-numeric:tabular-nums}
@media(max-width:650px){
 html[data-design][data-quiet] #transport .masterLevel svg{display:none}
 html[data-design] main #equalizer .eqBands label :is(b,output){font-size:clamp(9px,2.4vw,12px);letter-spacing:-.05em}
 html[data-design] main #equalizer .eqModes button{hyphens:auto}
}
@media(max-width:400px){
 html[data-design][data-skin] main #equalizer .eqBands label b span{display:none}
 html[data-design][data-skin] main #equalizer .eqBands label b{font-size:11px}
}
html[data-design] main #appearanceFields{
 grid-column:1/-1;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1.3rem;align-items:center;padding-bottom:16px;border-bottom:1px solid var(--line);
 & label{display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:14px;margin:0;min-width:0}
 & select{min-width:0;width:100%;margin:0;color:var(--ink);background-color:var(--surface);border:1px solid var(--line);min-height:44px}
 @media(max-width:760px){gap:10px;margin-bottom:16px;& label{grid-template-columns:1fr;gap:6px}& select{padding-inline:7px}}
}
html[data-view=devices][data-design][data-skin]{
 & #stage:not([hidden]){--hero:clamp(170px,30svh,380px);margin-bottom:6px}
 & #stage #headline{padding-block:10px;font-size:clamp(22px,3vw,44px)}
 & main section.output{padding-top:12px;gap:14px}
 & #appearanceFields{padding-bottom:10px}
 &[data-design=resonance] #stage:not([hidden]){grid-template-rows:66px var(--hero);padding-bottom:0}
 &[data-design=resonance] #stage #signal{top:66px}
 &:is([data-design=waterfall],[data-design=contour]) #stage:not([hidden]){height:clamp(190px,32svh,390px);grid-template-rows:minmax(0,1fr)}
 &[data-design=waterfall] #stage:not([hidden]){grid-template-columns:minmax(0,1fr) 52px}
 &[data-design=waterfall] #stage:not([hidden]) :is(#skinHost,#headline){grid-area:1/1}
 &[data-design=waterfall] #stage #gainControl{grid-area:1/2}
 &[data-design=phosphor] #stage #skinHost{height:22svh}
 &[data-design=tape] #stage:not([hidden]){max-width:880px}
 &[data-design=native] #stage:not([hidden]){padding:12px}
 @media(max-width:760px){
  &[data-design=tape] #stage .meters{display:none}
  &[data-design=tape] #stage .spools{width:min(100%,300px);justify-self:center}
  &[data-design=glass] #stage:not([hidden]){--hero:230px}
 }
}
@media(max-width:650px) and (max-height:740px){
 html[data-design=kiln][data-view=equalizer][data-skin]{
  & #transport{height:124px;grid-template-rows:48px 46px;grid-template-columns:1fr 1fr;gap:4px;padding:8px}
  & #transport #playingTitle{display:none}
  & #transport #keys{grid-area:1/1/2/-1}
  & #transport #keys button:enabled{height:42px;width:42px}
  & #transport .masterLevel{grid-area:2/1}
  & #transport #outputLink{grid-area:2/2}
  & body{padding-bottom:calc(var(--nav-height) + 132px)}
 }
}

html[data-design] main #podcasts{
 grid-column:1/-1;width:100%;max-width:1180px;margin:0 auto;padding:10px 0 32px;min-width:0;color:var(--ink);text-align:left;
 & [hidden]{display:none!important}
 & :is(.podPrefs,.podTabs,.podModes,.podKeys,.podProgress,form){display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}
 & :is(button,select,input){min-height:42px;width:auto;min-width:0;max-width:100%;padding:7px 12px;font:inherit;color:inherit;background:var(--surface);border:1px solid var(--line);border-radius:7px;margin:0}
 & :is(button:hover,button[aria-pressed=true]){color:var(--accent);border-color:currentColor}
 & .podTabs{gap:0;border-bottom:1px solid var(--line)}
 & .podTabs button{flex:1 1 auto;background:none;border:0;border-radius:0;font-weight:600}
 & .podTabs button[aria-pressed=true]{box-shadow:inset 0 -2px var(--accent)}
 & summary{color:var(--muted);cursor:pointer;padding:9px 0}
 & .podPrefs{font-size:.87em;gap:10px 22px;color:var(--muted)}
 & .podPrefs label{display:flex;width:auto;margin:0;gap:8px;align-items:center;min-height:40px}
 & input[type=checkbox]{appearance:auto;width:18px;height:18px;min-height:18px;accent-color:var(--accent)}
 & input[type=search]{flex:1 1 270px;background:transparent}
 & .podProgress input{flex:1;padding:0;accent-color:var(--accent)}
 & output{font-variant-numeric:tabular-nums}
 & .podList{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:0 28px}
 & .podRow{display:flex;align-items:center;gap:10px;min-width:0;border-bottom:1px solid var(--line)}
 & .podRow button:first-child{display:flex;text-align:left;gap:12px;align-items:center;background:transparent;flex:1;padding:14px 0;border:none;box-shadow:none}
 & .podRow button span:nth-child(2){min-width:0;flex:1}
 & form select{flex:1 1 175px}
 & .podRow a{font-size:.75em;color:var(--muted);max-width:62px}
 & b,& small{display:block;white-space:normal;overflow-wrap:anywhere;line-height:1.35}
 & small{color:var(--muted);margin-top:4px}
 & .podArt{width:46px;height:46px;flex:none;display:grid;place-items:center;font:600 16px monospace;color:var(--accent);background:var(--surface);border-radius:6px;overflow:hidden}
 & img{width:100%;height:100%;object-fit:cover}
 & .trackInfo{display:block;width:auto;overflow:auto;white-space:normal;font-size:1.12em}
 & .trackInfo img{width:62px;height:62px;float:left;margin-right:12px;border-radius:7px}
 & .podKeys button{min-width:44px}
 & .podKeys button:nth-child(2){background:var(--accent);color:var(--page)}
 & .podMsg{overflow-wrap:anywhere;color:var(--accent)}
}
@media(max-width:780px){
 html[data-design][data-skin] header #workspaceNav button[data-page]:enabled{font-size:clamp(8px,2.1vw,12px);padding-inline:0;white-space:normal;overflow-wrap:anywhere}
 html[data-design] main #podcasts{font-size:14px}
 html[data-design] main #podcasts :is(.podModes,.podTabs) button{padding-inline:7px}
 html[data-design][data-view] main #podcasts .podTabs{display:grid;grid-template-columns:repeat(6,minmax(0,1fr))}
 html[data-design][data-view] main #podcasts .podTabs button{grid-column:span 2;font-size:12px;padding:3px}
 html[data-design][data-view] main #podcasts .podTabs button:nth-last-child(-n+2){grid-column:span 3}
 html[data-design][data-view] main #podcasts form{display:grid!important;grid-template-columns:minmax(0,1fr) auto}
 html[data-design] main #podcasts form input{grid-column:1/-1;width:100%}
 html[data-design] main #podcasts form select{width:100%}
 html[data-design] main #podcasts .podKeys{justify-content:space-between;gap:3px}
 html[data-design] main #podcasts .podKeys button{padding-inline:7px}
}


html[data-face][data-design=contour][data-skin] #stage{
 & #headline{background:none!important}
 & #skinHost{position:relative;grid-area:1/1/2/3!important;border-radius:0}
 & #skinHost:after{content:'';position:absolute;inset:0;pointer-events:none;
   background:linear-gradient(to left,#150a20a6,transparent clamp(85px,12%,190px)),
     radial-gradient(ellipse 52% 70% at 0 0,#211a36 30%,transparent 100%),
     linear-gradient(#211a36bb,transparent 46%)}
}

html[data-face][data-design=tape][data-skin] #stage{
 & #headline{top:auto;margin:0 3% 0 2%;align-self:center}
 & #gainControl:not([hidden]){align-self:center;padding-block:0}
 & #gainControl input[type=range]{height:auto;min-height:0;flex:none}
 & #stationDirectory:not([hidden]){margin-top:16px}
 @media(min-width:761px){
  & #mechanism:not([hidden]){display:contents}
  & .spools{grid-area:1/1/3/2;align-self:center}
  & .meters{grid-area:1/2/2/4;margin:3% 2% 0;align-self:center}
  & #headline,& #gainControl:not([hidden]){margin-top:16px}
 }
 @media(max-width:760px){
  & #headline,& #gainControl:not([hidden]){margin-top:8px}
 }
}
`;
