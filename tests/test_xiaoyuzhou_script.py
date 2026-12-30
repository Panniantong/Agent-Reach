# -*- coding: utf-8 -*-
"""The transcription script must say why it failed on stderr, which is what run_cmd reports."""

import os
import subprocess
from pathlib import Path

import pytest

import agent_reach

SCRIPT = Path(agent_reach.__file__).parent / "scripts" / "transcribe_xiaoyuzhou.sh"
AUDIO_PAGE = '"title":"Episode" "https://media.xyzcdn.net/a/b.m4a"'

FAKE_CURL = """#!/bin/bash
for last; do :; done
case "$*" in
  *api.groq.com*) printf '{"error":{\\n"message":"Invalid API Key"\\n}}\\n401' ;;
  *" -o "*) while [ "$1" != "-o" ]; do shift; done; echo audio > "$2" ;;
  *) printf '%s' "$FAKE_PAGE" ;;
esac
"""
FAKE_FFMPEG = """#!/bin/bash
for last; do :; done
case "$last" in *.mp3) echo audio > "$last" ;; *) echo "  Duration: 00:01:00.00, start: 0" >&2; exit 1 ;; esac
"""


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX stub executables")
@pytest.mark.parametrize("page, reason", [
    ("<html>no audio here</html>", "无法从页面提取音频链接"),
    (AUDIO_PAGE, "Invalid API Key"),
])
def test_failure_reason_is_the_last_stderr_line(tmp_path, bash_executable, page, reason):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("curl", FAKE_CURL), ("ffmpeg", FAKE_FFMPEG)):
        (bin_dir / name).write_text(text, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "TMPDIR": str(tmp_path),
           "GROQ_API_KEY": "test-key", "FAKE_PAGE": page}
    proc = subprocess.run(
        [bash_executable, str(SCRIPT), "https://www.xiaoyuzhoufm.com/episode/1", str(tmp_path / "out.txt")],
        capture_output=True, encoding="utf-8", env=env, timeout=60)
    assert proc.returncode == 1
    lines = [line for line in proc.stderr.splitlines() if line.strip()]
    assert lines and reason in lines[-1]
