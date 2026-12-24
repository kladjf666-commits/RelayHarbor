"""Verify Mihomo's residential route before releasing any browser payload."""
import asyncio
import base64
import json
import ipaddress
import re


class Blocked(Exception):
    pass


def route(control):
    """Use the pinned inbound. Old in-memory global configurations can
    continue serving until the user's next normal configuration change."""
    settings = control['call']('/configs')
    if settings['mode'].lower() != 'rule':
        raise Blocked()
    try:
        # Windows v2 keeps the verified listener token in encrypted state.
        if 'pinned_entry' in control:
            entry = control['pinned_entry']
            if not entry:
                raise Blocked()
        else:
            entry = json.loads((control['RUNTIME']/'browser-route.json').read_bytes())
    except FileNotFoundError:
        if control['preference']() != 'global':
            raise Blocked()
        rules = control['call']('/rules')['rules']
        port = int(settings['mixed-port'])
        if len(rules) != 2 or not 0 < port <= 65535 or port == 18758:
            raise Blocked()
        first,last = rules
        if (first['type'].lower() != 'network' or first['payload'].lower() != 'tcp'
                or not re.fullmatch(re.escape(control['PREFIX'])+r'global_(rule|global)_0', first['proxy'])
                or last['type'].lower() != 'match' or last['proxy'] != 'REJECT'):
            raise Blocked()
        return dict(port=port, proxy=first['proxy'])
    tag = entry['proxy']
    tag_pattern = control.get('TAG_PATTERN')
    if not tag_pattern:
        prefix = control.get('PREFIX', '')
        tag_pattern = re.escape(prefix) + r'(?:browser|rule|global)_(?:rule|global)_0'
    if (entry.get('listen') != '127.0.0.1' or entry.get('type') != 'http'
            or not re.fullmatch(r'RelayHarbor-[a-f0-9]{16}',entry.get('name',''))
            or not isinstance(tag,str) or not re.fullmatch(tag_pattern,tag)):
        raise Blocked()
    users = entry.get('users')
    if (not isinstance(users,list) or len(users)!=1 or not isinstance(users[0],dict)
            or not isinstance(users[0].get('username','browser'),str)
            or not users[0].get('username','browser')
            or not isinstance(users[0].get('password'),str) or not users[0].get('password')):
        raise Blocked()
    if (not 0 < entry['port'] <= 65535
            or entry['port'] in (18758, settings.get('mixed-port'), settings.get('port'), settings.get('socks-port'))):
        raise Blocked()
    outbound = control['call']('/proxies/'+tag)
    if (outbound.get('name') != tag or not outbound.get('dialer-proxy')
            or outbound.get('type','').lower() not in ('http','socks5')):
        raise Blocked()
    return entry


def verified(connections, source, host, port, entry):
    for item in connections:
        meta = item['metadata']
        if (meta.get('sourceIP') != '127.0.0.1' or str(meta.get('sourcePort')) != str(source)
                or meta.get('network') != 'tcp'):
            continue
        actual = meta.get('host') or meta.get('destinationIP')
        if (not actual or actual.lower().rstrip('.') != host.lower().rstrip('.')
                or str(meta.get('destinationPort')) != str(port)
                or item.get('chains') != [entry['proxy']]):
            raise Blocked()
        if 'name' in entry:
            if (meta.get('inboundName') != entry['name']
                    or str(meta.get('inboundPort')) != str(entry['port'])
                    or meta.get('specialProxy') != entry['proxy']):
                raise Blocked()
        elif item.get('rule') != 'Network':
            raise Blocked()
        return True
    return False


async def tunnel(control, host, port):
    host = host.encode('idna').decode('ascii')
    if not re.fullmatch(r'[a-zA-Z0-9_.:-]+', host) or not 0 < port <= 65535:
        raise Blocked()
    authority = host
    if ':' in host:
        authority = '[' + str(ipaddress.IPv6Address(host)) + ']'
    target = f'{authority}:{port}'
    entry = await asyncio.to_thread(route, control)
    reader, writer = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', entry['port']), 4)
    try:
        source = writer.get_extra_info('sockname')[1]
        # Never give Clash a browser request body, cookies or ClientHello until
        # the exact TCP connection has been matched to a residential outbound.
        auth = ''
        if 'name' in entry:
            username = entry['users'][0].get('username', 'browser')
            token = base64.b64encode((username+':'+entry['users'][0]['password']).encode()).decode()
            auth = f'Proxy-Authorization: Basic {token}\r\n'
        writer.write(f'CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n{auth}\r\n'.encode('ascii'))
        await writer.drain()
        response = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 8)
        if not re.match(rb'HTTP/1\.[01] 200\b', response):
            raise Blocked()
        # Mihomo acknowledges CONNECT before its outbound handshake finishes.
        for delay in (.12, .22, .35, .5, .75, 1, 1.5, 2, 3, 4):
            await asyncio.sleep(delay)
            if reader.at_eof():
                raise Blocked()
            data = await asyncio.to_thread(control['call'], '/connections')
            if verified(data['connections'], source, host, port, entry):
                if await asyncio.to_thread(route, control) != entry:
                    raise Blocked()
                return reader, writer
        raise Blocked()
    except BaseException:
        writer.close()
        raise
