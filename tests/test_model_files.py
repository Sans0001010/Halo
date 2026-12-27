"""Exercise the opt-in downloader with in-memory fixtures. Never fetch real assets here."""
from contextlib import redirect_stdout
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import model_files as mf


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def fixture(items):
    target = io.BytesIO()
    with tarfile.open(fileobj=target, mode="w:bz2") as archive:
        for name, data in items:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.SYMTYPE
                info.linkname = "not-a-model"
                archive.addfile(info)
            else:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return target.getvalue()


class FakeResponse:
    def __init__(self, body, location=None):
        self.status_code = 302 if location else 200
        self.headers = {"Location":location} if location else {}
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, chunk_size):
        yield self.body

    def raise_for_status(self):
        pass


class ModelFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="halo-model-fixture-")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = self.folder / "Halo" / "models"
        self.items = [("fixture/LICENSE", b"example license"), ("fixture/model.onnx", b"fixture data")]
        self.content = fixture(self.items + [("fixture/unused.py", b"# ignored"), ("../escape", b"ignored")])
        self.meta = {"mock": ("tag", "fixture", 123, len(self.content), sha(self.content))}
        self.sums = {"mock/" + key.split("/")[1]:sha(data) for key, data in self.items}
        p = patch.multiple(mf, PROJECT=self.folder/"code", PACKS=self.meta, EXPECTED=self.sums, ROOT=self.root)
        p.start()
        self.addCleanup(p.stop)
        capture = redirect_stdout(io.StringIO())
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        self.fetch = patch.object(mf, "download", side_effect=self.fake_download)
        self.download = self.fetch.start()
        self.addCleanup(self.fetch.stop)

    def fake_download(self, pack, temp):
        dst = temp/"fixed.tar.bz2"
        with dst.open("xb") as out:
            out.write(self.content)
        return dst

    def test_default_no_writes_no_fetch_and_missing_only(self):
        self.assertEqual(mf.main([]), 1)
        self.assertFalse(self.root.exists())
        self.download.assert_not_called()
        self.assertEqual(mf.main(["--fetch-missing"]), 0)
        self.assertEqual(self.download.call_count, 1)
        before = {p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(len(before), 2)
        self.assertFalse((self.root/"escape").exists())
        self.assertEqual(mf.main(["--fetch-missing"]), 0)
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(before, {p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.root.rglob("*") if p.is_file()})

    def test_unexpected_existing_file_not_replaced(self):
        dest = self.root/"mock"/"model.onnx"
        dest.parent.mkdir(parents=True)
        dest.write_bytes(b"existing fixture")
        self.assertNotEqual(mf.main(["--fetch-missing"]), 0)
        self.download.assert_not_called()
        self.assertEqual(dest.read_bytes(), b"existing fixture")

    def test_package_mismatch_refused(self):
        self.content += b"changed"
        self.assertEqual(mf.main(["--fetch-missing"]), 2)
        self.assertFalse((self.root/"mock").exists())

    def test_missing_malformed_duplicate_and_link_members_refused(self):
        for entries in (self.items[:1], self.items+[self.items[0]],
                        self.items[:1]+[("fixture/model.onnx",None)],
                        self.items[:1]+[("fixture/model.onnx",b"wrong content")]):
            with self.subTest(count=len(entries)):
                self.content=fixture(entries)
                self.meta["mock"]=("tag","fixture",123,len(self.content),sha(self.content))
                self.assertEqual(mf.main(["--fetch-missing"]), 2)
                self.assertFalse((self.root/"mock").exists())

    def test_https_only_and_restrict_redirects(self):
        api, release = mf.urls("mock")
        self.assertTrue(api.startswith("https://api.github.com/"))
        self.assertTrue(release.startswith("https://github.com/"))
        for url in ("http://github.com/wrong", "https://other.invalid/file", "https://github.com:9000/x"):
            client = Mock()
            client.get.return_value = FakeResponse(b"",url)
            self.assertRaises(ValueError, mf.fetch_one, client, api, self.folder/"out", 4, sha(b"data"))
            self.assertEqual(client.get.call_count,1)
            self.assertTrue(client.get.call_args.kwargs["verify"])
            self.assertFalse(client.get.call_args.kwargs["allow_redirects"])
        client = Mock()
        client.get.side_effect=[FakeResponse(b"", "https://release-assets.githubusercontent.com/test"), FakeResponse(b"data")]
        result=mf.fetch_one(client, api, self.folder/"ok", 4, sha(b"data"))
        self.assertEqual(result.read_bytes(), b"data")
        self.assertEqual(client.get.call_args.kwargs["headers"]["Accept"],"application/octet-stream")

    def test_stream_size_and_checksum(self):
        for i,content in enumerate((b"", b"too much", b"data")):
            with self.subTest(i=i):
                client=Mock()
                client.get.return_value=FakeResponse(content)
                self.assertRaises(ValueError,mf.fetch_one, client, mf.urls("mock")[0], self.folder/str(i),4,sha(b"test"))

    def test_model_root_cannot_be_in_repo(self):
        self.assertRaises(ValueError,mf.inspect_files,mf.PROJECT/"models")


if __name__ == "__main__":
    unittest.main()
