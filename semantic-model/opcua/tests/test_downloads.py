#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Downloads in CI (#947): only a failed download is retried, and a failed
download is reported as one."""

import http.server
import os
import subprocess
import threading
import urllib.error

import pytest

from lib.nodesetparser import NodesetParser

RETRY = os.path.join(os.path.dirname(__file__), '..', '..', '..', '.github', 'scripts', 'retry-downloads.sh')


def _retry(tmp_path, script):
    """retry-downloads.sh 3 0 on a script that counts its runs in tmp_path/runs."""
    command = tmp_path / 'command.sh'
    command.write_text('#!/bin/bash\necho run >> "$RUNS"\n' + script)
    command.chmod(0o755)
    result = subprocess.run(['bash', RETRY, '3', '0', str(command)], capture_output=True, text=True,
                            env={**os.environ, 'RUNS': str(tmp_path / 'runs')})
    runs = (tmp_path / 'runs').read_text().count('run') if (tmp_path / 'runs').exists() else 0
    return result, runs


def test_a_command_that_succeeds_runs_once(tmp_path):
    result, runs = _retry(tmp_path, 'echo fine\n')
    assert result.returncode == 0 and runs == 1 and 'fine' in result.stdout


def test_a_failure_that_is_no_download_is_not_retried(tmp_path):
    result, runs = _retry(tmp_path, 'echo "owl2kms.py: name \'x y\' must be letters" >&2\nexit 2\n')
    assert result.returncode == 2 and runs == 1
    assert 'not on a download: not retried' in result.stderr


@pytest.mark.parametrize('error', [
    'urllib.error.HTTPError: HTTP Error 503: Service Unavailable',
    'owl2kms.py: cannot read https://a.org/b.ttl (imported by c.ttl): HTTP Error 429: Too Many Requests',
    '<urlopen error [Errno 101] Network is unreachable>',
    'TimeoutError: The read operation timed out',
])
def test_a_failed_download_is_retried_until_it_succeeds(tmp_path, error):
    script = f'if [ "$(wc -l < "$RUNS")" -lt 2 ]; then echo "{error}" >&2; exit 1; fi\necho fetched\n'
    result, runs = _retry(tmp_path, script)
    assert result.returncode == 0 and runs == 2 and 'fetched' in result.stdout


def test_a_download_that_keeps_failing_ends_after_the_attempts(tmp_path):
    result, runs = _retry(tmp_path, 'echo "HTTP Error 502: Bad Gateway" >&2\nexit 1\n')
    assert result.returncode == 1 and runs == 3
    assert 'failed on a download 3 times' in result.stderr


def test_a_missing_nodeset_is_not_a_download(tmp_path):
    """404 is no error a server lifts: not retried."""
    result, runs = _retry(tmp_path, 'echo "HTTP Error 404: Not Found" >&2\nexit 1\n')
    assert result.returncode == 1 and runs == 1


class _Unavailable(http.server.BaseHTTPRequestHandler):
    def do_GET(self):                                          # noqa: N802
        self.send_response(503)
        self.end_headers()

    def log_message(self, *args):
        pass


def test_a_nodeset_url_that_fails_is_reported_as_a_download(tmp_path):
    """Not as a missing file named like the url, which CI cannot retry."""
    httpd = http.server.HTTPServer(('127.0.0.1', 0), _Unavailable)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with pytest.raises(urllib.error.HTTPError, match='HTTP Error 503'):
            NodesetParser(None, f'http://127.0.0.1:{httpd.server_address[1]}/x.xml', [], None, None, [])
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_nodeset_path_is_read_as_a_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        NodesetParser(None, str(tmp_path / 'missing.xml'), [], None, None, [])
