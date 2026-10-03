import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tv_stations import load_tv_stations, software_blend_ids, vlc_arguments


class TvStationsTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tv.m3u'
            path.write_text(text, encoding='utf-8')
            return load_tv_stations(path)

    def test_order_names_and_original_urls(self):
        names = ['RTL', 'MDR Sachsen HD', 'ZDF HD', 'arte HD', 'SWR RP HD',
                 'Das Erste HD', 'SAT.1', 'ZDF SD', '....']
        text = '\ufeff#EXTM3U\n' + ''.join(
            f'#EXTINF:0,{name}\n#EXTVLCOPT:network-caching=1000\n'
            f'rtsp://192.168.42.1:554/?freq={index}&pids=0,16,17\n'
            for index, name in enumerate(names))
        records = self.load(text)
        self.assertEqual([r['name'] for r in records[:6]],
                         ['Das Erste', 'ZDF', 'SWR RP', 'arte', 'RTL', 'SAT.1'])
        self.assertEqual(records[6]['name'], 'MDR Sachsen')
        self.assertEqual(records[7]['name'], '....')
        self.assertEqual(len(records), 8)
        self.assertEqual(records[0]['audio_url'], 'rtsp://192.168.42.1:554/?freq=5&pids=0,16,17')
        self.assertEqual(records[0]['original_name'], 'Das Erste HD')
        self.assertEqual(records[0]['logo_file'], 'logos/tv/das_erste.png')
        self.assertEqual(records, self.load(text))

    def test_invalid_entries_and_comments(self):
        records = self.load('#EXTM3U\nrtsp://host/orphan\n#EXTINF:0,Bad\n'
                            'https://host/file\n#EXTINF:0,Das Erste HD\n#comment\nrtsp://host/tv\n')
        self.assertEqual([r['name'] for r in records], ['Das Erste'])

    def test_hd_inside_name(self):
        records = self.load('#EXTINF:0,WDR HD Köln\nrtsp://host/tv\n')
        self.assertEqual(records[0]['name'], 'WDR Köln')
        self.assertEqual(records[0]['original_name'], 'WDR HD Köln')

    def test_hd_replaces_explicit_and_unmarked_sd_only_for_same_channel(self):
        names = ['ZDF SD', 'QVC', 'WDR Köln', 'RTL', 'Regional SD',
                 'QVC HD', 'ZDF HD', 'WDR HD Köln', 'WDR Bonn']
        text = ''.join(f'#EXTINF:0,{name}\nrtsp://host/{i}\n'
                       for i, name in enumerate(names))
        records = self.load(text)
        originals = {r['original_name'] for r in records}
        self.assertEqual(originals, {'RTL', 'Regional SD', 'QVC', 'ZDF HD',
                                     'WDR HD Köln', 'WDR Bonn'})
        self.assertEqual(next(r['audio_url'] for r in records if r['name'] == 'QVC'),
                         'rtsp://host/1')

    def test_private_hd_is_excluded_even_without_sd(self):
        names = ['RTL HD', 'RTL SD', 'SAT.1 HD', 'SAT.1', 'DF1 HD',
                 'ZDF SD', 'ZDF HD', 'arte HD', 'SWR RP HD', 'hr-fernsehen HD',
                 'SR Fernsehen HD', 'ARD alpha HD', 'KiKA HD', 'ONE HD']
        records = self.load(''.join(f'#EXTINF:0,{name}\nrtsp://host/{i}\n'
                                    for i, name in enumerate(names)))
        originals = {r['original_name'] for r in records}
        self.assertNotIn('RTL HD', originals)
        self.assertNotIn('SAT.1 HD', originals)
        self.assertNotIn('DF1 HD', originals)
        self.assertNotIn('ZDF SD', originals)
        self.assertIn('RTL SD', originals)
        self.assertIn('SAT.1', originals)
        for name in names[6:]:
            self.assertIn(name, originals)
        self.assertEqual(next(r['audio_url'] for r in records
                              if r['original_name'] == 'RTL SD'), 'rtsp://host/1')
        self.assertEqual([r['original_name'] for r in records[:5]],
                         ['ZDF HD', 'SWR RP HD', 'arte HD', 'RTL SD', 'SAT.1'])

    def test_public_sd_remains_without_hd(self):
        records = self.load('#EXTINF:0,ZDF SD\nrtsp://host/sd\n')
        self.assertEqual(records[0]['audio_url'], 'rtsp://host/sd')

    def test_software_profile_not_inferred_from_name(self):
        names = ['RTL', 'RTL SD', 'SAT.1', 'SAT.1 SD', 'ProSieben', 'ZDF HD', 'Das Erste HD']
        records = self.load(''.join(f'#EXTINF:0,{name}\nrtsp://host/{i}\n'
                                    for i, name in enumerate(names)))
        enabled = {r['original_name'] for r in records if r['software_blend']}
        self.assertEqual(enabled, set())

    def test_probe_profiles_are_bound_to_url_and_format(self):
        video = {'codec_name': 'h264', 'width': 720, 'height': 576,
                 'field_order': 'tt', 'avg_frame_rate': '25/1'}
        with tempfile.TemporaryDirectory() as directory:
            playlist = Path(directory) / 'tv.m3u'
            probe = Path(directory) / 'probe.json'
            playlist.write_text('#EXTINF:0,ProSieben\nrtsp://host/sd\n')
            station_id = 'tv-' + hashlib.sha256(b'rtsp://host/sd').hexdigest()[:20]
            probe.write_text(json.dumps({'stations': {station_id: {'video': [video]}}}))
            self.assertTrue(load_tv_stations(playlist, probe)[0]['software_blend'])
            playlist.write_text('#EXTINF:0,ProSieben\nrtsp://host/changed\n')
            self.assertFalse(load_tv_stations(playlist, probe)[0]['software_blend'])
            for invalid in ({**video, 'height': 1080}, {**video, 'codec_name': 'mpeg2video'},
                            {**video, 'field_order': 'progressive'}, None):
                probe.write_text(json.dumps({'stations': {station_id: {'video': [invalid]}}}))
                self.assertEqual(software_blend_ids(probe), set())

    def test_invalid_or_missing_probe_keeps_default_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            probe = Path(directory) / 'probe.json'
            self.assertEqual(software_blend_ids(probe), set())
            for document in ('broken', '[]', '{"stations": []}', '{"stations": {"x": null}}'):
                probe.write_text(document)
                self.assertEqual(software_blend_ids(probe), set())

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                load_tv_stations(Path(directory) / 'missing.m3u')

    def test_vlc_arguments(self):
        args = vlc_arguments('rtsp://host:554/?freq=386&pids=0,16')
        self.assertEqual(args[-1], 'satip://host:554/?freq=386&pids=0,16')
        self.assertIn('--fbdev=/dev/fb0', args)
        self.assertIn('--no-fb-tty', args)
        self.assertIn('--aout=pulse', args)
        self.assertIn('--no-spdif', args)
        self.assertIn('--deinterlace=0', args)
        with self.assertRaises(ValueError):
            vlc_arguments('https://host/tv')


if __name__ == '__main__':
    unittest.main()
