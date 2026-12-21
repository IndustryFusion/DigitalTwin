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
#
"""The version a checkout of this repository installs and a release tag names (#1438).

  release_version.py show              every place that has the version, with it
  release_version.py set <tag>         writes it to every place
  release_version.py check [<tag>]     exit 1 when the places differ, or differ from the tag

A tag is v<major>.<minor>.<patch>, or that with -rc<number> for a candidate. A
checkout of a tag installs the images of that tag (.env), so a candidate and
its release are two commits. With a tag, `check` also asks for the release's
section in RELEASE-NOTES.md. release.yaml runs it before anything is built.
Exits 2 on a wrong tag or a place without a version.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
TAG = re.compile(r'v(\d+\.\d+\.\d+)(-rc\d+)?')
IMAGES = re.compile(r'^(mainVersion: |DOCKER_TAG=)(\S+)', re.M)
CHART = re.compile(r'^(version: )"?([^\s"]+)"?', re.M)


class VersionError(Exception):
    pass


def places(root):
    """[(file, pattern, is it a chart's version, which has no v)]"""
    images = ['.env', 'helm/common.yaml', 'helm/charts/fuseki/values.yaml', 'helm/charts/kms-deployer/values.yaml']
    charts = sorted(path.relative_to(root).as_posix() for path in root.glob('helm/charts/*/Chart.yaml'))
    if not charts:
        raise VersionError('no charts below helm/charts')
    return [(name, IMAGES, False) for name in images] + [(name, CHART, True) for name in charts]


def versions(root):
    """{file: its version, as a tag}"""
    found = {}
    for name, pattern, chart in places(root):
        matches = pattern.findall((root / name).read_text(encoding='utf-8'))
        if len(matches) != 1:
            raise VersionError(f'{name}: {len(matches)} versions, expected one')
        found[name] = ('v' if chart else '') + matches[0][1]
    return found


def parse(tag):
    match = TAG.fullmatch(tag)
    if not match:
        raise VersionError(f'{tag} is no version: v<major>.<minor>.<patch>, or that with -rc<number>')
    return match


def write(root, tag):
    parse(tag)
    versions(root)          # every place has exactly one version, before the first is written
    for name, pattern, chart in places(root):
        path = root / name
        text = path.read_text(encoding='utf-8')
        path.write_text(pattern.sub(lambda match: match[1] + (tag[1:] if chart else tag), text), encoding='utf-8')


def problems(root, tag=None):
    if tag is not None:
        release = 'v' + parse(tag)[1]
    found = versions(root)
    wanted = found['.env'] if tag is None else tag
    wrong = [f'{name} has {version}, not {wanted}' for name, version in found.items() if version != wanted]
    if tag is not None:
        notes = root / 'RELEASE-NOTES.md'
        if not notes.exists() or f'## {release}' not in notes.read_text(encoding='utf-8').splitlines():
            wrong.append(f'RELEASE-NOTES.md has no section "## {release}"')
    return wrong


def main(args, root=ROOT):
    try:
        if args == ['show']:
            for name, version in versions(root).items():
                print(f'{version}\t{name}')
        elif len(args) == 2 and args[0] == 'set':
            write(root, args[1])
        elif args and args[0] == 'check' and len(args) <= 2:
            wrong = problems(root, *args[1:])
            for problem in wrong:
                print(f'::error::{problem}')
            if wrong:
                return 1
            print(f'every place has {versions(root)[".env"]}')
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (VersionError, OSError) as error:
        print(f'::error::{error}')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
