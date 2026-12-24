"""Check offline TUN proof captured from the guest, without requiring admin."""
import argparse
from pathlib import Path
import hashlib
import json
import re
import sys
from zipfile import BadZipFile, ZipFile


def require(ok, hint):
    if not ok:
        raise ValueError(hint)


def verify(result, kit):
    def read(name):
        return (result / name).read_text(encoding="utf-8-sig")

    def hash_file(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    audit = read("audit.log")
    events = [line.split(" ", 1)[-1] for line in audit.splitlines()]
    with ZipFile(kit / "T12.zip") as z:
        name = "t12_guest.ps1"
        require(z.namelist().count(name) == 1 and z.getinfo(name).file_size < 65536,
                "missing or invalid guest script")
        script = z.read(name)
        require(script == (kit / name).read_bytes(), "guest script does not match archive")
    extended = b"Test-LiveStop" in script
    stages = ["BASELINE_OK", "INSTALLED", "CLIENT_FINISHED rc=0", "CLIENT_DROPPED", "RESTART_CHECK_OK"]
    if extended:
        stages.insert(1, "INVALID_HASH_DENIED")
        stages.extend(["LIVE_STOP_CLEAN", "LIVE_RESTART_OK", "APP_PATH_ABA_OK"])
    require(events and re.fullmatch(r"BEGIN build=[0-9]+", events[0])
            and events[1:] == stages + ["REMOVED", "LAB_NETWORK_STATE_MATCH"], "guest lifecycle incomplete")
    before = json.loads(read("network-before.json"))
    after = json.loads(read("network-after.json"))
    require(set(before) == {"routes", "dns", "proxy", "interfaces", "services", "firewall"},
            "missing baseline category")
    require(all(re.fullmatch(r"(?:[0-9A-F]{2}-){31}[0-9A-F]{2}", v) for v in before.values()),
            "malformed digest")
    require(before == after, "network differences")
    # Match whole service events, never success strings inside a core log line.
    lines = [re.sub(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", "", line)
             for line in read("service.log").splitlines()]
    flow = [line for line in lines if not line.startswith("CORE ")]
    ids = [line.split()[1] for line in flow if re.fullmatch(r"ADAPTER_UP [0-9a-f]{32}", line)]
    count = 4 if extended else 2
    require(len(ids) == len(set(ids)) == count, "missing or duplicate TUN runs")
    first, dropped = ids[:2]

    def start(run):
        return ["AUTH_OK RH03P", "CORE_STARTED", f"ADAPTER_UP {run}", "TUN_ADDRESSES v4=True v6=True"]

    actual = [re.sub(r"^CORE_STARTED pid=[1-9][0-9]*$", "CORE_STARTED", line) for line in flow]
    expected = [
        "SERVICE_READY", *start(first),
        *(f"SINK_{kind} {first}" for kind in ("TCP4", "TCP6", "UDP", "DNS")),
        "CLIENT_ACK=True v4=1 v6=1 udp=1 dns=1 unexpected=0", "OWNED_CORE_STOPPED",
        *start(dropped), f"SINK_TCP4 {dropped}", f"OWNER_LOST {dropped}",
        "OWNED_CORE_STOPPED", "SERVICE_READY", "AUTH_OK RH03S",
    ]
    if extended:
        live, app = ids[2:]
        expected.extend([
            *start(live), f"SINK_TCP4 {live}", f"LIVE_TCP_CONFIRMED {live}", f"SERVICE_STOP_LIVE {live}",
            "OWNED_CORE_STOPPED", "SERVICE_READY", "AUTH_OK RH03S",
            *start(app), f"SINK_TCP4 {app}", f"SINK_APP {app}", f"SINK_TCP4 {app}",
            f"SINK_TCP4 {app}", f"SINK_APP {app}", "PATH_MATCHES 2",
            "CLIENT_ACK=True v4=3 v6=0 udp=0 dns=0 unexpected=0", "OWNED_CORE_STOPPED",
        ])
    require(actual == expected, "incomplete or out-of-order service, traffic or cleanup events")
    require(sum(bool(re.fullmatch(r"CORE_STARTED pid=[1-9][0-9]*", line)) for line in flow) == count,
            "missing core PID")
    return {"request_id": ids[0], "disconnected_client_id": ids[1], "build": events[0].split("=")[1],
            "additional_sessions": dict(zip(("live_stop", "app_path_ABA"), ids[2:])),
            "network_digest_matches": sorted(before),
            "echoes": ["tcp4", "tcp6", "udp4", "dns4-nxdomain"], "blocked_port_echo_received": False,
            "kit_sha256": hash_file(kit / "T12.zip"),
            "scope": "isolated synthetic addresses only, not production routing"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("result", type=Path)
    parser.add_argument("kit", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.result, args.kit), ensure_ascii=True, indent=2))
    except (BadZipFile, ValueError, OSError, KeyError, TypeError) as exc:
        print(f"Incomplete: {exc}", file=sys.stderr)
        sys.exit(1)
