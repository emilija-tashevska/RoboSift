"""Seeking in a recording needs partial responses from the local server."""
import functools
import http.client
import threading
from http.server import ThreadingHTTPServer

import pytest

import server

DATA = bytes(range(256)) * 4


@pytest.fixture
def get(tmp_path):
    (tmp_path / "clip.mp4").write_bytes(DATA)
    (tmp_path / "page.html").write_text("page")

    class Quiet(server.Handler):
        def log_message(self, *args):
            pass

    app = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=app.serve_forever, daemon=True).start()

    def request(path, value=None, host=None):
        link = http.client.HTTPConnection("127.0.0.1", app.server_port, timeout=5)
        headers = {"Host": host or f"127.0.0.1:{app.server_port}"}
        if value:
            headers["Range"] = value
        link.request("GET", path, headers=headers)
        reply = link.getresponse()
        return reply.status, reply.getheader("Content-Range"), reply.read()

    yield request
    app.shutdown()
    app.server_close()


@pytest.mark.parametrize("value, start, end", [
    ("bytes=0-", 0, 1023), ("bytes=100-199", 100, 199), ("bytes=1000-9999", 1000, 1023), ("bytes=-24", 1000, 1023)])
def test_returns_the_requested_part(get, value, start, end):
    assert get("/clip.mp4", value) == (206, f"bytes {start}-{end}/1024", DATA[start:end + 1])


def test_part_past_the_end_is_refused(get):
    assert get("/clip.mp4", "bytes=1024-") == (416, "bytes */1024", b"")


@pytest.mark.parametrize("value", [None, "bytes=-", "bytes=9-3", "bytes=0-1,5-6", "items=0-5", "bytes=" + "9" * 5000 + "-"])
def test_other_requests_get_the_whole_file(get, value):
    assert get("/clip.mp4", value) == (200, None, DATA)


def test_only_recordings_are_split_and_host_is_still_checked(get):
    assert get("/page.html", "bytes=0-1")[0] == 200
    assert get("/clip.mp4", "bytes=0-1", host="example.com")[0] == 403
    assert get("/../server.py", "bytes=0-1")[0] == 404
