"""All HTTPS and Mihomo fixtures are local. No provider accounts or remote requests."""
import base64
import json
import os
import ssl
import unittest

import test_t06 as fixture
import test_t09 as real
import config_model as model
import subscription_fetch
import subscription_vault


def encode(value):
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip('=')


IDENT = 'f15ad642-45bc-4ead-bacd-11d3d8d6a32b'
SS = 'ss://' + encode('aes-128-gcm:fixture-secret') + '@127.0.0.1:39101#%E9%A6%99%E6%B8%AF'
VLESS = 'vless://' + IDENT + '@127.0.0.1:39102?security=tls&type=ws&host=edge.test&path=%2Fws&sni=edge.test#Tokyo'
VMESS = 'vmess://' + encode(json.dumps(dict(v='2', ps='London', add='127.0.0.1',
                                          port='39103', id=IDENT, aid='0', net='tcp', tls='')))
TROJAN = 'trojan://fixture-secret@127.0.0.1:39104?sni=endpoint.test#Singapore'
HY = 'hy2://fixture-secret@127.0.0.1:39105?sni=endpoint.test#New%20York'
MIX = '\r\n'.join([SS,VLESS,VMESS,TROJAN,HY])


class LinkCases(unittest.TestCase):
    def test_mixed_plain_and_encoded(self):
        for data in (MIX, encode(MIX), base64.encodebytes(MIX.encode()),
                     b'\xef\xbb\xbf'+encode(MIX).encode()):
            config = model.parse_and_normalize(data)
            self.assertEqual(config.proxy_names(), ['香港','Tokyo','London','Singapore','New York'])
            self.assertEqual(config.proxies[1]['ws-opts'], {'path':'/ws','headers':{'Host':'edge.test'}})
            self.assertEqual(config.proxies[1]['servername'], 'edge.test')
            self.assertEqual(config.proxies[2]['port'], 39103)
            self.assertEqual(config.rules[0], 'MATCH,RelayHarbor')

    def test_duplicates_ipv6_and_provider(self):
        other = 'ss://' + encode('aes-128-gcm:pass:word@[::1]:4321')+'#香港'
        items = subscription_vault.extract_provider_proxies(encode(SS+'\n'+other).encode())
        self.assertEqual(items[1]['name'], '香港 (2)')
        self.assertEqual(items[1]['server'], '::1')
        self.assertEqual(items[1]['password'], 'pass:word')

    def test_base64_yaml_keeps_validation(self):
        self.assertIn('A', model.parse_and_normalize(encode(fixture.yaml_doc())).proxy_names())
        with self.assertRaises(model.ConfigError):
            model.parse_and_normalize(encode('tun: {enable: true}\n' + fixture.yaml_doc()))

    def test_errors_are_atomic_and_do_not_echo_credentials(self):
        for text in (SS+'\nunknown://fixture-secret', 'fixture-secret',
                     '<html>fixture-secret</html>', encode('<html>fixture-secret</html>'),
                     VLESS.replace('security=tls','security=unrecognised'), 'vmess://!fixture-secret',
                     TROJAN+'%0A', SS.replace('#','?plugin=bad#'), SS+'\ninvalid'):
            with self.assertRaises(model.ConfigError) as err:
                model.parse_and_normalize(text)
            self.assertNotIn('fixture-secret',str(err.exception))


class HTTPS(fixture.T06Fixture):
    def test_https_add_reopen_refresh_rollback(self):
        cert, key = self.dir/'cert.pem', self.dir/'key.pem'
        cert.write_text(fixture.GOOD_CERT,encoding='ascii')
        key.write_text(fixture.GOOD_KEY,encoding='ascii')
        server = fixture.MockHTTPSServer(cert,key)
        self.addCleanup(server.close)
        seen = []
        def serve(handler):
            seen.append(handler.headers.get('User-Agent'))
            return fixture.ok_route(encode(MIX).encode())
        server.routes['/sub'] = serve
        fetcher = subscription_fetch.SubscriptionFetcher(context=ssl.create_default_context(cafile=str(cert)))
        session = self.session(fetcher=fetcher)
        out = session.add_https(server.base()+'/sub?token=fixture-secret')
        self.assertFalse(out['error'],out['error'])
        self.assertEqual(len(seen),1)
        self.assertTrue(seen[0].startswith('clash.meta/'))
        self.assertNotIn('fixture-secret',json.dumps(out))
        session.close()
        session = self.session(fetcher=fetcher)
        self.assertEqual(len(session.model.proxy_names()),5)
        server.routes['/sub'] = fixture.ok_route(b'<html>fixture-secret</html>')
        bad = session.refresh_subscription(out['activeId'])
        self.assertIn('网页',bad['error'])
        self.assertNotIn('fixture-secret',json.dumps(bad))
        self.assertEqual(len(session.model.proxy_names()),5)
        server.routes['/sub'] = fixture.ok_route(SS.encode())
        result = session.refresh_subscription(out['activeId'])
        self.assertFalse(result['error'],result['error'])
        self.assertEqual(session.model.proxy_names(), ['香港'])

    @unittest.skipUnless(os.name=='nt' and real.CANDIDATE.is_file(),'local Windows core')
    def test_real_mihomo_links(self):
        s = real.standalone.StandaloneSession(real.CANDIDATE, real.CANDIDATE_SHA256,
            real.CANDIDATE_VERSION, data_root=self.data, fetcher=fixture.NoNetworkFetcher())
        self.addCleanup(s.close)
        state = s.import_local(self.write_yaml('links.yaml',encode(MIX)))
        self.assertFalse(state['error'],state['error'])
        state = s.connect(0)
        self.assertTrue(state['connected'],state['error'])
        self.assertEqual(len(state['atlas']['nodes']),5)
        self.assertFalse(s.select('RelayHarbor','Tokyo')['error'])
        self.assertFalse(s.disconnect()['connected'])
