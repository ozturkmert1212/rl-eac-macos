"""Exercise the real wrapper with a Legendary zipapp and a fake game (no login needed)."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipapp


WRAPPER = Path(__file__).resolve().parents[1] / "rl-wrap.sh"
LEGENDARY = '''
import json, multiprocessing as mp, os, sys
from pathlib import Path

home = Path.home()
with (home / "calls.jsonl").open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
assert mp.get_start_method() == "fork", "Legendary must use fork"
assert "LD_PRELOAD" not in os.environ
assert "LD_LIBRARY_PATH" not in os.environ
assert os.environ["LEGENDARY_CONFIG_PATH"] == str(
    home / ".config/heroic/legendaryConfig/legendary")
q = mp.Queue()
q.put("Queue OK")
assert q.get(timeout=5) == "Queue OK"
q.close()
q.join_thread()

if (home / "fail").exists():
    print("simulated Legendary failure", file=sys.stderr)
    sys.exit(1)
if sys.argv[1] == "update":
    (home / "outdated").unlink()
elif (home / "outdated").exists():
    print("game is out of date", file=sys.stderr)
    sys.exit(1)
else:
    print(json.dumps({
        "game_parameters": ["argument with spaces", "quote'and;semicolon"],
        "egl_parameters": ["-AUTH_PASSWORD=dummy-test-token"],
        "user_parameters": ["-user=value"],
    }))
'''
GAME = '''
import json, os, sys
from pathlib import Path
Path.home().joinpath("game.json").write_text(json.dumps({
    "args": sys.argv[1:],
    "preload": os.environ["LD_PRELOAD"],
    "library_path": os.environ["LD_LIBRARY_PATH"],
    "compat_data": os.environ["STEAM_COMPAT_DATA_PATH"],
}))
'''


class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / "bin").mkdir()
        source = self.home / "zipapp"
        source.mkdir()
        (source / "__main__.py").write_text(LEGENDARY)
        zipapp.create_archive(
            source, self.home / "bin/legendary", interpreter="/usr/bin/env python3")
        self.game = self.home / "game.py"
        self.game.write_text(GAME)

    def run_wrapper(self):
        env = dict(os.environ, HOME=str(self.home),
                   LD_PRELOAD="/nonexistent/test-overlay.so",
                   LD_LIBRARY_PATH="/nonexistent/test-steam-libs",
                   STEAM_COMPAT_DATA_PATH=str(self.home / "compat data"))
        return subprocess.run(
            ["bash", str(WRAPPER), sys.executable, str(self.game), "original arg"],
            env=env, capture_output=True, text=True, timeout=20)

    def calls(self):
        return [json.loads(line) for line in
                (self.home / "calls.jsonl").read_text().splitlines()]

    def assert_game(self):
        game = json.loads((self.home / "game.json").read_text())
        self.assertEqual(game["args"], [
            "original arg", "argument with spaces", "quote'and;semicolon",
            "-AUTH_PASSWORD=dummy-test-token", "-user=value"])
        self.assertEqual(game["preload"], "/nonexistent/test-overlay.so")
        self.assertEqual(game["library_path"], "/nonexistent/test-steam-libs")
        self.assertEqual(game["compat_data"], str(self.home / "compat data"))
        self.assertNotIn("dummy-test-token", (self.home / "rl-wrap.log").read_text())

    def test_launch(self):
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr +
                         (self.home / "rl-wrap.log").read_text())
        self.assertEqual(self.calls(), [["launch", "Sugar", "--json"]])
        self.assert_game()

    def test_update_then_launch(self):
        (self.home / "outdated").touch()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr +
                         (self.home / "rl-wrap.log").read_text())
        self.assertEqual(self.calls(), [
            ["launch", "Sugar", "--json"], ["update", "Sugar", "-y"],
            ["launch", "Sugar", "--json"]])
        self.assert_game()

    def test_legendary_failure_does_not_start_game(self):
        (self.home / "fail").touch()
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.home / "game.json").exists())
        self.assertIn("simulated Legendary failure",
                      (self.home / "rl-wrap.log").read_text())


if __name__ == "__main__":
    unittest.main()
