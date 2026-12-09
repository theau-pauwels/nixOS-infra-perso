#!/usr/bin/env python3
"""VPS timer: refresh only imports actually visible on Jellyfin's S3 mounts."""
import json
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = 'http://10.8.0.21:8096'
ROOT = '/srv/nas/jellyfin/_NEED-REWORK/'

def target_path(kind, imported):
    prefix = '/srv/wd40/jellyfin-' + kind + '/'
    if not imported.startswith(prefix):
        raise ValueError('Unexpected import root')
    relative = pathlib.PurePosixPath(imported[len(prefix):])
    if '..' in relative.parts or relative.is_absolute() or not relative.name:
        raise ValueError('Invalid import path')
    return ROOT + kind + '/' + str(relative)

def api(base, path, key, header, value=None):
    data = None if value is None else json.dumps(value).encode()
    req = urllib.request.Request(base + path, data=data,
                                 headers={header: key, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as response:
        raw = response.read()
        return json.loads(raw) if raw else None

def main(settings_path='/var/lib/seerr/settings.json', folder_path='/var/lib/jellyfin-playback-tuning'):
    with open(settings_path) as source:
        settings = json.load(source)
    key = settings['jellyfin']['apiKey']
    folder = pathlib.Path(folder_path)
    folder.mkdir(mode=0o700, exist_ok=True)
    statefile = folder / 'imports.json'
    state = json.loads(statefile.read_text()) if statefile.exists() else {'last': {}, 'pending': {}}
    for name, kind, port in [('radarr', 'movies', 7878), ('sonarr', 'shows', 8989)]:
        cfg = next(x for x in settings[name] if x.get('isDefault', True))
        base = f'http://127.0.0.1:{port}'
        cursor = state['last'].get(name)
        fresh = []
        high = cursor or 0
        for page in range(1, 101):
            history = api(base, f'/api/v3/history?page={page}&pageSize=100&sortKey=date&sortDirection=descending',
                          cfg['apiKey'], 'X-Api-Key')['records']
            if not history:
                break
            high = max(high, max(x['id'] for x in history))
            if cursor is None:
                break  # Establish a baseline; the nightly scan handles older imports.
            fresh.extend(x for x in history if x['id'] > cursor)
            if min(x['id'] for x in history) <= cursor:
                break
        else:
            raise RuntimeError('History gap exceeds 10000 entries; checkpoint preserved')
        for event in fresh:
            if event['eventType'] != 'downloadFolderImported':
                continue
            path = target_path(kind, event['data']['importedPath'])
            state['pending'][path] = {'queued': time.time()}
        state['last'][name] = high
    # An Arr import can complete locally before the multipart upload reaches S3.
    # Directory API reads use the rate-limited Jellyfin reader, never a new S3 client.
    listings = {}
    notified = 0
    for path, pending in list(state['pending'].items()):
        if time.time() - pending['queued'] < 600:
            continue
        parent = str(pathlib.PurePosixPath(path).parent)
        if parent not in listings:
            query = urllib.parse.urlencode({'path': parent, 'includeFiles': 'true', 'includeDirectories': 'false'})
            try:
                listings[parent] = api(BASE, '/Environment/DirectoryContents?' + query, key, 'X-Emby-Token')
            except urllib.error.HTTPError as error:
                if error.code not in (400, 404):
                    raise
                listings[parent] = []
        if not any(x.get('Path') == path for x in listings[parent]):
            continue
        api(BASE, '/Library/Media/Updated', key, 'X-Emby-Token',
            {'Updates': [{'Path': path, 'UpdateType': 'Created'}]})
        del state['pending'][path]
        notified += 1
    temporary = statefile.with_suffix('.tmp')
    with temporary.open('w') as stream:
        json.dump(state, stream)
    temporary.chmod(0o600)
    temporary.replace(statefile)
    print('Targeted refreshes:', notified, 'awaiting S3 visibility:', len(state['pending']))

if __name__ == '__main__':
    main()
