#!/usr/bin/env python3
"""Loopback-only C411 API relay: a single FIFO worker, shared pacing and 429 backoff.
No API key, query string, response body or cookie is logged or written to state.
"""
import argparse
import concurrent.futures
import email.utils
import hashlib
import http.server
import json
import logging
import math
import pathlib
import queue
import signal
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

LOG = logging.getLogger('c411')

@dataclass
class Result:
    status: int
    headers: dict
    body: bytes

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def retry_after(value, now=None):
    if not value:
        return 0.0
    try:
        return max(0.0, float(int(value.strip())))
    except (ValueError, AttributeError):
        try:
            date = email.utils.parsedate_to_datetime(value)
            return max(0.0, date.timestamp() - (time.time() if now is None else now))
        except (ValueError, TypeError, OverflowError):
            return 0.0

def target_allowed(target):
    if len(target) > 16384 or any(c in target for c in '\r\n'):
        return False
    p = urllib.parse.urlsplit(target)
    return (not p.scheme and not p.netloc and not p.fragment and '%' not in p.path
            and '\\' not in p.path and not any(x in ('.','..') for x in p.path.split('/'))
            and (p.path == '/api' or p.path.startswith('/api/')))

class Relay:
    def __init__(self, config, transport=None):
        self.config = config
        self.origin = config['upstream'].rstrip('/')
        self.interval = float(config['min_interval_seconds'])
        self.state = pathlib.Path(config['state_file'])
        self.lock = threading.Lock()
        self.jobs = queue.Queue(maxsize=config.get('max_pending', 128))
        self.flights = {}
        self.stop = threading.Event()
        self.streak = 0
        self.active = False
        self.last_upstream_status = None
        self.last_rate_headers = {}
        self.next_at = time.monotonic()
        self.counts = {'dispatched': 0, 'rate_limited': 0, 'completed': 0, 'failed': 0}
        if self.state.exists():
            old = json.loads(self.state.read_text())
            self.next_at += max(0, old['next_wall'] - time.time())
            self.streak = int(old.get('streak', 0))
        # Never inherit ambient HTTP_PROXY/HTTPS_PROXY or follow redirects outside the gate.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.transport = transport or self.fetch
        self.worker = threading.Thread(target=self.work, name='c411-fifo', daemon=True)
        self.worker.start()

    def persist(self):
        self.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.state.with_suffix('.tmp')
        with tmp.open('w') as stream:
            json.dump({'next_wall': time.time()+max(0,self.next_at-time.monotonic()), 'streak': self.streak}, stream)
            stream.flush()
            import os
            os.fsync(stream.fileno())
        tmp.chmod(0o600)
        tmp.replace(self.state)

    def fetch(self, target, headers):
        request = urllib.request.Request(self.origin + target,
            headers={'Accept-Encoding':'identity', 'Accept':headers.get('Accept','*/*'),
                     'User-Agent':headers.get('User-Agent','Prowlarr C411 rate limiter')})
        try:
            response = self.opener.open(request, timeout=self.config.get('upstream_timeout_seconds',30))
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = response.read(self.config.get('max_response_bytes',8388608)+1)
            if len(data) > self.config.get('max_response_bytes',8388608):
                raise ValueError('Response size limit')
            headers = {k:v for k,v in response.headers.items() if k.lower() not in {
                'connection','transfer-encoding','keep-alive','proxy-authenticate','proxy-authorization',
                'trailer','upgrade','content-length','server','date','set-cookie'}}
            # Keep same-origin redirects on the loopback relay; never spend an unpaced C411 hop.
            for k,v in list(headers.items()):
                if k.lower()=='location':
                    destination=urllib.parse.urlsplit(urllib.parse.urljoin(self.origin+target,v))
                    origin=urllib.parse.urlsplit(self.origin)
                    if destination.netloc==origin.netloc:
                        headers[k]=destination.path+('?' + destination.query if destination.query else '')
            self.last_upstream_status=response.status
            quota_names={'ratelimit-limit','ratelimit-remaining','ratelimit-reset',
                         'x-ratelimit-limit','x-ratelimit-remaining','x-ratelimit-reset'}
            self.last_rate_headers={k:v for k,v in headers.items() if k.lower() in quota_names and v.isdigit()}
            return Result(response.status,headers,data)

    def submit(self, target, headers):
        if not target_allowed(target):
            raise ValueError('Only relative API paths are allowed')
        identity = hashlib.sha256(target.encode()).digest()
        with self.lock:
            now = time.monotonic()
            self.prune()
            if identity in self.flights:
                return self.flights[identity][0]
            future = concurrent.futures.Future()
            self.jobs.put_nowait((identity,target,dict(headers),future))
            self.flights[identity] = (future,now)
            return future

    def prune(self):
        # Called with the map lock, on submission *and completion* so a queued burst
        # cannot accumulate unbounded completed responses after submissions stop.
        now=time.monotonic()
        self.flights={k:v for k,v in self.flights.items()
                      if not v[0].done() or now-v[1]<self.config.get('cache_seconds',30)}
        completed=[(k,v) for k,v in self.flights.items() if v[0].done() and not v[0].exception()]
        total=sum(len(v[0].result().body) for k,v in completed)
        for k,v in sorted(completed,key=lambda pair:pair[1][1]):
            if total<=self.config.get('cache_max_bytes',33554432):break
            total-=len(v[0].result().body);self.flights.pop(k,None)

    def execute(self, target, headers):
        retries = self.config.get('max_429_retries',5)
        for attempt in range(retries+1):
            if self.stop.wait(max(0,self.next_at-time.monotonic())):
                raise RuntimeError('Stopping')
            # Persist a conservative reservation before sending, including across service restarts.
            self.next_at = time.monotonic()+self.interval
            self.persist()
            self.counts['dispatched'] += 1
            try:
                result = self.transport(target,headers)
            finally:
                # Pacing from completion ensures at least six seconds between actual upstream starts,
                # even if disk persistence, transport setup or scheduling was unexpectedly delayed.
                self.next_at = max(self.next_at,time.monotonic()+self.interval)
                self.persist()
            if result.status != 429:
                if 200 <= result.status < 300:
                    self.streak = 0
                    self.persist()
                return result
            self.counts['rate_limited'] += 1
            self.streak += 1
            header = next((v for k,v in result.headers.items() if k.lower()=='retry-after'),None)
            backoff = min(self.config.get('max_backoff_seconds',900),
                          self.config.get('backoff_seconds',15)*2**min(self.streak-1,16))
            delay = max(self.interval,backoff,retry_after(header))
            self.next_at = max(self.next_at,time.monotonic()+delay)
            self.persist()
            LOG.warning('upstream_429 retry=%d cooldown_seconds=%.3f',attempt+1,delay)
            if attempt == retries:
                result.headers = {k:v for k,v in result.headers.items() if k.lower()!='retry-after'}
                result.headers['Retry-After'] = str(math.ceil(max(0,self.next_at-time.monotonic())))
                return result
        raise AssertionError('Unreachable')

    def work(self):
        while not self.stop.is_set():
            try:
                identity,target,headers,future = self.jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            self.active = True
            try:
                result = self.execute(target,headers)
                with self.lock:
                    if 200 <= result.status < 300:
                        self.flights[identity] = (future,time.monotonic())
                    else:
                        self.flights.pop(identity,None)
                    future.set_result(result)
                    self.prune()
                self.counts['completed'] += 1
                LOG.info('upstream_complete status=%d bytes=%d pending=%d',result.status,len(result.body),self.jobs.qsize())
            except Exception as error:
                self.counts['failed'] += 1
                with self.lock:
                    self.flights.pop(identity,None)
                    future.set_exception(RuntimeError(type(error).__name__))
                LOG.warning('upstream_failed error_type=%s',type(error).__name__)
            finally:
                self.active = False
                self.jobs.task_done()

    def health(self):
        return {**self.counts,'pending':self.jobs.qsize(),'active':self.active,
                'last_upstream_status':self.last_upstream_status,'last_rate_headers':self.last_rate_headers,
                'cooldown_seconds':round(max(0,self.next_at-time.monotonic()),3),
                'min_interval_seconds':self.interval,'worker_alive':self.worker.is_alive()}

class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    def __init__(self,address,relay):
        self.relay = relay
        self.clients = threading.BoundedSemaphore(64)
        super().__init__(address,Handler)
    def process_request(self,request,address):
        if not self.clients.acquire(blocking=False):
            request.sendall(b'HTTP/1.1 503 Service Unavailable\r\nRetry-After: 6\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
            self.shutdown_request(request)
            return
        super().process_request(request,address)
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.clients.release()

class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'C411Limiter/1'
    def log_message(self,*args):pass
    def send(self,result):
        try:
            self.send_response(result.status)
            for k,v in result.headers.items():self.send_header(k,v)
            self.send_header('Content-Length',str(len(result.body)))
            self.send_header('Connection','close')
            self.end_headers();self.wfile.write(result.body)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        if self.path=='/healthz':
            self.send(Result(200,{'Content-Type':'application/json'},json.dumps(self.server.relay.health()).encode()))
            return
        try:
            future = self.server.relay.submit(self.path,self.headers)
            self.send(future.result(timeout=self.server.relay.config.get('request_wait_seconds',80)))
        except ValueError:
            self.send(Result(400,{},b'Only C411 API paths are supported'))
        except (queue.Full,concurrent.futures.TimeoutError):
            # Accepted jobs keep running after caller timeouts. Identical retries share their future/result.
            self.send(Result(503,{'Retry-After':'6'},b'C411 queue busy; retry the same request'))
        except Exception:
            self.send(Result(502,{'Retry-After':'6'},b'C411 upstream unavailable'))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',required=True);args=parser.parse_args()
    config=json.loads(pathlib.Path(args.config).read_text())
    if config['listen_host']!='127.0.0.1' or float(config['min_interval_seconds'])<6:
        raise ValueError('Production relay must be loopback-only with at least six seconds pacing')
    if config['upstream']!='https://c411.org':
        raise ValueError('Production upstream must be the fixed C411 HTTPS origin')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    relay=Relay(config);server=Server((config['listen_host'],config['listen_port']),relay)
    signal.signal(signal.SIGTERM,lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:relay.stop.set();server.server_close()

if __name__=='__main__':main()
