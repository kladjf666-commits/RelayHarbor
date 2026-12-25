"""Versioned, atomic subscription storage. Only ciphertext is written to disk."""

import json
import os
from pathlib import Path
import subprocess
import tempfile

from core_host import CoreError

MAX_BYTES = 31 * 1024 * 1024
MAX_PROFILES = 32


class Catalog:
    def __init__(self, root, helper, test_key=None):
        self.root = root
        self.path = root / 'catalog.sealed'
        self.helper = helper
        self.test_key = test_key

    def _crypt(self, operation, data):
        args = [str(self.helper), operation]
        if self.test_key is not None:
            args.append('--test-key')
            data = self.test_key + data
        try:
            return subprocess.run(args, input=data, check=True, capture_output=True,
                                  timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            raise CoreError('无法访问加密订阅。请检查钥匙串和本机数据目录。') from None

    def load(self, normalize):
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return {}, None, {}
        try:
            with os.fdopen(fd, 'rb') as source:
                encrypted = source.read(MAX_BYTES + 65)
            if len(encrypted) > MAX_BYTES + 64:
                raise ValueError
            value = json.loads(self._crypt('open', encrypted))
            if value['schema'] != 1 or len(value['records']) > MAX_PROFILES:
                raise ValueError
            records = value['records']
            active = value['active']
            if (active is None and records) or (active is not None and active not in records):
                raise ValueError
            for record in records.values():
                record['model'] = normalize(record['model'])
            settings = value.get('settings', {})
            if not isinstance(settings, dict):
                raise ValueError
            return records, active, settings
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise CoreError('订阅存档无法读取，原文件已保留。') from None

    def save(self, records, active, settings):
        if len(records) > MAX_PROFILES:
            raise CoreError('最多保存 32 份订阅。')
        raw = {identifier: dict(record, model=record['model'].to_dict())
               for identifier, record in records.items()}
        data = json.dumps({'schema': 1, 'records': raw, 'active': active, 'settings': settings},
                          ensure_ascii=False, allow_nan=False).encode()
        if len(data) > MAX_BYTES:
            raise CoreError('订阅存档超过 31 MiB，请先移除不使用的订阅。')
        encrypted = self._crypt('seal', data)
        path = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.root, prefix='.catalog-', delete=False) as temp:
                path = Path(temp.name)
                temp.write(encrypted)
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(path, self.path)
        except OSError:
            raise CoreError('无法保存订阅存档，原文件已保留。') from None
        finally:
            if path is not None:
                path.unlink(missing_ok=True)
