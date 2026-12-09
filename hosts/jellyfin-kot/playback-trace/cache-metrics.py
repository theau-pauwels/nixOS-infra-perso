#!/usr/bin/env python3
"""Local Unix-socket telemetry only: does not issue S3 requests or read media."""
import datetime
import http.client
import json
import logging
import logging.handlers
import re
import pathlib
import socket
import time

class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost', timeout=2)
        self.path = path
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)

def rc(kind, endpoint):
    c = UnixHTTP('/run/jellyfin-s3-reader/jellyfin-' + kind + '.sock')
    try:
        c.request('POST', '/' + endpoint, body=b'{}', headers={'Content-Type': 'application/json'})
        r = c.getresponse()
        if r.status != 200:
            raise RuntimeError('RC returned ' + str(r.status))
        return json.load(r)
    finally:
        c.close()

def metrics(kind):
    start = time.monotonic()
    v = rc(kind, 'vfs/stats')
    c = rc(kind, 'core/stats')
    d = v.get('diskCache', {})
    return {'event': 'cache', 'bucket': kind, 'bytes': c.get('bytes'), 'speed': c.get('speed'),
            'errors': c.get('errors'), 'active_transfers': len(c.get('transferring') or []),
            'cache_bytes': d.get('bytesUsed'), 'cache_files': d.get('files'),
            'cache_errors': d.get('erroredFiles'), 'cache_full': d.get('outOfSpace'),
            'in_use': v.get('inUse'), 'rc_ms': round((time.monotonic()-start)*1000, 3)}

def outputs(seen, root=pathlib.Path('/srv/jellyfin/cache/transcodes')):
    if not root.exists():
        return []
    events = []
    for p in root.iterdir():
        match = re.fullmatch(r'([a-f0-9]{32})(-?[0-9]*)\.(mp4|ts|m3u8)', p.name)
        if not match:
            continue
        role = 'playlist' if match[3] == 'm3u8' else ('init' if match[2] == '-1' else 'media')
        key = (match[1], role)
        if key in seen:
            continue
        try:
            stat = p.stat()
        except FileNotFoundError:
            continue
        if stat.st_size <= 0:
            continue
        seen.add(key)
        events.append({'event':'first_hls_observed','stream':match[1],'role':role,
                       'file_mtime_ns':stat.st_mtime_ns,'bytes':stat.st_size})
    return events

def main():
    logger = logging.getLogger('cache-metrics')
    logger.setLevel(logging.INFO)
    handler = logging.handlers.RotatingFileHandler('/var/log/jellyfin-playback/cache.jsonl',
                                                   maxBytes=10000000, backupCount=3)
    logger.addHandler(handler)
    seen = set()
    while True:
        for event in outputs(seen):
            event['ts'] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')
            logger.info(json.dumps(event, separators=(',', ':')))
        if len(seen) > 10000:
            seen.clear()
        for kind in ['movies', 'shows']:
            try:
                sample = metrics(kind)
            except Exception as error:
                sample = {'event': 'cache_unavailable', 'bucket': kind, 'error_type': type(error).__name__}
            sample['ts'] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')
            logger.info(json.dumps(sample, separators=(',', ':')))
        time.sleep(2)

if __name__ == '__main__':
    main()
