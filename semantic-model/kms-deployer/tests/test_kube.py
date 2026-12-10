#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""The kubectl adapter: commands and how answers are read."""

import json

import pytest

from kms_deployer.kube import Kube, KubeError
from kms_deployer.lease import Conflict


class Runner:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, args, stdin=None):
        self.calls.append((args, stdin))
        return self.answers.pop(0)


def test_get_configmap():
    runner = Runner([(0, json.dumps({'data': {'a': '1'}, 'binaryData': {'b': 'eA=='}}), '')])

    assert Kube('iff', runner).get('cm') == {'data': {'a': '1'}, 'binaryData': {'b': 'eA=='}}
    assert runner.calls[0][0] == ['-n', 'iff', 'get', 'configmap', 'cm', '-o', 'json',
                                  '--ignore-not-found']


def test_missing_configmap():
    assert Kube('iff', Runner([(0, '', '')])).get('cm') is None


def test_errors_raise():
    with pytest.raises(KubeError):
        Kube('iff', Runner([(1, '', 'forbidden')])).get('cm')


def test_lease_get_create_replace():
    runner = Runner([(0, '', ''), (0, '', ''), (1, '', 'Error from server (AlreadyExists)'),
                     (1, '', 'Operation cannot be fulfilled: the object has been modified')])
    kube = Kube('iff', runner)

    assert kube.leases.get('kms-deployer-model') is None
    kube.leases.create({'metadata': {'name': 'l'}})
    with pytest.raises(Conflict):
        kube.leases.create({'metadata': {'name': 'l'}})
    with pytest.raises(Conflict):
        kube.leases.replace({'metadata': {'name': 'l', 'resourceVersion': '1'}})
    assert runner.calls[1][0][-3:] == ['create', '-f', '-']
    assert runner.calls[3][0][-3:] == ['replace', '-f', '-']


def test_pod_running():
    runner = Runner([(0, json.dumps({'status': {'phase': 'Running'}, 'metadata': {}}), ''),
                     (0, json.dumps({'status': {'phase': 'Running'},
                                     'metadata': {'deletionTimestamp': 'x'}}), ''),
                     (0, '', ''),
                     (0, json.dumps({'status': {'phase': 'Failed'}, 'metadata': {}}), '')])
    kube = Kube('iff', runner)

    assert [kube.leases.pod_running('p') for _ in range(4)] == [True, False, False, False]


def test_merge_patches_the_configmap():
    runner = Runner([(0, '', '')])
    Kube('iff', runner).merge('cm', {'a': '1', 'b': None})
    args, _ = runner.calls[0]
    assert args[:6] == ['-n', 'iff', 'patch', 'configmap', 'cm', '--type']
    assert args[6] == 'merge' and json.loads(args[8]) == {'data': {'a': '1', 'b': None}}


def test_merge_creates_a_missing_configmap():
    runner = Runner([(1, '', 'Error from server (NotFound): configmaps "cm" not found'), (0, '', '')])
    Kube('iff', runner).merge('cm', {'a': '1', 'b': None})
    args, stdin = runner.calls[1]
    assert args == ['-n', 'iff', 'create', '-f', '-']
    created = json.loads(stdin)
    assert created['kind'] == 'ConfigMap' and created['metadata']['name'] == 'cm'
    assert created['data'] == {'a': '1'}


def test_merge_patches_again_when_another_job_created_it_meanwhile():
    runner = Runner([(1, '', 'Error from server (NotFound)'), (1, '', 'Error from server (AlreadyExists)'),
                     (0, '', '')])
    Kube('iff', runner).merge('cm', {'a': '1'})
    assert runner.calls[2][0][2] == 'patch'


def test_merge_errors_raise():
    with pytest.raises(KubeError):
        Kube('iff', Runner([(1, '', 'forbidden')])).merge('cm', {'a': '1'})
