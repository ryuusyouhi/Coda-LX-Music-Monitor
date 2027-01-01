"""Check the actual Actions commands without invoking media programs or networking."""
import os
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / ".github/workflows"
CASES = {
    "movie-ffmpeg-probe.yml": ("media_url", ["scripts/ffmpeg_probe.py", "--seconds", "5"]),
    "movie-playlist-sample.yml": (
        "playlist_url",
        ["scripts/playlist_probe.py", "--limit", "5", "--seconds", "5",
         "--output", "playlist-samples.json"],
    ),
}


class WorkflowTests(unittest.TestCase):
    def test_permissions_and_trigger(self):
        for file in CASES:
            text = (ROOT / file).read_text(encoding="utf8")
            self.assertIn("  workflow_dispatch:", text)
            self.assertNotRegex(text, r"(?m)^  (push|pull_request|workflow_run):")
            if "  schedule:" in text:
                self.assertIn("if: github.event_name == 'workflow_dispatch' || (github.event_name == 'schedule' && vars.MEDIA_AUTHORIZED == 'true' && vars.PUBLIC_TEST_PLAYLIST != '')", text)
            self.assertIn("contents: read", text)
            self.assertNotRegex(text, r"secrets[.\[]|: write\b|write-all")
            self.assertIn("persist-credentials: false", text)

    def test_input_boundaries(self):
        for file, (field, _) in CASES.items():
            text = (ROOT / file).read_text(encoding="utf8")
            expected = ["PROBE_URL: " + "$" + "{{ inputs." + field + " }}"]
            if field == "playlist_url":
                expected[0] = expected[0].replace("playlist_url }}","playlist_url || vars.PUBLIC_TEST_PLAYLIST }}")
                expected.append("SOURCE_ID: " + "$" + "{{ inputs.source_id }}")
            self.assertEqual([s.strip() for s in text.splitlines() if "$"+"{{" in s], expected)
            self.assertIn("shell: bash\n        env:", text)

    def test_bash_argument_integrity(self):
        shell = os.environ.get("MEDIA_TEST_BASH", "bash" if os.name != "nt" else None)
        if not shell:
            self.skipTest("Set MEDIA_TEST_BASH to Git for Windows Bash")
        for file, (field, args) in CASES.items():
            text = (ROOT / file).read_text(encoding="utf8")
            commands = re.findall(r"(?m)^ +run: (?:\|\n +)?(python [^\n]+)$", text)
            self.assertEqual(len(commands), 1)
            command, = commands
            subprocess.run([shell, "-n", "-c", command], check=True)
            for value in ["", "--db=unexpected", "a b * ' \" ; & |", "a\nb",
                          "$(printf changed)", chr(96)+"printf changed"+chr(96)]:
                expected = args.copy()
                if field == "playlist_url":
                    expected.append("--source-id=" + value)
                expected.extend(["--", value])
                script = r"""set -eu; python() { printf '%s\0' "$@"; }; """ + command
                result = subprocess.run(
                    [shell, "-c", script], check=True, capture_output=True, timeout=5,
                    env=dict(os.environ, PROBE_URL=value, SOURCE_ID=value, BASH_ENV=""),
                )
                self.assertEqual(result.stdout.decode().split("\0"), expected + [""])


if __name__ == "__main__":
    unittest.main()
