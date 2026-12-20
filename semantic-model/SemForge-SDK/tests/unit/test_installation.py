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

"""SemForge installed as the documentation says, and the guide run with it (#1564).

docs/installation.md is run as written, from a directory that holds the SDK
where a checkout has it: `uv tool install` into a throwaway tool folder, its
check, its update; then the getting-started guide with that `semforge`, and
no other, on the path; then the uninstall. uv is the one the SDK's venv has
(requirements-dev.txt) or the one on the path; without one the test is skipped,
with SEMFORGE_REQUIRE_UV=1 (the Build workflow) it fails instead.
"""

import os
import shutil
import sys

import pytest

import guides
from test_getting_started import GUIDE, check_results

HERE = os.path.dirname(os.path.abspath(__file__))
SDK = os.path.normpath(os.path.join(HERE, '..', '..'))
PAGE = os.path.join(SDK, 'docs', 'installation.md')


def uv():
    beside = os.path.join(os.path.dirname(sys.executable), 'uv')
    return beside if os.path.exists(beside) else shutil.which('uv')


def test_every_block_is_run_or_says_why_not():
    assert guides.unmarked(guides.read(PAGE)) == []


def test_every_link_leads_to_a_file():
    assert guides.broken_links(PAGE) == []


def test_the_page_installs_updates_and_uninstalls_with_uv_and_pipx():
    text = guides.read(PAGE)
    for command in ('uv tool install semantic-model/SemForge-SDK', 'uv tool install --reinstall',
                    'uv tool uninstall semforge', 'pipx install semantic-model/SemForge-SDK',
                    'pipx install --force', 'pipx uninstall semforge'):
        assert command in text, command


def test_installed_with_uv_the_guide_runs(tmp_path):
    found = uv()
    if not found:
        if os.environ.get('SEMFORGE_REQUIRE_UV') == '1':
            pytest.fail('no uv, and SEMFORGE_REQUIRE_UV=1')
        pytest.skip('no uv (pip install -r requirements-dev.txt, or set SEMFORGE_REQUIRE_UV=1 to fail)')
    tools, bin_ = tmp_path / 'tools', tmp_path / 'bin'
    checkout = tmp_path / 'checkout'
    (checkout / 'semantic-model').mkdir(parents=True)
    (checkout / 'semantic-model' / 'SemForge-SDK').symlink_to(SDK)
    # uv on the path, then the tool folder; nothing else of this venv, so that
    # `semforge` can only be the installed one.
    uv_dir = tmp_path / 'uv'
    uv_dir.mkdir()
    (uv_dir / 'uv').symlink_to(found)
    path = os.pathsep.join([str(bin_), str(uv_dir)] + [
        p for p in os.environ['PATH'].split(os.pathsep) if os.path.abspath(p) != os.path.dirname(sys.executable)])
    environment = dict(os.environ, PATH=path, UV_TOOL_DIR=str(tools), UV_TOOL_BIN_DIR=str(bin_))
    for name in ('SEMFORGE_NGSILD', 'VIRTUAL_ENV', 'PYTHONPATH'):
        environment.pop(name, None)

    text = guides.read(PAGE)
    before, _, uninstall = text.partition('\n## Uninstall\n')
    assert guides.run(before, checkout, environment) >= 6
    script = bin_ / 'semforge'
    assert script.is_file()
    with open(script, encoding='utf-8') as handle:
        assert handle.readline().startswith(f'#!{tools}'), 'semforge is not the one uv installed'

    work = tmp_path / 'work'
    work.mkdir()
    assert guides.run(guides.read(GUIDE), work, environment) >= 20
    check_results(work)

    assert guides.run(uninstall, checkout, environment) == 1
    assert not script.exists()
