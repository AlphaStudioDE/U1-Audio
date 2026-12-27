"""Run directly with Python, Playwright and Edge to verify the packaged panel."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import runpy

from playwright.sync_api import sync_playwright
from build_service import service_bytes


def verify(tmp):
    source = Path(__file__).resolve().parent
    service = tmp / 'standalone.py'
    service.write_bytes(service_bytes(source))
    app = runpy.run_path(str(service))
    audio = app['Audio'](tmp / 'settings')
    # Never open a real microphone or query a printer in a browser test.
    runtime = app['Audio'].snapshot.__globals__
    runtime['usb_endpoints'] = lambda direction: [dict(
        name='USB microphone', id='a'*64, port_id='b'*64, port='1', device=0, pcm='test-input'
    )] if direction == 'c' else []
    runtime['fan_conditions'] = lambda: {'fan_generic cavity_fan': [.45, 1540]}
    runtime['check_microphone'] = lambda device, analysis: dict(
        level=-34 if audio.fan_check.reference else -37, bands=[-48,-43,-39,-44,-51,-60])
    audio.pods.browse=lambda cmd: [dict(title='Przystanek Nauka',artist='Test',feed='https://example.org/rss')]
    heard = []
    audio.play = lambda kind, source, volume: setattr(audio, 'kind', kind) or True
    audio.chime = lambda event: heard.append(event) or True
    audio.bluetooth.pcm = lambda: 'test-output'
    audio.select_output('00:11:22:33:44:55', 'Test Bluetooth')
    class QuietHandler(app['Handler']):
        def log_message(self, *args):
            pass
    server = app['ThreadingHTTPServer'](('127.0.0.1', 0), QuietHandler)
    server.audio = audio
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', args=['--use-angle=swiftshader','--enable-unsafe-swiftshader'])
            page = browser.new_page(viewport={'width':1050,'height':780})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('!!state')
            assert page.input_value('#design') == 'pulse'
            page.evaluate("localStorage.setItem('u1-audio-skin','circuit')")
            page.reload()
            page.wait_for_selector('[data-page="podcast"]')
            assert page.input_value('#design')=='pulse'
            assert page.evaluate("localStorage.getItem('u1-audio-skin')")=='pulse'
            assert not page.locator('#skinHost iframe').count()
            page.click('[data-page="devices"]')
            page.check('#quietMode')
            page.wait_for_function('state.quiet_mode && state.volume===5 && state.radio_volume===5')
            page.evaluate("localStorage.setItem('podLocale','obsolete value')")
            page.reload()
            page.wait_for_function('state?.quiet_mode && document.getElementById("quietMode").checked')
            assert page.input_value('#podcasts form select') == 'auto'
            assert page.evaluate('document.getElementById("volume").max') == '5'
            page.click('[data-page="devices"]')
            page.click('[data-page="alerts"]')
            page.wait_for_function("document.getElementById('volume').dataset.setting==='volume'")
            page.evaluate("""()=>{
              const slider=document.getElementById('volume');
              slider.value=3;
              slider.dispatchEvent(new Event('input'));
              render(state);
              if(slider.value!=='3')throw Error('poll interrupted volume edit');
              slider.dispatchEvent(new Event('change'));
            }""")
            page.wait_for_function('state.volume===3 && state.radio_volume===5')
            assert page.input_value('#reminder') == page.input_value('#cooled') == 'off'
            assert not page.is_visible('#bedPlan')
            page.select_option('#reminder','call')
            page.select_option('#cooled','drops')
            page.select_option('#bed_threshold','40')
            page.wait_for_function("state.bed_threshold===40 && state.reminder==='call' && state.cooled==='drops'")
            for key in ('reminder','cooled'):
                page.click(f'[data-event="{key}"] button')
            page.evaluate("()=>requests")
            assert heard == ['reminder','cooled'],heard
            heard.clear()
            page.click('[data-page="devices"]')
            page.click('#fanTest summary')
            page.click('#fanMeasure')
            page.wait_for_selector('#fanPlot .fanBands')
            page.click('#fanMeasure')
            page.wait_for_selector('#fanPlot strong')
            assert '+3.0 dB' in page.inner_text('#fanPlot')
            assert page.locator('#fanPlot i').count()==12
            page.uncheck('#quietMode')
            page.wait_for_function('!state.quiet_mode && state.volume===55 && state.radio_volume===35')
            page.set_viewport_size({'width':320,'height':750})
            for code in page.locator('#language option').evaluate_all('(opts)=>opts.map(o=>o.value)'):
                page.select_option('#language',code)
                assert page.evaluate("""code=>{
                    const labels=panelLabels[code]||panelLabels[code.split('-')[0]];
                    if(!labels)return false;
                    return Object.entries({podcasts:41,genres:11,effects:13,presets:11,workshop:20}).every(([k,n])=>{
                      const terms=labels[k].split('|');
                      return terms.length===n && terms.every(s=>s.trim());
                    });
                }""",code),code
                assert page.locator('#quietRow span').inner_text().strip(),code
                for view in ('podcast','equalizer','alerts','devices'):
                    page.evaluate("v=>document.querySelector('[data-page='+v+']').click()",view)
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),(code,view)
                assert page.evaluate("""() => {
                    const words=(panelLabels[language]||panelLabels[language.split('-')[0]]).workshop.split('|');
                    return el('fanMeasure').textContent===words[6] && el('reminder').getAttribute('aria-label')===words[0]
                        && el('cooled').selectedOptions[0].textContent===words[18] && el('pauseClock')!==null;
                }"""),code
            page.once('dialog',lambda dialog: dialog.accept())
            page.click('#fanForget')
            page.wait_for_function("state.fan_reference===null && document.getElementById('fanPlot').hidden")
            page.click('#fanTest summary')
            page.select_option('#language','en-GB')
            page.set_viewport_size({'width':1050,'height':780})
            for design in ('analog','mix','tape','phosphor','night','kiln','contour','waterfall','classic','glass','resonance','pulse'):
                page.click('[data-page="devices"]')
                page.select_option('#design',design)
                assert page.locator('#quietMode').is_visible(),design
                for view in ('alerts','equalizer','devices','spotify','youtube','podcast','radio'):
                    page.click(f'[data-page="{view}"]')
                    if view=='podcast':
                        page.wait_for_selector('#podcasts .podRow')
                        assert page.is_visible('#podcasts form select')
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), (design,view)
                assert page.locator('#transport').is_visible()
                assert not page.is_visible('.radioCard')
                assert page.is_visible('#radioTabs') and page.is_visible('#rollStations')
                assert page.is_visible('[data-page="devices"] svg')
                assert 1 <= page.locator('#stationDirectory .stationRow').count() <= 5
                if design == 'analog':
                    page.wait_for_function("!document.querySelector('#rollStations').disabled", timeout=20000)
                    presets = page.locator('#presets [data-number]')
                    names = presets.locator(':scope > span').all_text_contents()
                    assert names == page.locator('#station option').all_text_contents()
                    presets.last.click()
                    assert presets.locator(':scope > span').all_text_contents() == names
                    page.wait_for_function("document.querySelector('#presets .presetSlot:last-child [data-number]').getAttribute('aria-pressed')==='true'", timeout=5000)
                    presets.first.click()
            page.click('[data-page="devices"]')
            page.select_option('#design','classic')
            page.reload()
            page.wait_for_selector('#workspaceNav')
            assert page.input_value('#design') == 'classic'
            views = dict(radio='#radioTabs', spotify='#spotifyDeck', youtube='#youtubeDeck',
                         alerts='#events', devices='#audio_in')
            for width in (320,390,1280):
                page.set_viewport_size({'width':width,'height':820})
                for view in views:
                    page.click(f'[data-page="{view}"]')
                    assert [key for key, selector in views.items() if page.is_visible(selector)] == [view]
                    assert page.is_visible('#libraryList') is False
                    assert page.is_visible('#importSounds') == (view=='alerts')
                    assert page.is_visible('#transport')
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.set_viewport_size({'width':1050,'height':780})
            # The receiver and visualizer must stay put while browsing other sources.
            for design in ('classic','tape','mix','night','phosphor','waterfall','contour','pulse','analog','kiln','glass','resonance'):
                page.click('[data-page="devices"]')
                page.select_option('#design', design)
                for width in (320, 390, 920, 1360):
                    page.set_viewport_size({'width':width,'height':820})
                    overflow=page.evaluate("""() => ['radio','spotify','youtube','podcast','alerts','equalizer','devices'].filter(view=>{
                      document.querySelector('button[data-page='+view+']').click();
                      return document.documentElement.scrollWidth>innerWidth;
                    })""")
                    assert not overflow,(design,width,overflow)
                    frames = page.evaluate('''() => ['radio','spotify','youtube','podcast','alerts','radio'].map(view=>{
                      document.querySelector('button[data-page='+view+']').click();
                      return ['#stage','.nativeScope','#mechanism','#signal','#skinHost'].flatMap(selector=>{
                        const r=document.querySelector(selector).getBoundingClientRect();
                        return [r.top,r.width,r.height].map(Math.round);
                      });
                    })''')
                    assert all(frame == frames[0] for frame in frames), (design,width,frames)
                    toolbar = page.evaluate('''() => ['randomTab','favorites','countries','randomTab'].map(id=>{
                      document.getElementById(id).click();
                      return ['search','query','favorites','randomTab','countries'].flatMap(key=>{
                        const r=document.getElementById(key).getBoundingClientRect();
                        return [r.left,r.top,r.width,r.height].map(Math.round);
                      });
                    })''')
                    assert all(row == toolbar[0] for row in toolbar), (design,width,toolbar)
            page.set_viewport_size({'width':1050,'height':780})
            # Exercise the original spatial renderer and its shared controls separately.
            page.goto(f'http://127.0.0.1:{server.server_port}/#skin=shortwave')
            page.reload()
            page.select_option('#skin','native')
            page.wait_for_selector('#routeToggle')
            page.wait_for_function('!!state')
            assert page.input_value('#skin') == 'native'
            device_toggle = page.locator('#routeToggle')
            device_toggle.click()
            assert device_toggle.get_attribute('aria-expanded') == 'true'
            assert all(page.locator('#' + key).is_visible() for key in ('audio_in', 'audio_out'))
            device_toggle.press('Enter')
            assert not page.locator('#routeFields').is_visible()
            page.locator('.sourceLinks [data-jump=youtubeDeck]').click()
            assert page.locator('#youtubeDeck h2').evaluate('node => node === document.activeElement')
            page.route('**/sounds', lambda route: route.fulfill(json=[dict(id='clip', name='Tone <B>.mp3')]))
            page.evaluate('refreshSounds()')
            assert page.locator('#libraryList li').all_text_contents() == ['Tone <B>.mp3']
            assert page.locator('#libraryCount').inner_text() == '1'
            page.unroute('**/sounds')
            page.evaluate('refreshSounds()')
            # A tone on just one channel must land on the correct frequency band.
            measurement = page.evaluate("""() => {
              const samples = new Int16Array(2048 * 2);
              for(let i=0;i<2048;i++) samples[2*i]=Math.round(8192*Math.sin(2*Math.PI*3000*i/48000));
              const frame=AudioMeter.analyse(samples.buffer);
              const peak=frame.bands.indexOf(Math.max(...frame.bands));
              return [32*500**(peak/122), ...frame.rms, AudioMeter.analyse(new ArrayBuffer(8192)).level];
            }""")
            assert abs(measurement[0]-3000)<120 and .17<measurement[1]<.18
            assert measurement[2:] == [0,0]

            def music_results(route):
                query = route.request.post_data_json
                if query.get('action') == 'music_query' and query.get('mode') == 'search':
                    route.fulfill(json=[dict(title='LongTitle' * 24, artist='Artist ' * 14,
                                             link='https://music.youtube.com/watch?v=dQw4w9WgXcQ')])
                else:
                    route.continue_()
            page.route('**/command', music_results)
            page.locator('#youtubeDeck input[type=search]').fill('Long title')
            page.locator('#youtubeDeck .deckSearch button').click()
            page.locator('#youtubeDeck .deckRow').wait_for()
            for width in (320, 390, 768, 960, 1280, 1920):
                page.set_viewport_size({'width':width,'height':850})
                boxes = [page.locator(key).bounding_box() for key in ('#spotifyDeck','#youtubeDeck')]
                left, right = boxes
                if width >= 960:
                    assert abs(left['y']-right['y']) < 1 and right['x'] >= left['x']+left['width'], width
                    for a,b in (('.radioCard','.eventsCard'),('.catalogCard','.libraryCard'),
                                ('#spotifyDeck','#youtubeDeck'),('#spotifyDeck .deckBrowse','#youtubeDeck .deckBrowse')):
                        pair=[page.locator(key).bounding_box() for key in (a,b)]
                        assert all(abs(pair[0][prop]-pair[1][prop])<1 for prop in ('y','height')), (width,a,b)
                else:
                    assert right['y'] >= left['y']+left['height'], width
                assert page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth &&
                    [...document.querySelectorAll('.deck,.deckRow,.deckSearch')].every(
                        el => el.scrollWidth <= el.clientWidth + 1)"""), width
            page.unroute('**/command', music_results)
            initial = page.locator('#skin option').evaluate_all('(opts)=>opts.map(o=>o.value)')
            assert len(initial) == 12 and 'waterfall' in initial
            # Compare actual rendered meters against silence with camera motion disabled.
            import math
            import struct
            tone = b''.join(struct.pack('<hh', round(15000*math.sin(2*math.pi*3000*i/48000)),0)
                            for i in range(2048))
            signal = False
            def pcm(route):
                route.fulfill(status=200 if signal else 204,body=tone if signal else b'')
            page.route('**/monitor.pcm', pcm)
            page.emulate_media(reduced_motion='reduce')
            page.set_viewport_size({'width':1100,'height':800})
            for skin in initial:
                signal = False
                page.select_option('#skin', skin)
                meter = page.locator('.nativeMeter' if skin=='native' else '#skinHost')
                meter.scroll_into_view_if_needed()
                page.wait_for_function('AudioMeter.frame.level===0')
                page.wait_for_timeout(600)
                silent = meter.screenshot()
                signal = True
                page.wait_for_function('AudioMeter.frame.level>0.1')
                page.wait_for_timeout(350)
                assert silent != meter.screenshot(), (skin, 'no visible response to tone')
                if skin == 'native':
                    # Check the light tip of the plotted 3 kHz peak on the logarithmic x axis.
                    scope = page.locator('#nativeSpectrum')
                    peak_position = scope.evaluate("""canvas => {
                      const {width:w, height:h} = canvas;
                      const data = canvas.getContext('2d').getImageData(0,0,w,h).data;
                      for (let i=0; i<data.length; i+=4) {
                        if(data[i]>210 && data[i+3]>180) return ((i/4)%w)/w;
                      }
                      return -1;
                    }""")
                    assert abs(peak_position-math.log(3000/32,500)) < .035, peak_position
                    signal = False
                    page.wait_for_function("""() => {
                      const canvas=document.querySelector('#nativeSpectrum');
                      const data=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
                      return AudioMeter.frame.level===0 && !data.some((v,i)=>i%4===3 && v);
                    }""")
            page.unroute('**/monitor.pcm', pcm)
            page.emulate_media(reduced_motion='no-preference')
            for skin in initial[1:]:
                page.select_option('#skin', skin)
                if skin == 'layers':
                    for width in (320,390,1100):
                        page.set_viewport_size({'width':width,'height':750})
                        for index,key in enumerate(('#query','#importSounds','#openBluetooth')):
                            page.locator('.layerEnter').nth(index).click()
                            plane=page.locator('.layerPlane.entered')
                            assert plane.locator(key).is_visible()
                            assert not page.locator('main').is_visible()
                            if index==0:
                                plane.locator('#query').fill('Jazz')
                                assert plane.locator('#playerToggle').count()==1
                            if index==1:
                                plane.locator('#start').select_option('alarm')
                                page.wait_for_function("state.start==='alarm'")
                            if index==2:
                                plane.locator('#openBluetooth').click()
                                assert page.locator('#skinHost #bluetoothDialog').is_visible()
                                page.click('#closeBluetooth')
                            plane.locator('.layerTools button').click()
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    page.locator('.layerEnter').first.click()
                    continue
                frame = page.frame_locator('iframe')
                frame.locator('canvas').first.wait_for()
                if skin in ('studio','circuit'):
                    page.wait_for_function("typeof document.querySelector('iframe').contentWindow.openDevice==='function'")
                    page.locator('#sceneNav button').nth(1).click()
                    assert page.locator('#sceneDock #start').count() == 1
                else:
                    page.wait_for_function("typeof document.querySelector('iframe').contentWindow.draw==='function'")
            page.select_option('#start','double')
            page.wait_for_function("state.start==='double'")
            page.click('#events button')
            page.wait_for_function('requests.then(()=>true)')
            assert heard == ['start']
            # The Analog preset checks earlier in this run may have left radio on.
            if audio.radio:
                page.click('#playerToggle')
                page.wait_for_function('state.radio===false')
            page.click('#playerToggle')
            page.wait_for_function('state.radio===true')
            page.select_option('#skin','studio')
            page.locator('#skinHost').scroll_into_view_if_needed()
            page.wait_for_function("document.querySelector('iframe').contentWindow.eval('typeof renderer!==\"undefined\" && renderer?.info.render.calls>0')")
            page.locator('#sceneNav button').nth(2).click()
            page.click('#openBluetooth')
            page.click('#usbOutput')
            page.wait_for_function('state.bluetooth_output===null')
            page.click('#closeBluetooth')
            page.reload()
            page.wait_for_function('!!state')
            assert page.input_value('#skin') == 'studio'
            assert audio.radio and audio.settings['start']=='double'
            page.select_option('#skin','native')
            assert not page.locator('iframe').count()
            # A shared skin link must follow a subsequent manual selection on reload.
            page.goto(f'http://127.0.0.1:{server.server_port}/#skin=waterfall')
            page.reload()
            assert page.input_value('#skin') == 'waterfall'
            page.click('[data-page="devices"]')
            page.select_option('#design','classic')
            page.reload()
            assert page.input_value('#design') == 'classic'
            page.goto(f'http://127.0.0.1:{server.server_port}/#skin=circuit')
            page.reload()
            assert page.input_value('#skin') == 'circuit'
            page.set_viewport_size({'width':320,'height':640})
            scene = page.frame_locator('iframe')
            scene.locator('button').first.wait_for()
            for code in page.locator('#language option').evaluate_all('(opts)=>opts.map(o=>o.value)'):
                page.select_option('#language',code)
                page.wait_for_function("""()=>{
                  const tags=Array.from(document.querySelector('iframe').contentDocument.querySelectorAll('button'));
                  return tags.length===3 && tags.every((b,i)=>b.textContent===sceneButtons[i].textContent)
                }""")
                assert scene.locator('button').evaluate_all("""buttons=>{
                  let end=0;
                  return buttons.every(button=>{
                    const box=button.getBoundingClientRect();
                    const fits=box.left>=end && box.right<=button.ownerDocument.documentElement.clientWidth+1;
                    end=box.right;
                    return fits;
                  })
                }"""), code
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), code
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    with TemporaryDirectory() as directory:
        verify(Path(directory))
    print('Packaged panel and all twelve appearances passed.')

