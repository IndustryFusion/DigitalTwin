#!/usr/bin/env python3
#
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
#
"""check_python_lock.py <lock> [<pip freeze output>]: exit 0 when the Python
packages installed are exactly those of the lock, at its versions (#1597).

Without a second argument it runs `pip freeze` of this interpreter. pip,
setuptools and wheel come with the interpreter; they count only when the lock
pins them.
Prints every difference and exits 1 on one, 2 on a lock it cannot read."""
import re
import subprocess
import sys

OWN = ('pip', 'setuptools', 'wheel')
PIN = re.compile(r'^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;\\]+)')


def name(text):
    return re.sub(r'[-_.]+', '-', text).lower()


def pins(lines):
    """{normalised name: version} of every `name==version` line"""
    found = {}
    for line in lines:
        match = PIN.match(line)
        if match:
            found[name(match[1])] = match[2]
    return found


def main(args):
    try:
        with open(args[0], encoding='utf-8') as handle:
            locked = pins(handle)
    except (IndexError, OSError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    if not locked:
        print(f'error: {args[0]} pins no package', file=sys.stderr)
        return 2
    if len(args) > 1:
        with open(args[1], encoding='utf-8') as handle:
            frozen = handle.read()
    else:
        frozen = subprocess.run([sys.executable, '-m', 'pip', 'freeze', '--all'], check=True,
                                capture_output=True, text=True).stdout
    installed = {k: v for k, v in pins(frozen.splitlines()).items() if k not in OWN or k in locked}
    differences = [f'not locked: {k}=={installed[k]}' for k in sorted(installed.keys() - locked.keys())]
    differences += [f'not installed: {k}=={locked[k]}' for k in sorted(locked.keys() - installed.keys())]
    differences += [f'other version: {k}=={installed[k]}, locked {locked[k]}'
                    for k in sorted(installed.keys() & locked.keys()) if installed[k] != locked[k]]
    for difference in differences:
        print(difference, file=sys.stderr)
    return 1 if differences else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
