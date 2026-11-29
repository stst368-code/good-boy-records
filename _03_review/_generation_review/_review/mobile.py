"""Simple password-protected HTTP access on the same local network."""
import ipaddress
import hashlib
import hmac
import secrets
import socket
import threading
import time
from .config import password_hash, password_ok
from .util import atomic_text


class StudioDevices:
    """Host-approved Studio control, separate from a listener's login session."""

    lifetime = 30 * 86400

    def __init__(self, config, secret):
        self.config, self.secret = config, secret
        self.path = config.data / 'studio-devices.secret'
        self.lock = threading.Lock()
        if not self.path.exists():
            self._rotate()
        self.epoch = self.path.read_text(encoding='utf-8').strip()
        self.pending = None
        self.attempts = {}

    def _rotate(self):
        self.epoch = secrets.token_hex(32)
        atomic_text(self.path, self.epoch)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def issue(self):
        code = str(secrets.randbelow(900000) + 100000)
        with self.lock:
            self.pending = (hashlib.sha256(code.encode()).digest(), time.monotonic() + 600, 0)
        return {'code': code, 'expires_in': 600}

    def _signature(self, expiry):
        message = '|'.join(('studio', expiry, self.epoch, self.config.values['password_hash']))
        return hmac.new(self.secret, message.encode(), hashlib.sha256).hexdigest()

    def valid(self, token):
        try:
            expiry, signature = token.split('.', 1)
            with self.lock:
                return 0 < int(expiry) - time.time() <= self.lifetime and hmac.compare_digest(signature, self._signature(expiry))
        except (ValueError, AttributeError):
            return False

    def pair(self, code, address):
        from fastapi import HTTPException
        with self.lock:
            clock = time.monotonic()
            history = [stamp for stamp in self.attempts.get(address, []) if stamp > clock - 300]
            if len(history) >= 10:
                raise HTTPException(429, 'Too many pairing attempts; wait five minutes')
            self.attempts[address] = [*history, clock]
            pending = self.pending
            if pending and pending[1] > clock and pending[2] < 10:
                self.pending = (pending[0], pending[1], pending[2] + 1)
                if hmac.compare_digest(pending[0], hashlib.sha256(code.encode()).digest()):
                    self.pending = None
                    self.attempts.pop(address, None)
                    expiry = str(int(time.time()) + self.lifetime)
                    return expiry + '.' + self._signature(expiry)
            raise HTTPException(403, 'Pairing code invalid or expired. Create a new code on the host computer.')

    def revoke(self):
        with self.lock:
            self._rotate()
            self.pending = None


def addresses():
    candidates = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            candidates.add(sock.getsockname()[0])
    except OSError:
        pass
    try:
        candidates.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return sorted(ip for ip in candidates if ipaddress.ip_address(ip).is_private
                  and not ipaddress.ip_address(ip).is_loopback and not ipaddress.ip_address(ip).is_link_local)


def access_code(config):
    path = config.data / "mobile-code.txt"
    if path.is_file():
        value = path.read_text(encoding="utf-8").strip()
        if password_ok(value, config.values["password_hash"]):
            return value
    return None


def enable_http(config):
    # Invoked explicitly by Start-Mobile-Windows.bat / the mobile command.
    # Retain any existing user password. Generate an access code only when
    # no password exists; show it on the host, never to remote visitors.
    original = config.path.read_text(encoding="utf-8") if config.path.exists() else None
    if original:
        backup = config.data / "backups" / "config-before-mobile.json"
        if not backup.exists():
            atomic_text(backup, original)
            try:
                backup.chmod(0o600)
            except OSError:
                pass
    config.values.update(host="0.0.0.0", ssl_certfile="", ssl_keyfile="")
    if not config.values["password_hash"]:
        code = str(secrets.randbelow(900000) + 100000)
        config.values["password_hash"] = password_hash(code)
        path = config.data / "mobile-code.txt"
        atomic_text(path, code + "\n")
        try:
            path.chmod(0o600)
        except OSError:
            pass
    config.validate()
    config.save()
    return access_code(config)


def connection_info(config):
    scheme = "https" if config.values["ssl_certfile"] else "http"
    return {"enabled": not config.local_only,
            "urls": [f"{scheme}://{ip}:{config.values['port']}" for ip in addresses()] if not config.local_only else [],
            "access_code": access_code(config) if not config.local_only else None}
