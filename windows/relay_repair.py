"""Independent repair entry for RelayHarbor standalone v3.

Does not open the WPF main window and never uses process-name matching.
Read-only inspection is the default. State-changing actions require explicit
flags; restore-network restores our system-proxy record and stops only
verified own orphan core instances belonging to this v3 data root.
"""
import argparse
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import recovery
import standalone
import system_proxy


def data_root_default(value=None):
    if value:
        return Path(value)
    env = os.environ.get('RH_STANDALONE_DATA')
    if env:
        return Path(env)
    base = os.environ.get('LOCALAPPDATA') or str(Path.home())
    return Path(base) / 'RelayHarbor' / 'v3'


def make_proxy(data_root, protector):
    return system_proxy.SystemProxyController(
        system_proxy.default_adapter(), protector, data_root)


def run_action(data_root, action, *, confirm=False, protector=None):
    data_root = Path(data_root)
    protector = protector or standalone.dpapi_protect
    proxy_ctl = make_proxy(data_root, protector)
    if action == 'inspect':
        return recovery.inspect_recovery(data_root, protector, proxy_ctl)
    if action == 'restore_network':
        if confirm is not True:
            raise recovery.RecoveryError('恢复联网需要明确确认（--confirm）。')
        return recovery.repair(data_root, protector, proxy_ctl,
                               mode='restore_network', expected_core_sha=standalone.CORE_SHA256)
    if action == 'continue_protection':
        return recovery.repair(data_root, protector, proxy_ctl,
                               mode='continue_protection')
    raise recovery.RecoveryError('未知恢复操作。')


def main(argv=None):
    parser = argparse.ArgumentParser(description='RelayHarbor v3 independent repair entry')
    parser.add_argument('--data-root', default=None,
                        help='v3 data directory (default RH_STANDALONE_DATA or LOCALAPPDATA)')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--inspect', action='store_true',
                       help='read-only recovery status (default)')
    group.add_argument('--restore-network', action='store_true',
                       help='restore owned system proxy, stop verified own orphans, clear journal')
    group.add_argument('--continue-protection', action='store_true',
                       help='keep protection configuration/journal; do not restore network')
    parser.add_argument('--confirm', action='store_true',
                        help='explicit confirmation for restore-network')
    args = parser.parse_args(argv)
    action = ('restore_network' if args.restore_network else
              'continue_protection' if args.continue_protection else 'inspect')
    try:
        result = run_action(data_root_default(args.data_root), action, confirm=args.confirm)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        if action == 'restore_network':
            return 0 if result.get('recovery_complete') else 2
        return 0
    except recovery.RecoveryError as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 2
    except Exception:
        print(json.dumps({'ok': False, 'error': '恢复操作失败，请检查数据目录和本机系统设置。'},
                         ensure_ascii=False))
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
