import tempfile
import unittest
from pathlib import Path

from subtitle_translation.gui import probe_cache


class ProbeCacheTests(unittest.TestCase):
    def test_fingerprint_invalidates_when_env_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "proj"
            ws = root / "ws"
            proj.mkdir()
            ws.mkdir()
            env_file = proj / ".env"
            env_file.write_text("ASR_ENGINE=parakeet\n", encoding="utf-8")

            cache_file = root / "state" / "probe_cache.json"
            fp1 = probe_cache.compute_env_fingerprint(proj, ws)
            probe_cache.set_cached_probe("env_health", fp1, {"mfa": {"ready": True}}, cache_path=cache_file)

            hit, age = probe_cache.get_cached_probe("env_health", fp1, max_age_sec=60.0, cache_path=cache_file)
            self.assertEqual(hit, {"mfa": {"ready": True}})
            self.assertLess(age, 5.0)

            # Mutate .env -> fingerprint changes -> cache miss
            env_file.write_text("ASR_ENGINE=qwen_asr\nMFA_ENABLED=0\n", encoding="utf-8")
            fp2 = probe_cache.compute_env_fingerprint(proj, ws)
            self.assertNotEqual(fp1, fp2)
            miss, _ = probe_cache.get_cached_probe("env_health", fp2, max_age_sec=60.0, cache_path=cache_file)
            self.assertIsNone(miss)

    def test_prefix_invalidation_persists_across_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache_file = root / "state" / "probe_cache.json"

            probe_cache.set_cached_probe("env_health", "fp-1", {"ok": True}, cache_path=cache_file)
            probe_cache.set_cached_probe("harness_account:antigravity", "fp-1", {"authenticated": True}, cache_path=cache_file)
            probe_cache.set_cached_probe("local_tools", "fp-1", [{"id": "ytdlp"}], cache_path=cache_file)
            probe_cache.invalidate_probe_cache("harness_account:", cache_path=cache_file)

            # Simulate fresh process reading from disk
            probe_cache.reset_memory_cache(cache_file)
            h_miss, _ = probe_cache.get_cached_probe("harness_account:antigravity", "fp-1", cache_path=cache_file)
            env_hit, _ = probe_cache.get_cached_probe("env_health", "fp-1", cache_path=cache_file)
            tools_hit, _ = probe_cache.get_cached_probe("local_tools", "fp-1", cache_path=cache_file)
            self.assertIsNone(h_miss)
            self.assertEqual(env_hit, {"ok": True})
            self.assertEqual(tools_hit, [{"id": "ytdlp"}])


if __name__ == "__main__":
    unittest.main()
