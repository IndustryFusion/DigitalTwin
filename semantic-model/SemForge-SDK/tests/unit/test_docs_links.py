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

"""The documentation's pages and the READMEs that lead to them link to files that exist (#1564)."""

import os

import pytest

import guides

SDK = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
PAGES = ['README.md', 'docs/README.md', 'docs/commands.md', 'vscode/README.md', '../../README.md']


@pytest.mark.parametrize('page', PAGES)
def test_every_link_leads_to_a_file(page):
    assert guides.broken_links(os.path.join(SDK, page)) == []


@pytest.mark.parametrize('page', ['README.md', 'vscode/README.md', '../../README.md'])
def test_the_readmes_lead_to_the_guides_and_the_reference(page):
    with open(os.path.join(SDK, page), encoding='utf-8') as handle:
        text = handle.read()
    for target in ('installation.md', 'getting-started.md', 'commands.md'):
        assert f'docs/{target})' in text, f'{page} does not link docs/{target}'


def test_the_index_names_every_page():
    with open(os.path.join(SDK, 'docs', 'README.md'), encoding='utf-8') as handle:
        index = handle.read()
    for page in sorted(os.listdir(os.path.join(SDK, 'docs'))):
        if page.endswith('.md') and page != 'README.md':
            assert f']({page})' in index, page
