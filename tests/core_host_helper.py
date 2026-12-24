"""Test helper: run CoreHost in a throwaway host process and announce its state."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'windows'))
import core_host


def write_state(path, state):
    target = Path(path)
    temporary = target.with_name(target.name + '.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    os.replace(str(temporary), str(target))


def process_ownership(host):
    """Measure the live child before the harness terminates this host."""
    powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    command = ('(Get-CimInstance Win32_Process -Filter "ProcessId={}" '
               '-ErrorAction Stop).ParentProcessId').format(host.pid)
    parent = subprocess.check_output(
        [str(powershell), '-NoProfile', '-NonInteractive', '-Command', command],
        timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    member = ctypes.c_int()
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    if not kernel.IsProcessInJob(ctypes.c_void_p(host.process_handle),
                                 ctypes.c_void_p(host.job_handle), ctypes.byref(member)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(parent.strip()), bool(member.value)


def main(argv):
    core_path, sha256, version, work_root, state_file = argv[:5]
    port = int(argv[5]) if len(argv) > 5 else 0
    host = core_host.CoreHost(
        core_path, sha256, version, work_root=work_root, port=port,
        startup_timeout=8.0, stop_timeout=3.0)
    try:
        host.start()
    except Exception as exc:
        write_state(state_file, {
            'phase': 'error', 'host_pid': os.getpid(),
            'error': type(exc).__name__ + ': ' + str(exc), 'details': host.describe()})
        return 1
    state = host.describe()
    state['host_pid'] = os.getpid()
    try:
        state['owned_core_parent_pid'], state['in_own_job'] = process_ownership(host)
    except Exception as exc:
        host.stop()
        write_state(state_file, {'phase': 'error', 'error': str(exc)})
        return 1
    state['owner'] = (os.environ.get('USERDOMAIN', '') + '\\' +
                      os.environ.get('USERNAME', '')).strip('\\')
    state['phase'] = 'running'
    write_state(state_file, state)
    try:
        while True:
            time.sleep(1)
    finally:
        host.stop()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
