import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from test_audio import audio


class PodcastTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.audio=audio.Audio(self.root)
        self.audio.output_pcm=lambda:'plughw:1,0'
        self.pods=self.audio.pods
        self.item=dict(feed='https://example.org/rss',url='https://example.org/1.mp3',
                       id='one',title='Episode',duration=1200)
        self.second=dict(self.item,id='two',url='https://example.org/2.mp3')
        process=Mock()
        process.poll.return_value=None
        self.process=process
        for mock in (patch.object(audio.subprocess,'Popen',return_value=process),
                     patch.object(audio.threading,'Thread')):
            mock.start()
            self.addCleanup(mock.stop)

    def send(self,op,**kwargs):
        self.pods.control(self.audio,dict(op=op,**kwargs))

    def test_feed_and_follow(self):
        data=b"""<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
        <title>Radio</title><language>pl-PL</language><item><title>A</title>
        <itunes:duration>1:02:03</itunes:duration><enclosure type="audio/mpeg"
        url="https://example.org/a.mp3" length="12345678"/></item></channel></rss>"""
        with patch.object(audio,'podcast_fetch',return_value=data):
            feed=self.pods.browse(dict(feed=self.item['feed']))
        self.assertEqual(feed['show']['language'],'pl')
        self.assertEqual(feed['episodes'][0]['duration'],3723)
        self.send('follow',item=feed['show'])
        self.send('community',item=feed['show'])
        self.assertIn(self.item['feed'],audio.Podcasts(self.root).db['follows'])
        self.assertIn(self.item['feed'],audio.Podcasts(self.root).db['community'])

    def test_seek_pause_speed_resume(self):
        self.send('play',item=self.item)
        self.send('seek',value=30)
        self.send('speed',value=1.5)
        self.audio.monitor.frames=480000
        self.send('toggle')
        self.assertIsNone(self.audio.kind)
        self.assertEqual(audio.Podcasts(self.root).db['history']['one']['position'],45)
        self.send('toggle')
        self.assertEqual(self.pods.position(self.audio),45)
        self.send('timer',value=15)
        self.pods.deadline=1
        self.audio.tick()
        self.assertIsNone(self.pods.current)

    def test_chime_resumes(self):
        self.send('play',item=self.item)
        self.audio.monitor.frames=96000
        self.audio.settings['start']=next(iter(audio.MELODIES))
        self.audio.chime('start')
        self.assertEqual(self.audio.kind,'chime')
        self.process.poll.return_value=0
        self.process.returncode=0
        self.audio.tick()
        self.process.poll.return_value=None
        self.audio.tick()
        self.assertEqual(self.audio.kind,'podcast')
        self.assertEqual(self.pods.position(self.audio),2)

    def test_paused_stays_paused_after_chime(self):
        self.send('play',item=self.item)
        self.send('toggle')
        self.audio.settings['start']=next(iter(audio.MELODIES))
        self.audio.chime('start')
        self.process.poll.return_value=0
        self.process.returncode=0
        self.audio.tick()
        self.audio.tick()
        self.assertIsNone(self.audio.kind)
        self.assertEqual(self.pods.current,self.item)

    def test_queue_and_autoplay(self):
        for auto in (False,True):
            self.send('auto',value=auto)
            self.send('play',item=self.item,following=[self.second])
            if not auto:
                self.send('enqueue',item=self.second)
            self.process.poll.return_value=0
            self.process.returncode=0
            self.audio.monitor.frames=48000*1200
            self.pods.tick(self.audio)
            self.assertEqual(self.pods.current['id'],'two')
            self.assertNotIn('one',self.pods.db['history'])
            self.process.poll.return_value=None

    def test_output_change_and_print_end(self):
        self.send('play',item=self.item)
        self.audio.monitor.frames=144000
        self.audio.select_output('00:11:22:33:44:55')
        self.assertEqual(self.pods.position(self.audio),3)
        self.assertEqual(self.audio.kind,'podcast')
        self.send('finish',value=True)
        self.audio.settings['complete']='off'
        self.audio.printer_event('complete')
        self.assertIsNone(self.pods.current)
        self.assertIsNone(self.audio.kind)

    def test_estimate(self):
        with patch.object(audio.urllib.request,'urlopen',return_value=io.BytesIO(
                b'{"result":{"status":{"print_stats":{"state":"printing","print_duration":200},"virtual_sdcard":{"progress":0.25},"webhooks":{"state":"ready"}}}}')):
            audio.moonraker_state(None,self.pods)
        self.assertEqual(self.pods.remaining,600)
