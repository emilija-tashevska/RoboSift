"""Serve one owner's workspace from a private Docker host."""
import base64
import binascii
import functools
import hmac
import os
from pathlib import Path
from urllib.parse import urlsplit

import server


class PrivateHandler(server.Handler):
    def parse_request(self):
        if not super().parse_request():
            return False
        if not self.local_host():
            self.send_error(403)
            return False
        auth = self.server.owner_credentials
        if auth is not None:
            scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
            try:
                value = base64.b64decode(supplied, validate=True)
            except (ValueError, binascii.Error):
                value = b""
            if scheme.lower() != "basic" or not hmac.compare_digest(auth, value):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Private training workspace"')
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return False
        return True

    def local_host(self):
        if self.server.public_origin:
            return self.headers.get("Host") == urlsplit(self.server.public_origin).netloc
        return super().local_host()

    def local_origin(self):
        return self.server.public_origin or super().local_origin()


def configure_owner(public_origin):
    if not public_origin:
        return None
    parsed = urlsplit(public_origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment or parsed.netloc.endswith(":")):
        raise ValueError("Use an HTTPS origin, such as https://your-workspace.example, with no path.")
    # Initialize once so a missing or empty secret cannot expose an HTTPS workspace.
    secret = os.environ.get("ROBOSIFT_OWNER_PASSWORD", os.environ.get("TAKECHECK_OWNER_PASSWORD", ""))
    if len(secret) < 16 or "\n" in secret or "\r" in secret:
        raise ValueError("Set a private owner password of at least 16 characters before enabling HTTPS access.")
    return ("owner:" + secret).encode()


def serve():
    port = int(os.environ.get("PORT", "8766"))
    origin = os.environ.get("ROBOSIFT_PUBLIC_ORIGIN", os.environ.get("TAKECHECK_PUBLIC_ORIGIN", "")).rstrip("/")
    credentials = configure_owner(origin)
    bundle = server.core.ROOT / "bundled-reports"
    if bundle.is_dir():
        state = Path("/state")
        mounts = Path("/proc/self/mountinfo").read_text().splitlines()
        mounts = [line.split(" - ", 1)[1].split()[0] for line in mounts if line.split()[4] == "/state"]
        if not mounts or mounts[-1] in {"tmpfs", "ramfs", "overlay"}:
            raise ValueError("Mount a durable Docker volume at /state to keep the spending ledger and recordings.")
        ledger = Path(os.environ.get("ROBOSIFT_BUDGET_DB", os.environ.get("TAKECHECK_BUDGET_DB", ""))).resolve()
        if state not in ledger.parents:
            raise ValueError("Keep the spending ledger on the /state volume.")
        reports = state / "reports"
        reports.mkdir(mode=0o700, exist_ok=True)
        for report in bundle.iterdir():
            link = reports / report.name
            if not report.is_dir():
                continue
            if link.is_symlink() and link.readlink() != report:
                # The pinned demo lives in the read-only image. Relink it across
                # installation path changes; user-generated reports are directories.
                temporary = link.with_suffix(".link")
                temporary.unlink(missing_ok=True)
                temporary.symlink_to(report, target_is_directory=True)
                temporary.replace(link)
            elif not link.exists():
                link.symlink_to(report, target_is_directory=True)
    handler = functools.partial(PrivateHandler, directory=str(server.core.SITE))
    # Only the image has this read-only asset directory. Compose publishes the
    # container port on the host's loopback interface for a private SSH tunnel.
    bind = "0.0.0.0" if bundle.is_dir() else "127.0.0.1"
    with server.ThreadingHTTPServer((bind, port), handler) as app:
        app.public_origin = origin
        app.owner_credentials = credentials
        print(f"Private workspace listening on port {port}.", flush=True)
        app.serve_forever()


if __name__ == "__main__":
    serve()
