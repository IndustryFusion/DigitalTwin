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
"""workflow-permissions.py [<workflows directory>] [<repository>]: exit 0 when
every workflow of ours that another one calls asks for no more permissions
than its caller grants (#1601).

GitHub refuses a whole run ("startup_failure", no job runs) when a job of a
called workflow, or the called workflow's top-level `permissions`, asks for
more than the calling job grants, also for a job whose `if` is false. A call
is `uses: ./.github/workflows/X.yaml` or `uses: <repository>/.github/workflows/
X.yaml@<ref>`; the repository defaults to IndustryFusion/DigitalTwin. What a
calling job grants is its own `permissions`, otherwise its workflow's; a job
that calls another workflow passes its grant on, so nested calls are checked
too. A grant nobody wrote down (the repository's default) is not checked.

Prints every call that asks for too much and exits 1 on one, 2 when a
workflow cannot be read.
"""
import os
import re
import sys

import yaml

LEVEL = {'none': 0, 'read': 1, 'write': 2}
SCOPES = ('actions', 'attestations', 'checks', 'contents', 'deployments', 'discussions', 'id-token',
          'issues', 'models', 'packages', 'pages', 'pull-requests', 'repository-projects',
          'security-events', 'statuses')


class Unreadable(Exception):
    pass


def permissions(value):
    """{scope: level} of a `permissions` value; None when none is written."""
    if value is None:
        return None
    if value in ('read-all', 'write-all'):
        level = value.split('-')[0]
        return {scope: level for scope in SCOPES}
    if value == {} or value == '':
        return {}
    if not isinstance(value, dict):
        raise Unreadable(f'permissions {value!r} are neither a map nor read-all/write-all')
    return {str(scope): str(level) for scope, level in value.items()}


def exceeds(asked, granted):
    """The scopes `asked` holds above `granted`, as 'scope: asked > granted'."""
    return [f'{scope}: {level} > {granted.get(scope, "none")}'
            for scope, level in sorted(asked.items())
            if LEVEL.get(level, 2) > LEVEL.get(granted.get(scope, 'none'), 0)]


def called(uses, repository):
    """The file name a job's `uses:` calls, when it is one of our workflows."""
    if not isinstance(uses, str):
        return None
    match = re.fullmatch(r'\./\.github/workflows/([^/@]+\.ya?ml)', uses) \
        or re.fullmatch(re.escape(repository) + r'/\.github/workflows/([^/@]+\.ya?ml)@\S+', uses)
    return match[1] if match else None


def load(directory, name, cache):
    if name not in cache:
        try:
            with open(os.path.join(directory, name), encoding='utf-8') as handle:
                cache[name] = yaml.safe_load(handle) or {}
        except (OSError, yaml.YAMLError) as error:
            raise Unreadable(f'{name}: {error}') from None
    return cache[name]


def check(directory, name, granted, cache, repository, path, problems):
    """Check `name` called with `granted`; `path` names the chain of calls."""
    workflow = load(directory, name, cache)
    top = permissions(workflow.get('permissions'))
    if top is not None:
        problems += [f'{path}: {name} asks at its top for {p}' for p in exceeds(top, granted)]
    for job_name, job in (workflow.get('jobs') or {}).items():
        own = permissions((job or {}).get('permissions'))
        asked = own if own is not None else top
        if asked is not None:
            problems += [f'{path}: job {job_name} of {name} asks for {p}' for p in exceeds(asked, granted)]
        nested = called((job or {}).get('uses'), repository)
        if nested and asked is not None:
            check(directory, nested, asked, cache, repository, path + ' > ' + name + ':' + job_name, problems)


def main(args):
    directory = args[0] if args else '.github/workflows'
    repository = args[1] if len(args) > 1 else 'IndustryFusion/DigitalTwin'
    cache, problems = {}, []
    try:
        names = sorted(n for n in os.listdir(directory) if n.endswith(('.yaml', '.yml')))
        for name in names:
            workflow = load(directory, name, cache)
            top = permissions(workflow.get('permissions'))
            for job_name, job in (workflow.get('jobs') or {}).items():
                target = called((job or {}).get('uses'), repository)
                if not target:
                    continue
                own = permissions(job.get('permissions'))
                granted = own if own is not None else top
                if granted is None:
                    continue
                check(directory, target, granted, cache, repository, name + ':' + job_name, problems)
    except Unreadable as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    except OSError as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
