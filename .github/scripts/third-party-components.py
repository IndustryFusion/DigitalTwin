#!/usr/bin/env python3
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""The third-party components the platform's Helm charts install (#1659): their versions, read from the files that
set them, the upper bounds that keep a non-open license out, and the manual's table of them.

  third-party-components.py check [--root <dir>]   fails on a version past its bound, a version that isn't
                                                   exact where it must be, files that disagree, or a table
                                                   row that differs from the repository
  third-party-components.py table [--root <dir>]   prints the table's rows, as the manual has them

The list is helm/third-party-components.json; the table is docs/operations/third-party-components.md.
Standard library only.
"""

import argparse
import json
import os
import re
import sys

LIST = 'helm/third-party-components.json'
DOC = 'docs/operations/third-party-components.md'


def numbers(version):
    """The numbers of a version: v1.16.2 -> (1, 16, 2), 3.2-p1 -> (3, 2)"""
    return tuple(int(n) for n in re.match(r'v?(\d+(?:\.\d+)*)', version)[1].split('.'))


def files(root, paths):
    for path in paths:
        full = os.path.join(root, path)
        if os.path.isdir(full):
            for folder, _, names in sorted(os.walk(full)):
                for name in sorted(names):
                    yield os.path.join(folder, name)
        else:
            yield full


def version_of(root, component):
    """(version, problems): the version every file agrees on"""
    found = {}
    for path in files(root, component['files']):
        try:
            text = open(path, encoding='utf-8').read()
        except (OSError, UnicodeDecodeError):
            continue
        for match in re.findall(component['pattern'], text):
            found.setdefault(match, []).append(os.path.relpath(path, root))
    if not found:
        return None, [f'{component["name"]}: no version found in {", ".join(component["files"])}']
    if len(found) > 1:
        return None, [f'{component["name"]}: the files disagree: ' +
                      '; '.join(f'{v} in {", ".join(sorted(set(p)))}' for v, p in sorted(found.items()))]
    return next(iter(found)), []


def bound_problems(component, version, exceptions):
    problems = []
    if component.get('exact') and not re.fullmatch(r'\d+\.\d+\.\d+', version):
        problems.append(f'{component["name"]}: {version} is no exact version (x.y.z); a floating tag can move past the bound')
    below = component.get('below')
    if below and numbers(version)[:len(numbers(below))] >= numbers(below):
        allowed = [e for e in exceptions if e['name'] == component['name'] and e['version'] == version]
        if not allowed:
            problems.append(f'{component["name"]}: {version} is {below} or later: {component["reason"]}; '
                            f'only a reviewed exception in {LIST} lets it in')
    return problems


def row(component, version):
    return f'| {component["name"]} | {version} | [{component["license"]}]({component["evidence"].format(version=version)}) |'


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('command', choices=['check', 'table'])
    parser.add_argument('--root', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
    args = parser.parse_args()
    listing = json.load(open(os.path.join(args.root, LIST), encoding='utf-8'))
    for exception in listing.get('exceptions', []):
        if not exception.get('reason', '').strip():
            sys.exit(f'error: an exception without a reason: {exception}')
    problems, rows = [], []
    for component in listing['components']:
        version, found = version_of(args.root, component)
        problems += found
        if version:
            problems += bound_problems(component, version, listing.get('exceptions', []))
            rows.append(row(component, version))
    if args.command == 'table':
        print('\n'.join(rows))
        return 0
    doc = open(os.path.join(args.root, DOC), encoding='utf-8').read().splitlines()
    table = [line for line in doc if line.startswith('| ') and not line.startswith('| Component')]
    problems += [f'the manual lacks or differs in: {r}' for r in rows if r not in table]
    problems += [f'the manual names what the list does not: {line}' for line in table if line not in rows]
    for problem in problems:
        print(f'error: {problem}', file=sys.stderr)
    print(f'{len(listing["components"])} components, {len(problems)} problems', file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
