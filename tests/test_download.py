import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import app.index.status as status
from app.ingest import sebi

FILE = b"%PDF" + bytes(range(256)) * 2000


@pytest.fixture
def server(monkeypatch):
    """Sends at most 200,000 bytes per connection, like SEBI's server did for circular 97343."""
    monkeypatch.setattr(sebi, "DELAY", 0)
    seen = []

    class Handler(BaseHTTPRequestHandler):
        ranges = True

        def do_GET(self):
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1]) if self.ranges else 0
            seen.append(start)
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(FILE) - start))
            self.end_headers()
            self.wfile.write(FILE[start:start + 200_000])

        def log_message(self, *args):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/a.pdf", seen, Handler
    srv.shutdown()


def test_cut_download_continues_where_it_stopped(server):
    url, seen, _ = server
    assert sebi.download(url) == FILE
    assert len(seen) == 3 and seen[0] == 0 and seen == sorted(set(seen))


def test_incomplete_file_is_never_returned(server):
    url, _, handler = server
    handler.ranges = False
    with pytest.raises(IOError):
        sebi.download(url, tries=2)


def test_pdf_text_is_read_once_and_again_if_the_pdf_changes(monkeypatch, tmp_path):
    pdf = tmp_path / "1.pdf"
    pdf.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(status, "TEXT_DIR", tmp_path / "text")
    monkeypatch.setattr(status, "extract_pages", lambda p: calls.append(p) or [(1, "नमस्ते text")])
    rec = {"id": "1", "pdf_path": str(pdf)}
    first = status.cached_pages(rec)
    assert [tuple(p) for p in status.cached_pages(rec)] == first and len(calls) == 1
    later = (tmp_path / "text" / "1.json").stat().st_mtime + 10
    os.utime(pdf, (later, later))
    status.cached_pages(rec)
    assert len(calls) == 2
