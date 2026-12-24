"""T04 offline parser, model and compiler tests."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared')]
import config_model
import routing



def proxy(name, port=39002):
    return {'name': name, 'type': 'http', 'server': '127.0.0.1', 'port': port}


def base_parsed(**extra):
    value = {
        'proxies': [proxy('A', 39002), proxy('B', 39003)],
        'proxy-groups': [{'name': 'Select', 'type': 'select',
                          'proxies': ['A', 'B', 'DIRECT']}],
        'rules': ['DOMAIN,blocked.invalid,REJECT', 'MATCH,Select'],
    }
    value.update(extra)
    return value


class Model(unittest.TestCase):
    def test_node_only_generates_default_group_and_rule(self):
        model = config_model.normalize({'proxies': [proxy('A'), proxy('B')]})
        self.assertEqual(model.generated_group, 'RelayHarbor')
        self.assertEqual(model.proxy_groups[0]['name'], 'RelayHarbor')
        self.assertEqual(model.proxy_groups[0]['proxies'], ['A', 'B'])
        self.assertEqual(model.rules, ['MATCH,RelayHarbor'])
        payload = routing.compile_subscription(model, 18080)
        self.assertEqual(payload['proxy-groups'][0]['name'], 'RelayHarbor')
        self.assertEqual(payload['rules'], ['MATCH,RelayHarbor'])

    def test_bare_proxy_list_is_node_only(self):
        model = config_model.normalize([proxy('A')])
        self.assertEqual(model.generated_group, 'RelayHarbor')
        self.assertEqual(model.rules, ['MATCH,RelayHarbor'])

    def test_special_names_and_sections(self):
        parsed = {
            'proxies': [proxy('香港 节点'), proxy('a:b#c')],
            'proxy-groups': [
                {'name': '手动 组', 'type': 'select', 'proxies': ['香港 节点', 'a:b#c']},
                {'name': '全部 组', 'type': 'select', 'include-all': True},
            ],
            'sub-rules': {
                '子规则 A': ['DOMAIN,sub.invalid,REJECT', 'MATCH,手动 组'],
            },
            'rules': [
                'SUB-RULE,(NETWORK,TCP),子规则 A',
                'AND,((NETWORK,TCP),(DST-PORT,443)),手动 组',
                'DOMAIN,noresolve.invalid,手动 组,no-resolve',
                'MATCH,手动 组',
            ],
        }
        model = config_model.normalize(parsed)
        self.assertIn('香港 节点', model.proxy_names())
        self.assertIn('a:b#c', model.proxy_names())
        self.assertEqual(model.proxy_groups[1]['include-all'], True)
        self.assertIn('子规则 A', model.sub_rules)
        payload = routing.compile_subscription(model, 18081)
        self.assertEqual(payload['sub-rules'], parsed['sub-rules'])
        self.assertEqual(payload['rules'], parsed['rules'])
        self.assertEqual(payload['proxy-groups'][0]['proxies'], ['香港 节点', 'a:b#c'])

    def test_compile_twice_is_idempotent_and_does_not_mutate_model(self):
        model = config_model.normalize(base_parsed(**{'sub-rules': {
            'Sub': ['DOMAIN,sub.invalid,REJECT', 'MATCH,Select']}}))
        before_arrays = (list(model.rules), [list(g.get('proxies', [])) for g in model.proxy_groups])
        first = routing.compile_subscription(model, 18082)
        second = routing.compile_subscription(model, 18082)
        self.assertEqual(first, second)
        self.assertEqual(len(first['rules']), len(model.rules))
        self.assertEqual(len(first['proxies']), len(model.proxies))
        self.assertEqual(len(first['proxy-groups']), len(model.proxy_groups))
        self.assertEqual((model.rules, [g.get('proxies', []) for g in model.proxy_groups]),
                         before_arrays)

    def test_inline_provider_and_include_all(self):
        parsed = base_parsed(**{
            'proxy-providers': {'Provider': {
                'type': 'inline', 'payload': [proxy('P', 39004)]}},
            'proxy-groups': [
                {'name': 'Select', 'type': 'select', 'use': ['Provider']},
                {'name': 'Auto', 'type': 'select', 'include-all': True},
            ],
        })
        model = config_model.normalize(parsed)
        self.assertEqual(model.provider_members('Provider'), ['P'])
        self.assertEqual(model.expected_group_members(model.groups()['Select']), ['P'])
        self.assertEqual(model.expected_group_members(model.groups()['Auto']), ['A', 'B', 'P'])
        payload = routing.compile_subscription(model, 18083)
        self.assertEqual(payload['proxy-providers']['Provider']['type'], 'inline')

    def test_invalid_service_and_path_fields_are_rejected(self):
        bad = [
            ('external-controller', '127.0.0.1:9090'),
            ('mixed-port', 7890),
            ('port', 7891),
            ('secret', 'canary-control-key'),
            ('tun', {'enable': True}),
            ('script', {'code': 'fixture'}),
            ('external-ui', 'C:/arbitrary/path'),
        ]
        for key, value in bad:
            with self.subTest(key=key):
                parsed = base_parsed(**{key: value})
                with self.assertRaises(config_model.ConfigError) as raised:
                    config_model.normalize(parsed)
                self.assertEqual(raised.exception.field, '$.' + key)
                self.assertNotIn('canary-control-key', str(raised.exception))

    def test_names_and_cycles_are_rejected_without_echoing_values(self):
        secret = 'canary-secret-value'
        invalid = [
            (base_parsed(proxies=[proxy('DIRECT')]), 'reserved'),
            (base_parsed(proxies=[proxy('A'), proxy('A')]), 'duplicate'),
            (base_parsed(**{'proxy-groups': [
                {'name': 'G1', 'type': 'select', 'proxies': ['G2']},
                {'name': 'G2', 'type': 'select', 'proxies': ['G1']}]}), 'cycle'),
            (base_parsed(**{'proxy-groups': [
                {'name': 'G1', 'type': 'select', 'proxies': ['Missing']}]}), 'target'),
            (base_parsed(rules=['DOMAIN,blocked.invalid']), 'rule'),
            (base_parsed(rules=['DOMAIN,blocked.invalid,Missing', 'MATCH,Select']), 'rule'),
            (base_parsed(rules=['AND,((NETWORK,TCP),MATCH,Select']), 'rule'),
            (base_parsed(rules=['SUB-RULE,(NETWORK,TCP),Missing', 'MATCH,Select']), 'rule'),
            (base_parsed(**{'proxy-providers': {
                'Remote': {'type': 'http', 'url': 'http://127.0.0.1:1/sub.yaml',
                            'password': secret}}}), 'provider_cache'),
            (base_parsed(**{'rule-providers': {
                'Remote': {'type': 'file', 'path': secret}}}), 'provider_cache'),
            (base_parsed(proxies=[proxy('A' * 129)]), 'name'),
        ]
        for parsed, code in invalid:
            with self.subTest(code=code):
                with self.assertRaises(config_model.ConfigError) as raised:
                    config_model.normalize(parsed)
                self.assertEqual(raised.exception.code, code)
                self.assertNotIn(secret, str(raised.exception))
                self.assertNotIn('127.0.0.1:1', str(raised.exception))

    def test_limits_are_enforced(self):
        deep = {}
        cursor = deep
        for _ in range(config_model.MAX_DEPTH + 2):
            cursor['x'] = {}
            cursor = cursor['x']
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.validate_tree(deep)
        self.assertEqual(raised.exception.code, 'depth_limit')
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.validate_tree({1: 'x'})
        self.assertEqual(raised.exception.code, 'type')
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.parse_source(b'x' * (config_model.MAX_SOURCE_BYTES + 1))
        self.assertEqual(raised.exception.code, 'size')
        rules = ['DOMAIN,x.invalid,DIRECT'] * (config_model.MAX_RULES + 1)
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.normalize(base_parsed(rules=rules))
        self.assertEqual(raised.exception.code, 'limit')

    def test_yaml_block_and_inline_are_equivalent(self):
        block = '''proxies:
- name: '节点 1X'
  type: http
  server: 127.0.0.1
  port: 39002
- name: 'B'
  type: http
  server: 127.0.0.1
  port: 39003
proxy-groups:
- name: '选择'
  type: select
  proxies: ['节点 1X', 'B', DIRECT]
rules:
- DOMAIN,blocked.invalid,REJECT
- MATCH,选择
'''
        inline = ('proxies: [{name: "节点 1X", type: http, server: 127.0.0.1, port: 39002}, '
                  '{name: B, type: http, server: 127.0.0.1, port: 39003}]\n'
                  'proxy-groups: [{name: 选择, type: select, proxies: ["节点 1X", B, DIRECT]}]\n'
                  'rules: ["DOMAIN,blocked.invalid,REJECT", "MATCH,选择"]\n')
        left = routing.compile_subscription(
            config_model.parse_and_normalize(block), 18084)
        right = routing.compile_subscription(
            config_model.parse_and_normalize(inline), 18084)
        self.assertEqual(left, right)

    def test_parser_rejects_duplicate_keys_tags_and_alias_expansion(self):
        duplicate = 'proxies: []\nproxies: []\n'
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.parse_source(duplicate)
        self.assertEqual(raised.exception.code, 'duplicate')
        tagged = 'x: !!python/object/apply:os.system ["echo bad"]\n'
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.parse_source(tagged)
        self.assertEqual(raised.exception.code, 'yaml')
        aliases = 'a: &a [1]\nb: [' + ','.join('*a' for _ in range(
            config_model.MAX_ALIASES + 1)) + ']\n'
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.parse_source(aliases)
        self.assertEqual(raised.exception.code, 'alias_limit')

    def test_bundled_parser_and_limits(self):
        self.assertEqual(config_model.yaml.__version__, '6.0.3')
        self.assertFalse(config_model.yaml.__with_libyaml__)
        self.assertEqual(Path(config_model.yaml.__file__).resolve().parent,
                         ROOT / 'windows' / 'rh_pyyaml')
        depth = config_model.MAX_DEPTH
        config_model.parse_source('[' * depth + '0' + ']' * depth)
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.parse_source('[' * (depth + 1) + '0' + ']' * (depth + 1))
        self.assertEqual(raised.exception.code, 'depth_limit')
        with patch.object(config_model, 'MAX_NODES', 4):
            self.assertEqual(config_model.parse_source('[1,2,3]'), [1, 2, 3])
            with self.assertRaises(config_model.ConfigError) as raised:
                config_model.parse_source('[1,2,3,4]')
            self.assertEqual(raised.exception.code, 'node_limit')
        with self.assertRaises(config_model.ConfigError):
            config_model.parse_source('a: &loop [*loop]')
        with patch.object(config_model, 'MAX_SOURCE_BYTES', 100):
            with self.assertRaises(config_model.ConfigError) as raised:
                config_model.parse_source('a: &item ' + 'x' * 50 + '\nb: [*item,*item,*item,*item]')
            self.assertEqual(raised.exception.code, 'size')

    def test_user_keys_and_parse_failures_do_not_echo_secrets(self):
        import traceback
        for source in ('canary-private: true', 'canary-private: 1\ncanary-private: 2',
                       'proxies: [canary-private,', 'proxy-providers: {canary-private: {type: http}}'):
            try:
                config_model.parse_and_normalize(source)
            except config_model.ConfigError as exc:
                self.assertTrue(exc.field)
                self.assertNotIn('canary-private', traceback.format_exc())
            else:
                self.fail('invalid document was accepted')

    def test_reject_nested_resources_and_invalid_rules(self):
        for option in ({'path': 'C:/unmanaged'}, {'type': 'ssh', 'private-key': 'fixture'},
                       {'plugin-opts': {'script': 'fixture'}}, {'dialer-proxy': 'Select'},
                       {'type': 'unsupported'}, {'port': True}, {'port': 65536}):
            item = dict(proxy('A'), **option)
            with self.assertRaises(config_model.ConfigError):
                config_model.normalize([item])
            with self.assertRaises(config_model.ConfigError):
                config_model.normalize(base_parsed(**{'proxy-providers': {
                    'Pool': {'type': 'inline', 'payload': [dict(item, name='P')]}}}))
        for rule in ('GEOIP,CN,DIRECT', 'AND,((GEOSITE,x),(NETWORK,TCP)),Select',
                     'UNKNOWN,x,DIRECT', 'MATCH,DIRECT,extra', 'AND,(),Select',
                     'DOMAIN,x.invalid,DIRECT,unknown', 'SUB-RULE,Select'):
            with self.subTest(rule=rule), self.assertRaises(config_model.ConfigError):
                config_model.normalize(base_parsed(rules=[rule, 'MATCH,Select']))

    def test_large_group_cycle_is_a_field_error(self):
        groups = [{'name': 'S' + str(i), 'type': 'select',
                   'proxies': ['S' + str((i + 1) % config_model.MAX_GROUPS)]}
                  for i in range(config_model.MAX_GROUPS)]
        with self.assertRaises(config_model.ConfigError) as raised:
            config_model.normalize(base_parsed(**{'proxy-groups': groups}))
        self.assertEqual(raised.exception.code, 'cycle')

    @patch.object(config_model, 'yaml', None)
    def test_missing_parser_fails_closed_without_network(self):
        with self.assertRaises(config_model.ParserUnavailable):
            config_model.parse_source('proxies: []\n')


if __name__ == '__main__':
    unittest.main()
