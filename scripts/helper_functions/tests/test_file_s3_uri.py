import unittest
from types import SimpleNamespace
from unittest import mock

from sevenbridges.errors import SbgError

from helper_functions import helper_functions as hf

SIG = "?X-Amz-Signature=abc&X-Amz-Expires=60"


class TestS3RootFromDownloadUrl(unittest.TestCase):
    def test_virtual_host_without_prefix(self):
        url = "https://my-bucket.s3.us-east-1.amazonaws.com/data/a.cram" + SIG
        self.assertEqual(
            hf.s3_root_from_download_url(url, "data/a.cram"), ("my-bucket", "")
        )

    def test_virtual_host_with_prefix(self):
        url = "https://my-bucket.s3.amazonaws.com/vol/prefix/data/a.cram" + SIG
        self.assertEqual(
            hf.s3_root_from_download_url(url, "data/a.cram"),
            ("my-bucket", "vol/prefix"),
        )

    def test_path_style(self):
        url = "https://s3.us-east-1.amazonaws.com/my-bucket/prefix/a.cram" + SIG
        self.assertEqual(
            hf.s3_root_from_download_url(url, "a.cram"), ("my-bucket", "prefix")
        )

    def test_url_encoded_key(self):
        url = "https://my-bucket.s3.amazonaws.com/p/my%20file%2B1.idat" + SIG
        self.assertEqual(
            hf.s3_root_from_download_url(url, "my file+1.idat"), ("my-bucket", "p")
        )

    def test_location_with_leading_slash(self):
        url = "https://my-bucket.s3.amazonaws.com/p/a.cram" + SIG
        self.assertEqual(hf.s3_root_from_download_url(url, "/a.cram"), ("my-bucket", "p"))

    def test_non_s3_host(self):
        url = "https://storage.googleapis.com/my-bucket/a.cram" + SIG
        self.assertIsNone(hf.s3_root_from_download_url(url, "a.cram"))

    def test_key_not_ending_with_location(self):
        url = "https://my-bucket.s3.amazonaws.com/p/b.cram" + SIG
        self.assertIsNone(hf.s3_root_from_download_url(url, "a.cram"))

    def test_partial_name_match_is_rejected(self):
        """key 'p/xa.cram' ends with 'a.cram' but not at a folder boundary"""
        url = "https://my-bucket.s3.amazonaws.com/p/xa.cram" + SIG
        self.assertIsNone(hf.s3_root_from_download_url(url, "a.cram"))


def make_file(volume, location, url=None, error=None):
    file = mock.Mock()
    file.storage = SimpleNamespace(type="VOLUME", volume=volume, location=location)
    if error:
        file.download_info.side_effect = error
    else:
        file.download_info.return_value = SimpleNamespace(url=url)
    return file


class TestFileS3Uri(unittest.TestCase):
    def test_builds_uri_and_resolves_each_volume_once(self):
        cache = {}
        first = make_file(
            "owner/vol", "data/a.cram",
            "https://my-bucket.s3.amazonaws.com/pre/data/a.cram" + SIG,
        )
        second = make_file("owner/vol", "data/b.cram")

        self.assertEqual(hf.file_s3_uri(first, cache), "s3://my-bucket/pre/data/a.cram")
        self.assertEqual(hf.file_s3_uri(second, cache), "s3://my-bucket/pre/data/b.cram")
        second.download_info.assert_not_called()
        self.assertEqual(cache, {"owner/vol": ("my-bucket", "pre")})

    def test_no_prefix(self):
        file = make_file(
            "owner/vol", "a.cram", "https://my-bucket.s3.amazonaws.com/a.cram" + SIG
        )
        self.assertEqual(hf.file_s3_uri(file, {}), "s3://my-bucket/a.cram")

    def test_platform_file_is_blank(self):
        file = mock.Mock()
        file.storage = SimpleNamespace(type="PLATFORM", volume=None, location=None)
        self.assertEqual(hf.file_s3_uri(file, {}), "")
        file.download_info.assert_not_called()

    def test_failed_lookup_is_cached_as_blank(self):
        cache = {}
        bad = make_file("owner/dead", "a.cram", error=SbgError(message="not found"))
        other = make_file("owner/dead", "b.cram")

        with mock.patch("sys.stderr"):
            self.assertEqual(hf.file_s3_uri(bad, cache), "")
        self.assertEqual(hf.file_s3_uri(other, cache), "")
        other.download_info.assert_not_called()
        self.assertEqual(cache, {"owner/dead": None})


class TestCheckReadable(unittest.TestCase):
    def _file(self, error=None):
        file = mock.Mock()
        if error:
            file.download_info.side_effect = error
        else:
            file.download_info.return_value = SimpleNamespace(
                url="https://my-bucket.s3.amazonaws.com/a.cram" + SIG
            )
        return file

    @mock.patch.object(hf.requests, "get")
    def test_partial_content_is_ok_and_requests_one_byte(self, get):
        get.return_value = SimpleNamespace(status_code=206, close=lambda: None)

        self.assertEqual(hf.check_readable(self._file()), "OK")
        self.assertEqual(get.call_args.kwargs["headers"], {"Range": "bytes=0-0"})

    @mock.patch.object(hf.requests, "get")
    def test_full_content_is_ok(self, get):
        get.return_value = SimpleNamespace(status_code=200, close=lambda: None)
        self.assertEqual(hf.check_readable(self._file()), "OK")

    @mock.patch.object(hf.requests, "get")
    def test_dead_link_returns_status(self, get):
        get.return_value = SimpleNamespace(status_code=404, close=lambda: None)
        self.assertEqual(hf.check_readable(self._file()), "404")

    @mock.patch.object(hf.requests, "get")
    def test_api_error(self, get):
        result = hf.check_readable(self._file(error=SbgError(message="no access")))
        self.assertEqual(result, "api error")
        get.assert_not_called()

    @mock.patch.object(hf.requests, "get")
    def test_request_error(self, get):
        get.side_effect = hf.requests.ConnectionError()
        self.assertEqual(hf.check_readable(self._file()), "request error")


if __name__ == "__main__":
    unittest.main()
