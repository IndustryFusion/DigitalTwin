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
"""Turns FOSSA's attribution report (markdown) into THIRD-PARTY-LICENSES.md.

The file has two parts. The one between the MANUAL markers is maintained by
hand and is carried over as it is; the rest is generated. Nothing here knows
the repository: its name and address are arguments.

  build    write the file from a report and the file as it is now
  compare  exit 0 when two files say the same, 1 when they differ in more than
           the date and the revision; prints what differs, as markdown

The table's links lead to the headings by GitHub's rule for heading anchors,
not by the report's (#1589).

Every error exits 2 and writes nothing. Python's standard library only.
"""
import argparse
import os
import re
import sys

BEGIN = '<!-- MANUAL BEGIN: maintained by hand, kept by the generator -->'
END = '<!-- MANUAL END -->'
DEPENDENCIES = '\n## Dependencies\n'
FIRST_PARTY = '\n## First Party Licenses\n'
STAMP = re.compile(r'^Generated from the FOSSA report of .*$', re.M)
ROW = re.compile(r'^\*\*\[(.+)\]\(#[^)]*\)\*\*\|(.*?)\|.*$', re.M)
COMPONENT = re.compile(r'^### \[', re.M)
FENCE = re.compile(r'^ {0,3}(```|~~~)')
HEADING = re.compile(r'^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$')
LINK = re.compile(r'\]\(#([^)\s]*)\)')


class ReportError(Exception):
    pass


def components(text):
    """The table of a report or of the file: {'name (version)': licences}"""
    return dict(ROW.findall(text))


def slug(heading):
    """GitHub's anchor of a heading's text: the text as it shows (links,
    emphasis and code marks gone), lower case, every character that is no
    letter, digit, '_', '-' or space removed, and each space a '-'."""
    text = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', heading)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'[`*]|(?<!\w)_|_(?!\w)', '', text)
    return re.sub(r'[^\w\- ]', '', text.lower()).replace(' ', '-')


def headings(text):
    """[(heading text, anchor)] in their order, outside code; a repeated anchor
    gets -1, -2, ... appended as GitHub does"""
    found, used, fenced = [], {}, None
    for line in text.split('\n'):
        fence = FENCE.match(line)
        if fence:
            if fenced is None:
                fenced = fence[1]
            elif fence[1] == fenced:
                fenced = None
            continue
        match = None if fenced else HEADING.match(line)
        if not match:
            continue
        base = anchor = slug(match[2])
        while anchor in used:
            used[base] += 1
            anchor = f'{base}-{used[base]}'
        used[anchor] = 0
        found.append((match[2], anchor))
    return found


def links(text):
    """The anchors that the links of the text outside code lead to"""
    found, fenced = [], None
    for line in text.split('\n'):
        fence = FENCE.match(line)
        if fence:
            fenced = fence[1] if fenced is None else (None if fence[1] == fenced else fenced)
            continue
        if not fenced and not line.startswith(('    ', '\t')):
            found += LINK.findall(line)
    return found


def with_anchors(text):
    """The table's links rewritten to the anchors of their component headings"""
    targets = {}
    for heading, anchor in headings(text):
        name = re.match(r'^\[(.+)\]\([^)]*\)$', heading)
        if name:
            targets.setdefault(name[1], []).append(anchor)

    def row(match):
        anchors = targets.get(match[2])
        if not anchors:
            raise ReportError(f'the table names "{match[2]}", which has no heading')
        return f'{match[1]}#{anchors.pop(0)}{match[3]}'
    return re.sub(r'^(\*\*\[(.+)\]\()#[^)]*(\)\*\*\|)', row, text, flags=re.M)


def check(report):
    """A report that is empty or cut off must not become a file"""
    for heading in (FIRST_PARTY, DEPENDENCIES):
        if report.count(heading) != 1:
            raise ReportError(f'the report has no single section "{heading.strip()}"')
    table, described = len(ROW.findall(report)), len(COMPONENT.findall(report))
    if not table:
        raise ReportError('the report names no component')
    if table != described:
        raise ReportError(f'the report lists {table} components and describes {described}: it is incomplete')


def without_addresses(report):
    """Package registries give the e-mail addresses of maintainers. They are
    no copyright notices, and they change without a new version."""
    def authors(match):
        names = [n.strip() for n in match[1].split(',')]
        names = [n for n in names if n and '@' not in n]
        return f'**Authors**: {", ".join(names)}\n' if names else ''
    return re.sub(r'^\*\*Authors\*\*: (.*)\n', authors, report, flags=re.M)


def manual_part(current):
    if current.count(BEGIN) != 1 or current.count(END) != 1 or current.index(BEGIN) > current.index(END):
        raise ReportError('the current file has no part between the MANUAL markers')
    return current[current.index(BEGIN):current.index(END) + len(END)]


def build(report, current, name, url):
    report = report.replace('\r\n', '\n')
    check(report)
    stamp = re.search(r'^(\d\d)/(\d\d)/(\d\d) \| ([0-9a-f]{7,40})\s*$', report, re.M)
    if not stamp:
        raise ReportError('the report names no date and revision')
    month, day, year, revision = stamp.groups()
    body = without_addresses(report[report.index(FIRST_PARTY):]).strip()
    body = '\n'.join(line.rstrip() for line in body.split('\n'))
    return with_anchors(f'# Third-party licenses of {name}\n\n'
            f'The third-party software that [{name}]({url}) uses or distributes, with its copyright notices and '
            'license texts.\n\n'
            f'Generated from the FOSSA report of 20{year}-{month}-{day}, revision {revision}. '
            'Change only the part between the two MANUAL markers by hand.\n\n'
            f'{manual_part(current)}\n\n{body}\n')


def difference(old, new):
    """Markdown lines on what differs, or None when only the stamp does"""
    if STAMP.sub('', old) == STAMP.sub('', new):
        return None
    before, after = components(old), components(new)
    lines = []
    for title, names in (('Added', sorted(after.keys() - before.keys())),
                         ('Removed', sorted(before.keys() - after.keys()))):
        if names:
            lines += [f'{title} ({len(names)}):', '']
            lines += [f'- {n}: {(after if title == "Added" else before)[n]}' for n in names] + ['']
    changed = sorted(n for n in before.keys() & after.keys() if before[n] != after[n])
    if changed:
        lines += [f'Other license ({len(changed)}):', '']
        lines += [f'- {n}: {before[n]} -> {after[n]}' for n in changed] + ['']
    return lines or ['The same components with the same licenses; a text or a detail differs.']


def read(path):
    with open(path, encoding='utf-8', newline='') as file:
        return file.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    make = commands.add_parser('build')
    make.add_argument('--report', required=True)
    make.add_argument('--current', required=True, help='the file as it is now, for the part maintained by hand')
    make.add_argument('--name', required=True, help='the name of the project')
    make.add_argument('--url', required=True, help='the address of the project')
    make.add_argument('--output', required=True)
    same = commands.add_parser('compare')
    same.add_argument('old')
    same.add_argument('new')
    args = parser.parse_args()
    try:
        if args.command == 'build':
            text = build(read(args.report), read(args.current), args.name, args.url)
            with open(args.output + '.tmp', 'w', encoding='utf-8', newline='') as file:
                file.write(text)
            os.replace(args.output + '.tmp', args.output)
            print(f'{args.output}: {len(components(text))} components')
            return 0
        lines = difference(read(args.old), read(args.new))
        if lines is None:
            return 0
        print('\n'.join(lines).rstrip())
        return 1
    except (ReportError, OSError, UnicodeDecodeError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
