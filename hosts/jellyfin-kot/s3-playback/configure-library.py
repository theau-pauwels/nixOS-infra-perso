#!/usr/bin/env python3
"""Run as root on the VPS; use the existing Seerr credential without exporting it."""
import json
import pathlib
import sys
import urllib.request

BASE = 'http://10.8.0.21:8096'
settings = json.load(open('/var/lib/seerr/settings.json'))
key = settings['jellyfin']['apiKey']

def api(path, method='GET', value=None):
    data = None if value is None else json.dumps(value).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={'X-Emby-Token': key, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as response:
        raw = response.read()
        return json.loads(raw) if raw else None

state = pathlib.Path('/var/lib/jellyfin-playback-tuning')
state.mkdir(mode=0o700, exist_ok=True)
state.chmod(0o700)
backup = state / 'library-before.json'
if sys.argv[1:] == ['--rollback']:
    old = json.loads(backup.read_text())
    api('/ScheduledTasks/' + old['task']['Id'] + '/Triggers', 'POST', old['task']['Triggers'])
    for lib in old['libraries']:
        api('/Library/VirtualFolders/LibraryOptions', 'POST',
            {'Id': lib['ItemId'], 'LibraryOptions': lib['LibraryOptions']})
    print('Original library options and schedule restored; no service restart.')
    sys.exit()
libs = api('/Library/VirtualFolders')
task = next(t for t in api('/ScheduledTasks') if t['Key'] == 'RefreshLibrary')
if not backup.exists():
    with backup.open('x') as out:
        json.dump({'libraries': libs, 'task': task}, out)
    backup.chmod(0o600)
api('/ScheduledTasks/' + task['Id'] + '/Triggers', 'POST',
    [{'Type': 'DailyTrigger', 'TimeOfDayTicks': 144000000000}])
for lib in libs:
    if lib.get('CollectionType') not in ('movies', 'tvshows'):
        continue
    options = lib['LibraryOptions']
    for field in ('SaveLocalMetadata', 'EnableRealtimeMonitor', 'EnableLUFSScan',
                  'EnableChapterImageExtraction', 'ExtractChapterImagesDuringLibraryScan',
                  'EnableTrickplayImageExtraction', 'ExtractTrickplayImagesDuringLibraryScan',
                  'SaveSubtitlesWithMedia'):
        options[field] = False
    options['MetadataSavers'] = [s for s in options.get('MetadataSavers', []) if s != 'Nfo']
    for item in options.get('TypeOptions', []):
        item['ImageFetchers'] = [s for s in item.get('ImageFetchers', [])
                                 if s not in ('Embedded Image Extractor', 'Screen Grabber')]
    api('/Library/VirtualFolders/LibraryOptions', 'POST',
        {'Id': lib['ItemId'], 'LibraryOptions': options})
if task['State'] == 'Running':
    api('/ScheduledTasks/Running/' + task['Id'], 'DELETE')
print('Daily scan at 04:00 server local time; media analysis reduced; metadata stays local.')
for s in api('/Sessions'):
    if s.get('NowPlayingItem'):
        print('Playback', s['Id'], 'position', s.get('PlayState', {}).get('PositionTicks'),
              'paused', s.get('PlayState', {}).get('IsPaused'))
