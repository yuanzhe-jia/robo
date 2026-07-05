import json
import tempfile
import time
import unittest
from pathlib import Path

from robo_advisor.cache import load_json_cache, save_json_cache


class CacheTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._cache_dir = Path(self._tmpdir)

    def tearDown(self):
        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_save_and_load_roundtrip(self):
        records = [{"ts_code": "000001.SZ", "close": 12.0}]
        save_json_cache("test_data", records, cache_dir=self._cache_dir)
        loaded = load_json_cache("test_data", max_age_seconds=60, cache_dir=self._cache_dir)
        self.assertEqual(loaded, records)

    def test_missing_cache_returns_none(self):
        result = load_json_cache("nonexistent", cache_dir=self._cache_dir)
        self.assertIsNone(result)

    def test_expired_cache_returns_none(self):
        records = [{"a": 1}]
        save_json_cache("old", records, cache_dir=self._cache_dir)
        path = self._cache_dir / "old.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["_ts"] = time.time() - 999999
        path.write_text(json.dumps(data), encoding="utf-8")
        result = load_json_cache("old", max_age_seconds=60, cache_dir=self._cache_dir)
        self.assertIsNone(result)

    def test_corrupted_json_returns_none(self):
        path = self._cache_dir / "bad.json"
        path.write_text("not valid json {{{", encoding="utf-8")
        result = load_json_cache("bad", cache_dir=self._cache_dir)
        self.assertIsNone(result)

    def test_cache_directory_auto_created(self):
        nested = self._cache_dir / "sub" / "dir"
        records = [{"x": 42}]
        save_json_cache("nested_test", records, cache_dir=nested)
        self.assertTrue((nested / "nested_test.json").exists())
        loaded = load_json_cache("nested_test", max_age_seconds=60, cache_dir=nested)
        self.assertEqual(loaded, records)

    def test_unicode_records_preserved(self):
        records = [{"name": "平安银行", "industry": "银行"}]
        save_json_cache("unicode", records, cache_dir=self._cache_dir)
        loaded = load_json_cache("unicode", max_age_seconds=60, cache_dir=self._cache_dir)
        self.assertEqual(loaded[0]["name"], "平安银行")


if __name__ == "__main__":
    unittest.main()
