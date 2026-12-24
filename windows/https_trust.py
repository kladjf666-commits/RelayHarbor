"""Offline public roots for the standalone Windows HTTPS clients."""
import hashlib
from pathlib import Path
import ssl


# Unmodified certifi 2026.10.23. Never trust a replacement PEM from the CWD.
CA_SHA256 = '2ef52ad56b4803e264045c915e55c236cbfa045b84b81efefc218a19eb44bd2b'


def _read_roots():
    try:
        data = Path(__file__).with_name('cacert.pem').read_bytes()
    except OSError:
        return None
    if hashlib.sha256(data).hexdigest() != CA_SHA256:
        return None
    return data.decode('ascii')


BUNDLED_ROOTS = _read_roots()


def client_context():
    # Keep Windows/enterprise trust and Python's hostname and chain checks.
    context = ssl.create_default_context()
    if BUNDLED_ROOTS:
        context.load_verify_locations(cadata=BUNDLED_ROOTS)
    return context
