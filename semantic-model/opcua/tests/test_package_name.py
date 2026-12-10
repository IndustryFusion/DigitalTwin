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
"""The example make files check PACKAGE_NAME before a rule uses it, and no
name reaches the shell as recipe text (#947)."""

import os
import subprocess

import pytest

HERE = os.path.join(os.path.dirname(__file__), '..')
EXAMPLES = ['translate_pumpExample.make', 'translate_laserExample.make', 'translate_simpleExample.make']


def _check(makefile, name, tmp_path):
    return subprocess.run(['make', '-s', '-f', makefile, 'package-name', f'PACKAGE_NAME={name}'],
                          cwd=HERE, capture_output=True, text=True,
                          env={**os.environ, 'MARK': str(tmp_path / 'ran')})


@pytest.mark.parametrize('makefile', EXAMPLES)
@pytest.mark.parametrize('name', ['opcua-pumps', 'a', 'x1.2_3-4'])
def test_a_package_name_passes(makefile, name, tmp_path):
    assert _check(makefile, name, tmp_path).returncode == 0


@pytest.mark.parametrize('makefile', EXAMPLES)
@pytest.mark.parametrize('name', ['', '-x', '.hidden', 'a b', 'a/b', 'café', 'a\nb',
                                  'x"; touch "$MARK', "x'; touch \"$MARK\"; '", 'x`touch $MARK`'])
def test_another_name_is_refused_and_runs_nothing(makefile, name, tmp_path):
    result = _check(makefile, name, tmp_path)
    assert result.returncode != 0
    assert 'is not a package name' in result.stderr
    assert not (tmp_path / 'ran').exists()
