# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A compiler step that fails says why (#1437).

The cross-check's warning ended in "create_sql_checks_from_shacl.py failed:"
with nothing after it, when the script had written its reason to stdout.
"""

import os
import sys

import pytest

from semforge.target import crosscheck

REASON = 'Could not derive prefixes from context file: HTTP Error 525'


def _compiler(tmp_path, stdout='', stderr=''):
    """A shacl2flink stand-in whose last step fails with the given output; the others succeed."""
    directory = tmp_path / 'shacl2flink'
    directory.mkdir()
    for script, _ in crosscheck.BUILD_STEPS:
        body = 'import sys\n'
        if script == 'create_sql_checks_from_shacl.py':
            body += f'print({stdout!r})\nprint({stderr!r}, file=sys.stderr)\nsys.exit(1)\n'
        (directory / script).write_text(body)
    return str(directory)


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    def export(package, where, mode):
        open(os.path.join(where, 'context.jsonld'), 'w').write('{}')

    monkeypatch.setattr(crosscheck, 'export', export)
    where = tmp_path / 'work'
    where.mkdir()
    return str(where)


def test_a_reason_on_stdout_reaches_the_error(tmp_path, workdir):
    with pytest.raises(RuntimeError) as failed:
        crosscheck._build(None, workdir, _compiler(tmp_path, stdout=REASON), sys.executable)
    assert 'create_sql_checks_from_shacl.py failed' in str(failed.value)
    assert REASON in str(failed.value)


def test_a_reason_on_stderr_is_what_is_shown(tmp_path, workdir):
    with pytest.raises(RuntimeError) as failed:
        crosscheck._build(None, workdir, _compiler(tmp_path, stdout='progress', stderr=REASON),
                          sys.executable)
    assert REASON in str(failed.value)
    assert 'progress' not in str(failed.value)


def test_no_output_at_all_says_so(tmp_path, workdir):
    with pytest.raises(RuntimeError) as failed:
        crosscheck._build(None, workdir, _compiler(tmp_path), sys.executable)
    assert 'exit status 1' in str(failed.value)
