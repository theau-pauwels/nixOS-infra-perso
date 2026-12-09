import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('refresh', pathlib.Path(__file__).with_name('refresh-imports.py'))
refresh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refresh)

class ImportRefreshTest(unittest.TestCase):
    def test_wait_for_committed_object_and_retry_missing_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = pathlib.Path(temporary)
            settings = folder / 'settings.json'
            settings.write_text(json.dumps({
                'jellyfin': {'apiKey': 'EXAMPLE_TOKEN'},
                'radarr': [{'apiKey': 'EXAMPLE_TOKEN'}],
                'sonarr': [{'apiKey': 'EXAMPLE_TOKEN'}]}))
            statefile = folder / 'imports.json'
            statefile.write_text(json.dumps({'last': {'radarr': 100, 'sonarr': 100}, 'pending': {}}))
            posted = []
            visible = {'shows'}
            def api(base, path, key, header, value=None):
                if '/history?' in path:
                    kind = 'movies' if '7878' in base else 'shows'
                    return {'records': [
                        {'id': 101, 'eventType': 'downloadFolderImported',
                         'data': {'importedPath': f'/srv/wd40/jellyfin-{kind}/Example/a.mkv'}},
                        {'id': 100, 'eventType': 'grabbed'}]}
                if path.startswith('/Environment/'):
                    kind = 'movies' if 'movies' in path else 'shows'
                    return [{'Path': refresh.ROOT + kind + '/Example/a.mkv'}] if kind in visible else []
                self.assertEqual(path, '/Library/Media/Updated')
                posted.append(value)
            def run(now):
                with patch.object(refresh, 'api', side_effect=api), patch.object(refresh.time, 'time', return_value=now):
                    refresh.main(str(settings), str(folder))
                return json.loads(statefile.read_text())
            self.assertEqual(len(run(1000)['pending']), 2)
            self.assertEqual(posted, [])  # Upload grace period, even if an object is already visible.
            self.assertEqual(len(run(1700)['pending']), 1)
            self.assertEqual(len(posted), 1)
            self.assertIn('/shows/', posted[0]['Updates'][0]['Path'])
            visible.add('movies')
            self.assertEqual(len(run(1800)['pending']), 0)
            self.assertEqual(len(posted), 2)
            run(1900)
            self.assertEqual(len(posted), 2)  # Checkpoint prevents repeated notifications.

    def test_reject_outside_roots(self):
        for path in ['/etc/passwd', '/srv/wd40/jellyfin-movies/../secret']:
            with self.assertRaises(ValueError):
                refresh.target_path('movies', path)

if __name__ == '__main__':
    unittest.main()
