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
            assert page.input_value('#skin') == 'native'
            initial = page.locator('#skin option').evaluate_all('(opts)=>opts.map(o=>o.value)')
            assert len(initial) == 12 and 'waterfall' in initial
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
                frame.locator('canvas').wait_for()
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
            page.select_option('#skin','circuit')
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

