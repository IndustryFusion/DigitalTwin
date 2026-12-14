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
"""create_sql_checks_from_shacl.py writes why it cannot read the context to stderr (#1437).

A caller that shows a failed step's stderr -- the SemForge cross-check -- reported nothing
when the reason went to stdout.
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', 'create_sql_checks_from_shacl.py')


def run(tmp_path, context):
    (tmp_path / 'context.jsonld').write_text(json.dumps(context))
    (tmp_path / 'shacl.ttl').write_text('')
    (tmp_path / 'knowledge.ttl').write_text('')
    return subprocess.run([sys.executable, SCRIPT, '-c', 'context.jsonld', 'shacl.ttl', 'knowledge.ttl'],
                          cwd=tmp_path, capture_output=True, text=True, timeout=120)


def test_an_unreadable_context_says_so_on_stderr(tmp_path):
    # Nothing listens on port 9 of the loopback: the remote context cannot be fetched.
    result = run(tmp_path, {'@context': ['http://127.0.0.1:9/unreachable-context.jsonld']})
    assert result.returncode == 1
    assert 'Could not derive prefixes from context file' in result.stderr
    assert 'Could not derive prefixes' not in result.stdout


def test_a_context_without_base_says_so_on_stderr(tmp_path):
    result = run(tmp_path, {'@context': {'ex': 'http://example.org/'}})
    assert result.returncode == 1
    assert "No prefix 'base:'" in result.stderr
