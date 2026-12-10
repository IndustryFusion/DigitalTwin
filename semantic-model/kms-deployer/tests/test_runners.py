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

"""What the Job's make and its cache check see of the image's environment.

A real deploy of an unchanged package failed on k3d with `unknown command
"diff" for "helm"`: the image sets HELM_PLUGINS, but make ran without it, so
helm did not find the helm-diff plugin that `helmfile apply` needs.
"""

import os
import re

import pytest

from kms_deployer import main

DOCKERFILE = os.path.join(os.path.dirname(__file__), '..', 'Dockerfile')
# Set by the Dockerfile for the image's build or for Python itself only.
NOT_FOR_MAKE = {'DEBIAN_FRONTEND', 'PYTHONUNBUFFERED'}


def _image_env():
    with open(DOCKERFILE, encoding='utf-8') as handle:
        text = handle.read().replace('\\\n', ' ')
    names = set()
    for line in text.splitlines():
        if line.startswith('ENV '):
            names.update(re.findall(r'([A-Z_][A-Z0-9_]*)=', line))
    return names


def test_make_sees_every_variable_the_image_sets():
    names = _image_env()
    assert 'HELM_PLUGINS' in names
    assert names - NOT_FOR_MAKE <= set(main.SYSTEM_ENV)


@pytest.mark.parametrize('runner', [main.make_runner, main.known_runner])
def test_the_runners_pass_helm_plugins(monkeypatch, runner):
    seen = {}

    def fake_run(command, env, **_):
        seen.update(env)

        class Done:
            returncode = 0
        return Done()

    monkeypatch.setenv('HELM_PLUGINS', '/opt/helm-plugins')
    monkeypatch.setattr(main.subprocess, 'run', fake_run)
    run = runner('/nowhere')
    if runner is main.make_runner:
        run('validation-deploy', {'KMS': '/k'})
    else:
        run({'KMS': '/k'})
    assert seen['HELM_PLUGINS'] == '/opt/helm-plugins'
