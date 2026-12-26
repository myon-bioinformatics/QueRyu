"""Raw byte acquisition and storage contract; stdlib unittest, no external HTTP."""
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from queryu import (Cache, CacheIntegrityError, HandlerClient, HTTPStatusError,
                    OfflineMiss, PoliteFetcher, Response, UrllibClient, main)


SOURCE = "https://files.rcsb.org/download/1CRN.cif"
PAYLOAD = b"data_test\nloop_\n_atom_site.Cartn_x\n0.0\n\x00\xff\x80"
MIME = "chemical/x-cif"


class BinaryCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cache = Cache(self.root / "cache")

    def test_original_binary_bytes_are_content_addressed_and_not_html(self):
        entry = self.cache.put_bytes("pdb:1crn", SOURCE, "molecule", 200, PAYLOAD, {}, media_type=MIME)
        self.assertEqual(entry["sha256"], hashlib.sha256(PAYLOAD).hexdigest())
        self.assertEqual(entry["bytes"], len(PAYLOAD))
        self.assertEqual(entry["media_type"], MIME)
        self.assertEqual(entry["format"], "binary")
        self.assertEqual(entry["file"], "blobs/"+entry["sha256"]+".bin.gz")
        self.assertEqual(self.cache.body_bytes(entry), PAYLOAD)
        with self.assertRaisesRegex(CacheIntegrityError, "no HTML snapshot"):
            self.cache.snapshot(entry)
        # Old HTML contract remains byte-for-byte unchanged.
        html = self.cache.put("html", "https://example.test/", "html", 200, b"<p>x</p>", {})
        self.assertTrue(html["file"].endswith(".html.gz"))
        self.assertNotIn("format", html)
        self.assertEqual(self.cache.snapshot(html)["html"], "<p>x</p>")

    def test_same_bytes_share_blob_but_acquisitions_remain_independent(self):
        a = self.cache.put_bytes("a", SOURCE, "molecule", 200, PAYLOAD, {}, media_type=MIME)
        b = self.cache.put_bytes("b", SOURCE, "molecule", 200, PAYLOAD, {}, media_type=MIME)
        self.assertEqual(a["file"], b["file"])
        self.assertEqual(len(list((self.cache.root/"blobs").iterdir())), 1)
        self.assertEqual(len(self.cache.manifest.read_text().splitlines()), 2)

    def test_cache_integrity_fail_closed_without_retry(self):
        entry = self.cache.put_bytes("atom", SOURCE, "molecule", 200, PAYLOAD, {}, media_type=MIME)
        (self.cache.root / entry["file"]).write_bytes(b"corrupted")
        def forbidden(request):
            self.fail("network retry on broken cache")
        off = PoliteFetcher(self.cache, offline=True, client=HandlerClient(forbidden))
        with self.assertRaises(CacheIntegrityError):
            off.get_bytes("atom", SOURCE, "molecule", media_type=MIME)

    def test_roundtrip_binary_and_conditional_get_304(self):
        calls = []
        def handler(req):
            calls.append(req)
            if req.headers.get("If-None-Match"):
                return Response(304)
            return Response(200, content=PAYLOAD, headers={"ETag": '"v1"',
                            "Content-Type": MIME + "; charset=utf-8"})
        f = PoliteFetcher(self.cache, client=HandlerClient(handler), wait=0)
        self.assertEqual(f.get_bytes("atom", SOURCE, "molecule"), PAYLOAD)
        self.assertEqual(f.get_bytes("atom", SOURCE, "molecule", live=True), PAYLOAD)
        self.assertEqual(calls[-1].headers.get("If-None-Match"), '"v1"')
        history = [json.loads(line) for line in self.cache.manifest.read_text().splitlines()]
        self.assertEqual([item["status"] for item in history], [200, 304])
        self.assertEqual(history[0]["media_type"], MIME)
        self.assertEqual(history[1]["format"], "binary")
        self.assertEqual(self.cache.latest()["atom"], history[0])

    def test_offline_restores_bytes_without_any_network_or_decode(self):
        self.cache.put_bytes("atom", SOURCE, "molecule", 200, PAYLOAD, {}, media_type=MIME)
        off = PoliteFetcher(self.cache, offline=True, client=HandlerClient(
            lambda request: self.fail("offline network attempted")))
        self.assertEqual(off.get_bytes("atom", SOURCE, "molecule", live=True), PAYLOAD)
        with self.assertRaises(OfflineMiss):
            off.get_bytes("unknown", SOURCE, "molecule")
        with self.assertRaises(CacheIntegrityError):
            off.get("atom", SOURCE, "molecule")
        with self.assertRaises(CacheIntegrityError):
            off.get_bytes("atom", "https://example.test/other", "molecule")
        with self.assertRaises(CacheIntegrityError):
            off.get_bytes("atom", SOURCE, "other-group")
        with self.assertRaises(CacheIntegrityError):
            off.get_bytes("atom", SOURCE, "molecule", media_type="text/plain")

    def test_binary_http_error_and_size_limit_never_write(self):
        for status in (404, 503):
            f = PoliteFetcher(self.cache, client=HandlerClient(lambda _: Response(status)), wait=0)
            with self.subTest(status=status), self.assertRaises(HTTPStatusError):
                f.get_bytes("missing", SOURCE, "molecule")
        oversized = PoliteFetcher(self.cache, client=HandlerClient(
            lambda _: Response(200, content=b"x" * 9)), wait=0)
        with self.assertRaisesRegex(ValueError, "max_bytes"):
            oversized.get_bytes("too-big", SOURCE, "molecule", max_bytes=8)
        self.assertFalse(self.cache.manifest.exists())

    def test_reject_invalid_mime_source_and_limits_before_network(self):
        f = PoliteFetcher(self.cache, client=HandlerClient(
            lambda _: self.fail("invalid request must not send HTTP")), wait=0)
        for url in ("http://example.com/x", "https://user:pw@example.com/", "https://example.com/x#part"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                f.get_bytes("atom", url, "molecule")
        for max_bytes in (0, True, 64*1024*1024+1):
            with self.subTest(max_bytes=max_bytes), self.assertRaises(ValueError):
                f.get_bytes("atom", SOURCE, "molecule", max_bytes=max_bytes)
        with self.assertRaises(ValueError):
            f.get_bytes("atom", SOURCE, "molecule", media_type="text/plain; charset=utf-8")
        with self.assertRaises(TypeError):
            self.cache.put_bytes("x", SOURCE, "molecule", 200, "unicode", {})
        self.assertFalse(self.cache.manifest.exists())

    def test_actual_urllib_reader_bounds_payload(self):
        class Stream:
            status = 200
            headers = {}
            def __init__(self):
                self.data = b"0123456789"
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, count=-1): return self.data[:count]
            def geturl(self): return SOURCE
        class Opener:
            def open(self, request, timeout): return Stream()
        with self.assertRaisesRegex(ValueError, "max_bytes"):
            UrllibClient(opener=Opener()).get(SOURCE, max_bytes=4)
        self.assertEqual(UrllibClient(opener=Opener()).get(SOURCE, max_bytes=12).content,
                         b"0123456789")

    def test_cli_exports_cached_bytes_without_overwriting(self):
        self.cache.put_bytes("atom", SOURCE, "molecule", 200, PAYLOAD, {}, media_type=MIME)
        output = self.root / "restored.cif"
        argv = ["blob", SOURCE, "--key", "atom", "--group", "molecule", "--cache", str(self.cache.root),
                "--out", str(output), "--offline", "--media-type", MIME]
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(main(argv), 0)
        self.assertEqual(output.read_bytes(), PAYLOAD)
        receipt = json.loads(stdout.getvalue())
        self.assertEqual((receipt["schema"], receipt["network_requests"]), ("queryu-blob/1", 0))
        self.assertEqual(receipt["sha256"], hashlib.sha256(PAYLOAD).hexdigest())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(argv), 2)
        self.assertEqual(output.read_bytes(), PAYLOAD)


if __name__ == "__main__":
    unittest.main()
