"""Numbered F01-F03 loopback probes against a selected packaged backend."""
import contextlib
import json
from pathlib import Path
import socket
import socketserver
import sys
import tempfile
import time
from unittest.mock import patch


def run(pkg, output):
    sys.path[:0] = [str(pkg), str(Path(__file__).resolve().parent)]
    import standalone
    import test_standalone as base
    import test_t06 as net
    assert Path(standalone.__file__).resolve().parent == pkg

    class Front(net.T06ForwardHandler):
        def handle(self):
            if getattr(self.server, 'offline', False):
                self.server.denials += 1
                return
            return super().handle()

    with contextlib.ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        origin = base.StaticServer(base.TargetHandler)
        a, b, home = [base.StaticServer(Front, marker=m) for m in 'ABH']
        port = origin.server_address[1]
        for server in (origin, a, b, home):
            server.target_port = port
            server.echo_port = home.server_address[1]
            server.denials = 0
            base.start_server(server)
            stack.callback(server.close)
        dns = socketserver.UDPServer(('127.0.0.1', 0), net.FixtureDNS)
        base.start_server(dns)
        stack.callback(base.t03.close_server, dns)
        src = root / 'local.yaml'
        src.write_text(
            'proxies:\n'
            '- {name: A, type: http, server: 127.0.0.1, port: %d}\n'
            '- {name: B, type: http, server: 127.0.0.1, port: %d}\n'
            'rules:\n- MATCH,A\n'
            'dns:\n  enable: true\n  use-system-hosts: false\n'
            '  nameserver: ["127.0.0.1:%d"]\n' %
            (a.server_address[1], b.server_address[1], dns.server_address[1]), encoding='utf8')
        profile = root / 'profile'
        profile.mkdir()
        (profile / 'prefs.js').write_bytes(b'')
        ff = root / 'firefox.exe'
        ff.touch()
        s = standalone.StandaloneSession(pkg / 'mihomo' / 'mihomo-windows-amd64-v1.exe',
                                         data_root=root / 'v3', fetcher=net.NoNetworkFetcher())
        stack.callback(s.close)
        assert s.import_local(src)['status'] == 'imported'
        assert not s.set_front('A')['error']
        assert not s.save_residential({'type':'http', 'server':'127.0.0.1',
                                       'port':home.server_address[1]})['error']
        assert not s.save_app(str(ff), 'residential', directory=str(profile))['error']
        assert not s.set_residential(True, 'global')['error']
        state = s.connect(0)
        assert state['connected'], state.get('error')
        gate = state['firefox']['port']
        start = time.monotonic_ns()
        now = lambda: (time.monotonic_ns()-start)//1000
        results = []
        hops = (a, b, home)
        def probe(phase, expected):
            key = '%s-%d-%s' % (case, cycle, phase)
            path = '/probe?id=' + key
            count = len(origin.records)
            previous = [len(n.requests) for n in hops]
            stamp = now()
            try:
                header = net.t06_proxy_get(gate, port, 'p.test', path)[0]
                success = header.startswith('HTTP/1.1 200')
            except OSError:
                success = False
            end = now()
            hits = origin.records[count:]
            observed = ''.join(n.marker for n, old in zip(hops,previous) if len(n.requests)>old)
            assert success == bool(expected) and len(hits) == int(success), (key, observed, len(hits))
            assert observed == expected, (key, expected, observed)
            if success:
                assert hits[0]['path'].endswith(path) and hits[0]['via'] == 'H'
            # Always keep an unrelated control request to the same live target.
            with socket.create_connection(('127.0.0.1', port), timeout=3) as ctl:
                ctl.sendall(b'GET /delay HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
                assert b'204' in ctl.recv(1024)
            row['samples'].append(dict(id=key, start_us=stamp, end_us=end, route=observed or 'reject',
                                        hits=len(hits), control=True))

        load = s.api.load_config
        front = 'A'
        for case in ('F01', 'F02', 'F03'):
            for cycle in range(1,4):
                row = dict(case=case, cycle=cycle, samples=[])
                probe('before',front+'H')
                row['trigger_us'] = now()
                if case == 'F01':
                    a.offline = True
                    old = a.denials
                    try:
                        probe('during','')
                        assert a.denials > old
                    finally:
                        a.offline = False
                else:
                    change = 'B' if front == 'A' else 'A'
                    def wrapped(payload, **kw):
                        if len(row['samples']) == 1:
                            assert s._firefox_gate.pinned is None
                            probe('during','')
                            if case == 'F03':
                                raise TimeoutError('fixture load interrupted')
                        return load(payload, **kw)
                    with patch.object(s.api,'load_config',side_effect=wrapped):
                        status = s.set_front(change)
                    assert status['connected'] and status['firefox']['verified'], case
                    assert bool(status['error']) == (case=='F03')
                    if case=='F02':
                        front=change
                    assert status['front']==front
                assert len(row['samples']) == 2
                row['detection_us'] = row['samples'][1]['end_us']
                probe('after',front+'H')
                before, during, after = row['samples']
                row['unsampled_us'] = during['start_us']-before['end_us']+after['start_us']-during['end_us']
                results.append(row)
                print(case,cycle,'OK',flush=True)
        assert not s.disconnect()['connected']
        output.write_text(json.dumps(results,indent=2),encoding='utf8')


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]))
