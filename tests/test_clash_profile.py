"""Full provider profile boundary and managed, offline geo resources."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_t06 as t06
import config_model as cm
import subscription_fetch
import subscription_vault
import subscriptions
import routing


def profile():
    doc = cm.parse_source(t06.yaml_doc())
    doc.update({'mixed-port':7890, 'bind-address':'*', 'allow-lan':True,
                'external-controller':'0.0.0.0:9000', 'log-level':'info',
                'unified-delay':True, 'tcp-concurrent':True, 'ipv6':True,
                'dns':{'enable':True,'fallback':['127.0.0.1:9'],
                       'fallback-filter':{'geoip':True,'geoip-code':'CN','geosite':['gfw'],
                                          'ipcidr':['240.0.0.0/4'],'domain':['+.example.test']}}})
    doc['rules'].insert(-1,'GEOIP,CN,DIRECT')
    return doc


class Profiles(t06.T06Fixture):
    def test_extended_client_preferences_never_reach_core(self):
        doc = profile()
        doc.update({'profile': {'store-selected': True}, 'sniffer': {'enable': True},
                    'find-process-mode': 'strict', 'global-client-fingerprint': 'chrome',
                    'geo-auto-update': True, 'keep-alive-interval': 15})
        model = cm.normalize_subscription(doc)
        self.assertEqual(model.to_dict(), cm.normalize_subscription(profile()).to_dict())
        self.assertNotIn('sniffer', routing.compile_subscription(model, 18789))
        legacy = profile()
        for old, key in [('Proxy', 'proxies'), ('Proxy Group', 'proxy-groups'), ('Rule', 'rules')]:
            legacy[old] = legacy.pop(key)
        self.assertEqual(cm.normalize_subscription(legacy).to_dict(), model.to_dict())
        with self.assertRaises(cm.ConfigError):
            cm.normalize_subscription(dict(legacy, proxies=[]))

    def test_error_response_and_unknown_field_are_distinct_and_private(self):
        for doc, hint in [({'code': 403, 'message': 'private-value'}, '服务商'),
                          ({'private-value': True, **profile()}, '第 1 个顶层字段')]:
            with self.assertRaises(cm.ConfigError) as failure:
                cm.normalize_subscription(doc)
            self.assertIn(hint, str(failure.exception))
            self.assertNotIn('private-value', str(failure.exception))
            self.assertNotIn('字段 $', str(failure.exception))

    def test_ownership_and_readback(self):
        original = profile()
        before = copy.deepcopy(original)
        with self.assertRaises(cm.ConfigError):
            cm.normalize(original)
        result = cm.normalize_subscription(original)
        self.assertEqual(before,original)
        payload = routing.compile_subscription(result,18789)
        self.assertEqual(payload['mixed-port'],18789)
        self.assertFalse(payload['allow-lan'])
        self.assertFalse(payload['ipv6'])
        self.assertEqual(payload['bind-address'],'127.0.0.1')
        self.assertNotIn('external-controller',payload)
        # The desktop compiler fixes both speed flags. Neither value may
        # come from the source or be enabled by the deny-only preflight.
        opposite = cm.normalize_subscription(dict(original, **{'tcp-concurrent': False, 'unified-delay': False}))
        self.assertEqual(payload, routing.compile_subscription(opposite, 18789))
        preflight = routing.compile_subscription(result, 18789, deny_only=True)
        for key in ('tcp-concurrent', 'unified-delay'):
            self.assertNotIn(key, result.to_dict())
            self.assertNotIn(key, preflight)
            self.assertIs(payload[key], True)
        self.assertEqual(payload['rules'],before['rules'])
        self.assertEqual(payload['dns'],before['dns'])
        self.assertTrue(result.needs_country and result.needs_sites)
        self.assertEqual(cm.normalize(result.to_dict(),allow_geo=True).rules,result.rules)

    def test_strict_fields(self):
        for extra in ({'script':{}},{'tun':{'enable':True}},{'listeners':[]},
                      {'mixed-port':{'a':1}},{'geox-url':{}},{'secret':'fixture'}):
            with self.assertRaises(cm.ConfigError):
                cm.normalize_subscription(dict(profile(),**extra))
        for tag in ('../file','https://test.invalid',''):
            doc=profile()
            doc['dns']['fallback-filter']['geosite']=[tag]
            with self.assertRaises(cm.ConfigError):
                cm.normalize_subscription(doc)

    def test_missing_or_corrupt_fails_before_kernel_load(self):
        host=SimpleNamespace(directory=str(self.dir),port=32107)
        m=cm.normalize_subscription(profile())
        api=unittest.mock.Mock()
        session=subscriptions.ConfigSession(host, api)
        with patch.dict(os.environ,{'LOCALAPPDATA':str(self.dir)}):
            for invalid in (False,True):
                if invalid:
                    folder=self.dir/'RelayHarbor'/'geo'
                    folder.mkdir(parents=True)
                    (folder/'Country.mmdb').write_bytes(b'bad')
                with self.assertRaises(cm.ConfigError) as err:
                    session.preflight(m)
                self.assertEqual(err.exception.code,'geo_missing')
                api.load_config.assert_not_called()

    def test_geosite_rules_require_managed_database(self):
        doc = cm.parse_source(t06.yaml_doc())
        doc['rules'] = ['GEOSITE,google,DIRECT', 'MATCH,REJECT']
        with self.assertRaises(cm.ConfigError):
            cm.normalize(doc)
        model = cm.normalize_subscription(doc)
        self.assertTrue(model.needs_sites)
        self.assertFalse(model.needs_country)
        self.assertEqual(cm.normalize(model.to_dict(), allow_geo=True).rules, doc['rules'])
        for tag in ('', '../outside', 'https://example.test', 'malformed,tag'):
            doc['rules'][0] = f'GEOSITE,{tag},DIRECT'
            with self.assertRaises(cm.ConfigError):
                cm.normalize_subscription(doc)

    def test_geo_staged_from_fixed_path(self):
        host=SimpleNamespace(directory=str(self.dir))
        folder=self.dir/'RelayHarbor'/'geo'
        folder.mkdir(parents=True)
        for name in subscriptions._GEO_FILES:
            (folder/name).write_bytes(b'fixture')
        m=cm.normalize_subscription(profile())
        pins={f:hashlib.sha256(b'fixture').hexdigest() for f in subscriptions._GEO_FILES}
        with patch.dict(os.environ,{'LOCALAPPDATA':str(self.dir)}),patch.dict(subscriptions._GEO_FILES,pins):
            subscriptions._stage_geo(host,m)
            for name in pins:
                self.assertEqual((self.dir/name).read_bytes(),b'fixture')
            (self.dir/'Country.mmdb').write_bytes(b'invalid')
            with self.assertRaises(cm.ConfigError):
                subscriptions._stage_geo(host,m)

    def test_https_refresh_restart_and_backup(self):
        raw=json.dumps(profile()).encode()
        fetcher=SimpleNamespace(fetch=lambda url:subscription_fetch.FetchResult(
            raw,subscription_fetch.unknown_usage(),'','',0))
        s=self.session(fetcher=fetcher)
        added=s.add_https('https://example.test/full')
        self.assertEqual(added['error'],'')
        key=added['activeId']
        self.assertFalse(s.refresh_subscription(key)['error'])
        self.assertEqual(s.model.rules[-2],'GEOIP,CN,DIRECT')
        s.close()
        s=self.session(fetcher=fetcher)
        self.assertEqual(s.active_id,key)
        self.assertTrue(s.model.needs_sites)
        self.assertEqual(s.model.rules[-2],'GEOIP,CN,DIRECT')
        self.assertFalse(s.import_local(self.write_yaml('local.yaml',raw.decode()))['error'])
        self.assertFalse(s.switch_subscription(key)['error'])
