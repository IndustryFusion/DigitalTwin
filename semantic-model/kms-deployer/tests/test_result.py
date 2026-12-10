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

"""contracts/kms-deployer: the result in the termination message."""

import json

import pytest

from kms_deployer.result import EXIT, LIMIT, PREFIX, Result, write


def lines_of(capsys):
    return capsys.readouterr().out.strip().split('\n')


def test_fields_and_last_log_line(tmp_path, capsys):
    """Scenario: Read from the pod."""
    path = tmp_path / 'termination-log'
    result = Result(target='model', action='import', dry_run=True)
    result.package = {'name': 'p', 'version': '1.0.0', 'digest': 'sha256:ab'}
    result.model = {'create': 1}
    result.outcome = 'succeeded'

    write(result, str(path))

    written = json.loads(path.read_text())
    assert written['contract'] == 1 and written['outcome'] == 'succeeded'
    assert written['target'] == 'model' and written['dryRun'] is True
    assert written['package']['digest'] == 'sha256:ab'
    assert written['truncated'] is False
    last = lines_of(capsys)[-1]
    assert last.startswith(PREFIX) and json.loads(last[len(PREFIX):]) == written


def test_a_long_message(tmp_path, capsys):
    """Scenario: A long message."""
    path = tmp_path / 'termination-log'
    result = Result(target='validation', action='deploy')
    result.fail('build', 'x' * 10000 + 'ü' * 100)

    write(result, str(path))

    data = path.read_bytes()
    assert len(data) <= LIMIT
    written = json.loads(data)
    assert written['truncated'] is True and written['step'] == 'build'
    full = json.loads(lines_of(capsys)[-1][len(PREFIX):])
    assert full['message'].endswith('ü' * 100) and len(full['message']) == 10100


def test_long_package_names_are_shortened_too(tmp_path):
    path = tmp_path / 't'
    result = Result(target='model', action='import')
    result.package = {'name': 'n' * 3000, 'version': 'v' * 3000, 'digest': 'sha256:' + 'a' * 64}
    result.outcome = 'succeeded'

    write(result, str(path))

    written = json.loads(path.read_bytes())
    assert len(path.read_bytes()) <= LIMIT and written['truncated'] is True
    assert written['package']['digest'] == 'sha256:' + 'a' * 64


def test_who_asked_is_in_the_result_and_shortened_last(tmp_path):
    path = tmp_path / 't'
    result = Result(target='model', action='import', requested_by='r' * 3000)
    result.package = {'name': 'n' * 1500, 'version': '1', 'digest': 'sha256:' + 'a' * 64}
    result.outcome = 'succeeded'

    write(result, str(path))

    written = json.loads(path.read_bytes())
    assert len(path.read_bytes()) <= LIMIT and written['truncated'] is True
    assert written['requestedBy'].startswith('rrr') and written['package']['version'] == '1'


@pytest.mark.parametrize('outcome,code', [('succeeded', 0), ('failed', 1), ('invalid', 2),
                                          ('rejected', 3), ('busy', 4), ('precondition', 5)])
def test_exit_codes(outcome, code):
    assert EXIT[outcome] == code


def test_no_lists_in_the_result(tmp_path):
    """Scenario: A dry run of a large model (the result side)."""
    path = tmp_path / 't'
    result = Result(target='model', action='import', dry_run=True)
    result.model = {'entities': 50000, 'create': 50000, 'update': 0}
    result.outcome = 'succeeded'

    write(result, str(path))

    assert len(path.read_bytes()) < 1024
