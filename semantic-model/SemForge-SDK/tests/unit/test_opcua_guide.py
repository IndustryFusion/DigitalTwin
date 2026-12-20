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

"""The guide from an OPC UA nodeset to a package runs as written (#1564).

docs/opcua-package.md, run by guides.run in semantic-model/opcua, with
`semforge` on the path. The run downloads nodesets and needs the OPC UA tools'
own environment first on the path, so it runs only with SEMFORGE_OPCUA_GUIDE=1:
the `Build` workflow's job opcua-kms-packages sets it, after it has set up the
tools and built the packages.
"""

import os
import shutil
import stat
import sys

import pytest

import guides

HERE = os.path.dirname(os.path.abspath(__file__))
SDK = os.path.normpath(os.path.join(HERE, '..', '..'))
GUIDE = os.path.join(SDK, 'docs', 'opcua-package.md')
OPCUA = os.path.normpath(os.path.join(SDK, '..', 'opcua'))
KMS = os.path.normpath(os.path.join(SDK, '..', 'kms'))


def test_every_block_is_run_or_says_why_not():
    assert guides.unmarked(guides.read(GUIDE)) == []


def test_every_link_leads_to_a_file():
    assert guides.broken_links(GUIDE) == []


def test_every_target_of_the_example_makefiles_is_explained():
    text = guides.read(GUIDE)
    for target in ('all', 'package', 'compact', 'clean', 'package-name', 'print-nodesets', 'kms-packages',
                   'kms-eurange-package', 'kms-packages-check', 'rulesets-check', 'setup', 'test', 'lint'):
        assert f'| `{target}`' in text or f', `{target}`' in text, target
    with open(os.path.join(OPCUA, 'translate_pumpExample.make'), encoding='utf-8') as handle:
        makefile = handle.read()
    for variable in ('KMS_OUT', 'PACKAGE_NAME', 'PACKAGE_VERSION', 'RULESETS', 'SEMFORGE', 'KMS_ALLOW_HOSTS',
                     'INSTANCE_URL', 'INSTANCE_TYPE', 'SERVER_URI'):
        assert variable in makefile, variable
        assert f'| `{variable}` |' in text, variable


@pytest.mark.skipif(os.environ.get('SEMFORGE_OPCUA_GUIDE') != '1',
                    reason='downloads nodesets and needs the OPC UA tools (set SEMFORGE_OPCUA_GUIDE=1)')
def test_the_guide_runs_as_written(tmp_path):
    tools = tmp_path / 'bin'
    tools.mkdir()
    shim = tools / 'semforge'
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m semforge "$@"\n')
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    # Only `semforge` comes first: python3 stays the OPC UA tools' one.
    environment = dict(os.environ, PATH=f'{tools}{os.pathsep}{os.environ["PATH"]}')
    environment.pop('SEMFORGE_NGSILD', None)
    try:
        assert guides.run(guides.read(GUIDE), OPCUA, environment, timeout=1800) >= 15
        assert os.path.isfile(os.path.join(KMS, 'opcua-pumps-compact', 'kms.yaml'))
        assert os.path.isfile(os.path.join(KMS, 'opcua-pumps-eurange-compact', 'kms.yaml'))
    finally:
        for left in ('plant', 'dist', 'deploy'):
            shutil.rmtree(os.path.join(OPCUA, left), ignore_errors=True)
