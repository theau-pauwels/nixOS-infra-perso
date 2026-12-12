import concurrent.futures
import contextlib
import datetime
import email.utils
import importlib.util
import json
import pathlib
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import MagicMock

spec=importlib.util.spec_from_file_location('relay',pathlib.Path(__file__).with_name('relay.py'))
m=importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name]=m
spec.loader.exec_module(m)

class RelayTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.instances=[]
    def tearDown(self):
        for r in self.instances:r.stop.set();r.worker.join(2)
        self.temp.cleanup()
    def relay(self,transport,**kwargs):
        c={'upstream':'http://127.0.0.1:1','min_interval_seconds':0.02,
           'backoff_seconds':0.02,'max_backoff_seconds':0.2,'max_429_retries':2,
           'state_file':self.temp.name+'/state.json','cache_seconds':30,**kwargs}
        r=m.Relay(c,transport);self.instances.append(r);return r
    def test_fifo_global_spacing_and_no_dropped_concurrent_searches(self):
        calls=[]
        def transport(target,headers):
            calls.append((time.monotonic(),target));return m.Result(200,{},b'ok')
        r=self.relay(transport)
        futures=[r.submit('/api/torznab?t=search&q='+str(i),{}) for i in range(8)]
        self.assertTrue(all(f.result(3).status==200 for f in futures))
        self.assertEqual([x[1] for x in calls],['/api/torznab?t=search&q='+str(i) for i in range(8)])
        self.assertTrue(all(b[0]-a[0]>=0.02 for a,b in zip(calls,calls[1:])))
    def test_429_blocks_other_jobs_retries_same_search_and_preserves_cooldown(self):
        calls=[]
        def transport(target,headers):
            calls.append((time.monotonic(),target))
            if len(calls)<3:return m.Result(429,{'Retry-After':'0'},b'limited')
            return m.Result(200,{},b'ok')
        r=self.relay(transport,backoff_seconds=0.04)
        a=r.submit('/api/torznab?q=sonarr',{});b=r.submit('/api/torznab?q=radarr',{})
        self.assertEqual(a.result(3).status,200);self.assertEqual(b.result(3).status,200)
        self.assertEqual([x[1] for x in calls[:3]],['/api/torznab?q=sonarr']*3)
        self.assertGreaterEqual(calls[1][0]-calls[0][0],0.04)
        self.assertGreaterEqual(calls[2][0]-calls[1][0],0.08)
        state=json.loads(pathlib.Path(r.state).read_text());self.assertNotIn('sonarr',str(state))
        self.assertEqual(state['streak'],0)
    def test_retry_after_seconds_and_http_date(self):
        self.assertEqual(m.retry_after('37',now=10),37)
        stamp=email.utils.format_datetime(datetime.datetime.fromtimestamp(100,datetime.timezone.utc),usegmt=True)
        self.assertEqual(m.retry_after(stamp,now=20),80)
        for invalid in [None,'garbage','-9']:self.assertEqual(m.retry_after(invalid,now=100),0)
    def test_retry_after_exceeds_backoff_cap_and_survives_restart(self):
        r=self.relay(lambda *_:m.Result(429,{'Retry-After':'60'},b'limited'),max_429_retries=0)
        result=r.submit('/api/torznab?q=test',{}).result(2)
        self.assertEqual(result.status,429)
        self.assertGreaterEqual(int(result.headers['Retry-After']),60)
        state=json.loads(pathlib.Path(r.state).read_text())
        self.assertGreater(state['next_wall']-time.time(),59)
        r.stop.set();r.worker.join(2)
        restarted=self.relay(lambda *_:m.Result(200,{},b'ok'))
        self.assertGreater(restarted.next_at-time.monotonic(),58)
    def test_duplicate_requests_share_work_and_completed_results(self):
        calls=[]
        def transport(*args):calls.append(1);return m.Result(200,{},b'fake')
        r=self.relay(transport)
        a=r.submit('/api?t=get&apikey=EXAMPLE_ONLY',{});b=r.submit('/api?t=get&apikey=EXAMPLE_ONLY',{})
        self.assertIs(a,b);self.assertEqual(a.result(2).body,b'fake')
        self.assertIs(r.submit('/api?t=get&apikey=EXAMPLE_ONLY',{}),a)
        self.assertEqual(len(calls),1)
        self.assertNotIn('EXAMPLE_ONLY',pathlib.Path(r.state).read_text())
    def test_non_success_not_cached(self):
        r=self.relay(lambda *_:m.Result(503,{},b'failed'))
        a=r.submit('/api?q=test',{});self.assertEqual(a.result(2).status,503)
        b=r.submit('/api?q=test',{});self.assertIsNot(b,a);self.assertEqual(b.result(2).status,503)
    def test_same_origin_redirect_stays_on_relay(self):
        r=self.relay(lambda *_:m.Result(200,{},b'ok'))
        r.origin='https://c411.org'
        response=MagicMock();response.status=302
        response.headers={'Location':'https://c411.org/api?t=get&id=1','Content-Length':'0','X-RateLimit-Limit':'15'}
        response.read.return_value=b'';response.__enter__.return_value=response
        r.opener=MagicMock();r.opener.open.return_value=response
        result=r.fetch('/api/torznab?t=search',{})
        self.assertEqual(result.headers['Location'],'/api?t=get&id=1')
        self.assertEqual(r.last_rate_headers,{'X-RateLimit-Limit':'15'})
        self.assertNotIn('Content-Length',result.headers)

    def test_completed_burst_respects_cache_memory_limit(self):
        r=self.relay(lambda *_:m.Result(200,{},b'1234'),cache_max_bytes=5)
        futures=[r.submit('/api?q='+str(i),{}) for i in range(4)]
        for future in futures:self.assertEqual(future.result(2).status,200)
        with r.lock:
            self.assertLessEqual(sum(len(x[0].result().body) for x in r.flights.values() if x[0].done()),5)

    def test_ssrf_targets_rejected(self):
        for target in ['https://c411.org/api','//evil.invalid/api','/admin','/api\r\nAuthorization:x','/api#fragment']:
            self.assertFalse(m.target_allowed(target),target)
        self.assertTrue(m.target_allowed('/api/torznab?t=search&apikey=EXAMPLE_ONLY'))

if __name__=='__main__':unittest.main()
