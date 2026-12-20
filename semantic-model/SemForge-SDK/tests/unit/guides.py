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

"""Run a guide as written (#1330, #1564).

Every `bash` block of a guide is run, line by line and in order, in one
directory; a block after `<!-- file: path -->` is written to that path, after
`<!-- append: path -->` appended to it. A command exits 0 unless its line ends
in `# exits N`. Any other block must say why it is not run
(`<!-- not run: reason -->`), so a command cannot hide in a guide untested.
"""

import os
import re
import subprocess

FENCE = re.compile(r'(?:<!-- (file|append|not run): ?([^>]*?) -->\n[ \t]*)?```(\w*)\n(.*?)```', re.S)
EXITS = re.compile(r'\s+# exits (\d+)\s*$')


def steps(text):
    """[(kind, target, language, text)] of a guide's text, in order."""
    return [(m.group(1) or '', m.group(2) or '', m.group(3), m.group(4)) for m in FENCE.finditer(text)]


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def commands(block):
    """(command, expected exit code) for every command line of a bash block."""
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        expected = EXITS.search(line)
        yield (EXITS.sub('', line) if expected else line), int(expected.group(1)) if expected else 0


def unmarked(text):
    """What is wrong with the markers: a bash block with one, any other block without."""
    wrong = []
    for kind, target, language, _ in steps(text):
        if language == 'bash':
            if kind:
                wrong.append(f'a bash block marked "{kind}: {target}"')
        elif kind not in ('file', 'append', 'not run'):
            wrong.append(f'a {language or "plain"} block neither written nor marked <!-- not run: reason -->')
        elif not target.strip():
            wrong.append(f'a {kind} marker without a target or a reason')
    return wrong


def broken_links(path):
    """The relative links of a Markdown file that lead to no file."""
    links = re.findall(r'\]\(([^)]+)\)', read(path))
    local = [link.split('#')[0] for link in links if not link.startswith(('http://', 'https://', '#'))]
    return [link for link in local if not os.path.exists(os.path.join(os.path.dirname(path), link))]


def run(text, work, environment, timeout=600):
    """Run the guide's text in `work`; the number of commands run."""
    ran = 0
    for kind, target, language, block in steps(text):
        if kind in ('file', 'append'):
            path = os.path.join(work, target.strip())
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'a' if kind == 'append' else 'w', encoding='utf-8') as handle:
                handle.write(block)
            continue
        if language != 'bash':
            continue
        for command, expected in commands(block):
            result = subprocess.run(['bash', '-c', command], cwd=work, env=environment,
                                    capture_output=True, text=True, timeout=timeout)
            assert result.returncode == expected, \
                f'`{command}` exited {result.returncode}, the guide says {expected}:\n' \
                f'{result.stdout[-2000:]}\n{result.stderr[-2000:]}'
            ran += 1
    return ran
