"""Pack the verified portable Windows distribution from a clean build."""
from pathlib import Path
import argparse
import subprocess
import hashlib
import json
import zipfile

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / 'build'
VERSION = '1.2.1'
APP = BUILD / f'RelayHarbor-{VERSION}'
OUT = BUILD / 'releases' / 'windows' / VERSION / f'RelayHarbor-{VERSION}-Windows-x64.zip'


def pack():
    manifest = json.loads((APP / 'package.json').read_text(encoding='utf-8-sig'))
    if manifest['version'] != VERSION or manifest['edition'] != 'windows-standalone':
        raise ValueError('Unexpected version')
    paths = {item['path']: item for item in manifest['files']}
    actual = {p.relative_to(APP).as_posix() for p in APP.rglob('*') if p.is_file()}
    required = {'RelayHarbor.exe', 'Updater.exe', 'RelayHarbor.Tun.exe', 'runtime/python.exe',
                'Xray-windows-64.zip', 'VERSION.txt', 'mihomo/mihomo-windows-amd64-v1.exe'}
    if not required <= paths.keys() or actual != set(paths) | {'package.json'}:
        raise ValueError('Incomplete or dirty build')
    if any(name.endswith(('.bin', '.log', '.key', '.yaml', '.yml', '.path', '.jks', '.pyc'))
           or (name.endswith('.json') and name != 'package.json') for name in actual):
        raise ValueError('Unexpected local data in build')
    if any(name.startswith('test/') or name.startswith('RelayHarbor.Test') for name in actual):
        raise ValueError('Unexpected test fixture in distribution')
    OUT.parent.mkdir(parents=True, exist_ok=True)
    prefix = APP.name + '/'
    temp = OUT.with_suffix('.zip.part')
    with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for name in sorted(actual):
            method = zipfile.ZIP_STORED if name.endswith('.zip') else zipfile.ZIP_DEFLATED
            z.write(APP / name, prefix + name, compress_type=method)
        for name in ('THIRD-PARTY.md', 'licenses/GPL-3.0.txt', 'licenses/WinGet-MIT.txt'):
            z.write(HERE / name, prefix + name)
        z.write(HERE / 'README.md', prefix + 'README.md')
    with zipfile.ZipFile(temp) as z:
        if z.testzip() is not None:
            raise ValueError('ZIP integrity check failed')
        for name, item in paths.items():
            data = z.read(prefix + name)
            if len(data) != item['bytes'] or hashlib.sha256(data).hexdigest() != item['sha256']:
                raise ValueError('Manifest mismatch: ' + name)
        print(len(paths), 'hashes checked,', len(z.namelist()), 'files')
    # Never leave an earlier build's signature next to a newly generated ZIP.
    OUT.with_name(OUT.name + '.sig').unlink(missing_ok=True)
    temp.replace(OUT)
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    (OUT.parent / 'SHA256SUMS.txt').write_bytes(f'{digest}  {OUT.name}\n'.encode('ascii'))
    print(digest, OUT.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sign', action='store_true', help='Sign with the pinned Windows user release key')
    args = parser.parse_args()
    pack()
    if args.sign:
        subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'RemoteSigned', '-File', str(HERE / 'sign-update.ps1'),
                        '-Package', str(OUT)], check=True)
