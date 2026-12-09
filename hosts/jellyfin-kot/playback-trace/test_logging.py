import importlib.util
import pathlib
import unittest
import tempfile
from unittest.mock import patch

p = pathlib.Path(__file__).with_name('make-logging.py')
spec = importlib.util.spec_from_file_location('make_logging', p)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class LoggingConfigurationTest(unittest.TestCase):
    def test_existing_sinks_preserved_and_redaction_precedes_every_sink(self):
        original = {'Serilog': {'MinimumLevel': {'Default': 'Information'},
                               'Enrich': ['FromLogContext', 'WithThreadId'],
                               'WriteTo': [{'Name': 'Console'}, {'Name': 'Async'}]}}
        new = m.configuration(original, '/example/private')
        self.assertEqual(len(original['Serilog']['WriteTo']), 2)
        self.assertEqual(new['Serilog']['WriteTo'][:2], original['Serilog']['WriteTo'])
        enrich = new['Serilog']['Enrich'][2:]
        self.assertEqual({x['Args']['propertyName'] for x in enrich}, {'QueryString','RequestQueryString'})
        self.assertTrue(all(x['Args']['expression']=="''" for x in enrich))
        sink = new['Serilog']['WriteTo'][2]['Args']['configureLogger']['WriteTo'][0]['Args']
        self.assertNotIn('{Message', sink['outputTemplate'])
        self.assertNotIn('QueryString', sink['outputTemplate'])
        self.assertIn('{ElapsedMilliseconds}', sink['outputTemplate'])


class CacheMetricsTest(unittest.TestCase):
    def test_only_counters_are_logged(self):
        path = pathlib.Path(__file__).with_name('cache-metrics.py')
        spec = importlib.util.spec_from_file_location('metrics', path)
        metrics = importlib.util.module_from_spec(spec);spec.loader.exec_module(metrics)
        with patch.object(metrics,'rc',side_effect=[
            {'diskCache':{'bytesUsed':42,'outOfSpace':False,'path':'PRIVATE_PATH'}},
            {'bytes':100,'errors':0,'transferring':[{'name':'PRIVATE_OBJECT'}],'secret':'EXAMPLE_TOKEN'}]):
            sample=metrics.metrics('movies')
        self.assertEqual(sample['active_transfers'],1)
        self.assertEqual(sample['bytes'],100)
        self.assertNotIn('PRIVATE',str(sample))
        self.assertNotIn('EXAMPLE_TOKEN',str(sample))

    def test_first_output_once_per_stream_role(self):
        path = pathlib.Path(__file__).with_name('cache-metrics.py')
        spec = importlib.util.spec_from_file_location('metrics', path)
        metrics = importlib.util.module_from_spec(spec);spec.loader.exec_module(metrics)
        with tempfile.TemporaryDirectory() as temporary:
            root=pathlib.Path(temporary);stream='a'*32
            (root/(stream+'-1.mp4')).write_bytes(b'init')
            (root/(stream+'0.mp4')).touch()
            seen=set();first=metrics.outputs(seen,root)
            self.assertEqual([x['role'] for x in first],['init'])
            self.assertEqual(metrics.outputs(seen,root),[])
            (root/(stream+'0.mp4')).write_bytes(b'first bytes')
            self.assertEqual([x['role'] for x in metrics.outputs(seen,root)],['media'])

if __name__ == '__main__':
    unittest.main()
