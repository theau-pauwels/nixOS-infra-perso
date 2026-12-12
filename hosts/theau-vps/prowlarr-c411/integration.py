#!/usr/bin/env python3
"""Run in systemd PrivateNetwork=yes: real Prowlarr + relay + fake C411, no real API."""
import concurrent.futures
import copy
import email.utils
import http.server
import importlib.util
import json
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE=pathlib.Path(__file__).parent
spec=importlib.util.spec_from_file_location('relay',HERE/'relay.py');m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
EXAMPLE_KEY='a'*32  # isolated, fictitious Prowlarr credential
calls=[];limited=set();mutex=threading.Lock()

class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):
        q=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query);query=q.get('q',[''])[0]
        with mutex:
            calls.append({'at':time.monotonic(),'query':query,'type':q.get('t',[''])[0]})
            first='backoff' in query and query not in limited
            if first:limited.add(query)
        if first:
            self.send_response(429);self.send_header('Retry-After',email.utils.formatdate(time.time()+12,usegmt=True));self.end_headers();self.wfile.write(b'rate limited');return
        if q.get('t')==['get']:
            body=b'd4:infod6:lengthi1e4:name7:example12:piece lengthi16384e6:pieces20:00000000000000000000ee'
            content='application/x-bittorrent'
        else:
            body=('''<?xml version="1.0"?><rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel>
<title>Isolated C411 fixture</title><item><title>Example.Movie.2026.1080p.WEB.H264</title>
<guid>fixture-1</guid><link>https://c411.org/torrents/example</link>
<pubDate>'''+email.utils.formatdate(usegmt=True)+'''</pubDate><size>1000000000</size>
<enclosure url="https://c411.org/api?t=get&amp;id=1&amp;apikey=EXAMPLE_DOWNLOAD_ONLY" length="1000000000" type="application/x-bittorrent"/>
<torznab:attr name="category" value="2000"/><torznab:attr name="seeders" value="20"/><torznab:attr name="peers" value="25"/>
<torznab:attr name="downloadvolumefactor" value="1"/><torznab:attr name="uploadvolumefactor" value="1"/>
</item></channel></rss>''').encode();content='application/xml'
        self.send_response(200);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def main():
    binary=sys.argv[1]
    with tempfile.TemporaryDirectory(prefix='c411-integration-') as tmp:
        work=pathlib.Path(tmp);mock=http.server.ThreadingHTTPServer(('127.0.0.1',0),Mock)
        threading.Thread(target=mock.serve_forever,daemon=True).start()
        config=json.loads((HERE/'config.json').read_text());config.update(upstream='http://127.0.0.1:'+str(mock.server_port),state_file=str(work/'state.json'))
        relay=m.Relay(config);server=m.Server(('127.0.0.1',0),relay)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        relayurl='http://127.0.0.1:'+str(server.server_port)+'/'
        data=work/'prowlarr';(data/'Definitions/Custom').mkdir(parents=True)
        definition=(HERE/'c411-throttled.yml').read_text().replace('http://127.0.0.1:9697/',relayurl)
        (data/'Definitions/Custom/c411-throttled.yml').write_text(definition)
        p=port();base='http://127.0.0.1:'+str(p)
        (data/'config.xml').write_text('<Config><Port>'+str(p)+'</Port><BindAddress>127.0.0.1</BindAddress><ApiKey>'+EXAMPLE_KEY+'</ApiKey><AuthenticationMethod>External</AuthenticationMethod><LaunchBrowser>False</LaunchBrowser><AnalyticsEnabled>False</AnalyticsEnabled><UpdateAutomatically>False</UpdateAutomatically></Config>')
        def api(path,body=None):
            request=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'X-Api-Key':EXAMPLE_KEY,'Content-Type':'application/json'})
            with urllib.request.urlopen(request,timeout=90) as r:return r.read()
        log=(work/'prowlarr-stdout.log').open('w');app=subprocess.Popen([binary,'-nobrowser','-data='+str(data)],stdout=log,stderr=subprocess.STDOUT)
        try:
            for i in range(60):
                try:
                    status=json.loads(api('/api/v1/system/status'))
                    if status.get('version'):break
                except Exception:time.sleep(1)
            else:raise RuntimeError('Isolated Prowlarr did not start')
            print('PROWLARR',status['version'],flush=True)
            profiles=json.loads(api('/api/v1/appprofile'));profile=profiles[0]['id']
            schemas=json.loads(api('/api/v1/indexer/schema'))
            schema=next(s for s in schemas if s.get('definitionName')=='c411-throttled')
            ids=[]
            for name in ['Diagnostic Radarr','Diagnostic Sonarr']:
                item=copy.deepcopy(schema);item.update(name=name,enable=True,appProfileId=profile,tags=[])
                for field in item['fields']:
                    if field['name']=='baseUrl':field['value']=relayurl
                    if field['name']=='apikey':field['value']='EXAMPLE_KEY_ONLY'
                saved=json.loads(api('/api/v1/indexer',item));ids.append(saved['id'])
            print('CREATED two independent Cardigann indexers, same loopback relay',flush=True)
            def search(pair):
                idx,q=pair
                return api('/'+str(idx)+'/api?'+urllib.parse.urlencode({'t':'search','q':q}))
            start=len(calls)
            jobs=[(ids[n%2],('radarr' if n%2==0 else 'sonarr')+'-load-'+str(n)) for n in range(4)]
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                bodies=list(pool.map(search,jobs))
            events=[x for x in calls[start:] if '-load-' in x['query']]
            assert len(events)==4,(len(events),len(bodies))
            gaps=[b['at']-a['at'] for a,b in zip(events,events[1:])]
            assert min(gaps)>=6.0,gaps
            assert all(b'Example.Movie' in x for x in bodies)
            print('CONCURRENT PASS count=4 gaps_seconds='+str([round(x,3) for x in gaps]),flush=True)
            start=len(calls)
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                one=pool.submit(search,(ids[0],'backoff-case'));two=pool.submit(search,(ids[1],'after-429'))
                results=[one.result(),two.result()]
            events=calls[start:];backoffs=[x for x in events if 'backoff-case' in x['query']]
            assert len(backoffs)==2
            assert backoffs[1]['at']-backoffs[0]['at']>=15
            retry_index=events.index(backoffs[1]);assert not any('after-429' in x['query'] for x in events[events.index(backoffs[0])+1:retry_index])
            assert all(b'Example.Movie' in x for x in results)
            print('429 PASS same query retried; HTTP-date respected; all-indexer cooldown_seconds='+str(round(backoffs[1]['at']-backoffs[0]['at'],3)),flush=True)
            document=ET.fromstring(bodies[0]);enclosure=document.find('.//item/enclosure').get('url')
            # Native Prowlarr may wrap the relay URL in its own protected /download endpoint.
            wrapped=urllib.parse.urlsplit(enclosure)
            assert wrapped.hostname in ['127.0.0.1','localhost'], 'Download escaped loopback routing'
            torrent=api(wrapped.path+'?'+wrapped.query)
            assert torrent.startswith(b'd4:info'), 'Torrent payload changed'
            print('DOWNLOAD PASS original .torrent bytes delivered through shared relay',flush=True)
            print('ALL INTEGRATION CHECKS PASSED; zero real C411 requests',flush=True)
        except Exception as error:
            print('INTEGRATION FAILURE',type(error).__name__,flush=True)
            # This instance contains only EXAMPLE credentials; print a bounded diagnostic tail.
            log.flush();print('\n'.join((work/'prowlarr-stdout.log').read_text(errors='replace').splitlines()[-12:]),flush=True)
            raise
        finally:
            app.terminate()
            try:app.wait(15)
            except subprocess.TimeoutExpired:app.kill();app.wait()
            relay.stop.set();server.shutdown();mock.shutdown();log.close()

if __name__=='__main__':main()
