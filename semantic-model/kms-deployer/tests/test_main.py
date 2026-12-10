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

"""contracts/kms-deployer: one run of the Job, end to end with fakes."""

import json
import os
import shutil

import pytest

from semforge.package.archive import pack

from kms_deployer import main
from conftest import FakeBroker, FakeConfigMaps, entity, prop, write_package
from test_lease import FakeLeases, held

STATE = 'https://example.org/ex/hasState'


class FakeMake:
    def __init__(self, code=0, result=None):
        self.calls = []
        self.code = code
        self.result = result

    def __call__(self, target, env):
        self.calls.append((target, dict(env)))
        if self.result is not None and env.get('KMS_DEPLOYER_VALIDATION_RESULT'):
            with open(env['KMS_DEPLOYER_VALIDATION_RESULT'], 'w') as handle:
                json.dump(self.result, handle)
        return self.code


@pytest.fixture
def world(tmp_path):
    root = write_package(str(tmp_path / 'p'), [entity('urn:a', **{STATE: prop('on')})], name='p')
    packed = pack(root, str(tmp_path / 'p-1.0.0.kms.zip'))
    incoming = tmp_path / 'incoming'
    incoming.mkdir()

    class World:
        pass
    w = World()
    w.packed = packed
    w.incoming = str(incoming)
    w.lines = []
    w.deps = main.Deps(
        leases=FakeLeases(), configmaps=FakeConfigMaps(), broker=FakeBroker(),
        make=FakeMake(result={'decision': 'replace', 'job': 'j1', 'fingerprint': 'f1'}),
        log=w.lines.append, work=str(tmp_path / 'work'))
    w.env = {'TARGET': 'validation', 'ACTION': 'deploy', 'PACKAGE_SOURCE': 'copy',
             'PACKAGE_DIR': w.incoming, 'COPY_TIMEOUT': '1', 'POD_NAME': 'pod-1',
             'JOB_NAME': 'job-1', 'TERMINATION_LOG': str(tmp_path / 'termination-log'),
             'SHARED_JOINS': 'true', 'NOT_ALLOWED': 'x'}

    def copy_in():
        shutil.copy(packed.path, os.path.join(w.incoming, 'package.kms.zip'))
        open(os.path.join(w.incoming, '.complete'), 'w').close()
    w.copy_in = copy_in

    def result():
        with open(w.env['TERMINATION_LOG']) as handle:
            return json.load(handle)
    w.result = result
    return w


def test_validation_deploy(world):
    """Scenario: Deploying a validation (unit level: the make target and its environment)."""
    world.copy_in()

    code = main.run(world.env, world.deps)

    assert code == 0
    target, env = world.deps.make.calls[0]
    assert target == 'validation-deploy'
    assert os.path.isfile(os.path.join(env['KMS'], 'kms.yaml'))
    assert env['SHARED_JOINS'] == 'true' and 'NOT_ALLOWED' not in env
    assert env['KAFKA_MODE'] == 'direct'
    assert env['KMS_DEPLOYER_PACKAGE_DIGEST'] == world.packed.digest
    result = world.result()
    assert result['outcome'] == 'succeeded'
    assert result['package'] == {'name': 'p', 'version': '1.0.0', 'digest': world.packed.digest}
    assert result['validation'] == {'decision': 'replace', 'job': 'j1', 'fingerprint': 'f1'}
    assert world.deps.leases.get('kms-deployer-validation')['spec']['holderIdentity'] == ''


def test_a_lease_that_cannot_be_released_keeps_the_result(world):
    """A deploy that succeeded still writes its result when releasing the
    Lease fails (the API server unreachable); the Lease then expires."""
    from kms_deployer.kube import KubeError
    world.copy_in()
    leases = world.deps.leases
    real_get = leases.get

    def get(name):
        if world.deps.make.calls:
            raise KubeError('the API server is not reachable')
        return real_get(name)
    leases.get = get

    code = main.run(world.env, world.deps)

    assert code == 0
    assert world.result()['outcome'] == 'succeeded'
    assert any('could not be released' in line for line in world.lines)


def test_steps_in_the_log(world):
    """Scenario: Following a deploy."""
    world.copy_in()
    main.run(world.env, world.deps)

    steps = [line.split('kms-deployer: ', 1)[1] for line in world.lines if line.startswith('20')]
    names = [s.split(' ')[0] for s in steps]
    assert names == ['lease', 'lease', 'fetch', 'fetch', 'verify', 'verify', 'deploy', 'deploy']
    assert all(' started' in s or ' completed' in s for s in steps)
    assert world.lines[-1].startswith('kms-deployer result: ')


def test_validation_undeploy_takes_no_package(world):
    """Scenario: Undeploying a validation."""
    env = dict(world.env, ACTION='undeploy')
    del env['PACKAGE_SOURCE']

    assert main.run(env, world.deps) == 0
    assert world.deps.make.calls[0][0] == 'validation-undeploy'


def test_a_failed_step(world):
    """Scenario: A failed step."""
    world.copy_in()
    world.deps.make.code = 2

    assert main.run(world.env, world.deps) == 1
    assert world.result()['step'] == 'deploy'


@pytest.mark.parametrize('change', [
    {'TARGET': 'everything'}, {'ACTION': 'redeploy'}, {'PACKAGE_SOURCE': 'ftp'},
    {'ACTION': 'undeploy'}, {'DRY_RUN': 'maybe'},
    {'PACKAGE_SOURCE': 'url', 'PACKAGE_URL': 'http://example.org/p', 'PACKAGE_DIGEST': 'sha256:1'},
])
def test_invalid_parameters(world, change):
    """Scenario: Invalid parameters (undeploy with a package source included)."""
    env = dict(world.env, **change)

    assert main.run(env, world.deps) == 2
    assert world.result()['outcome'] == 'invalid'
    assert world.deps.make.calls == []
    assert world.deps.leases.get('kms-deployer-validation') is None


def test_busy(world):
    """Scenario: A second caller (unit level)."""
    held(world.deps.leases, 'validation', 'job-0/pod-0')
    world.deps.leases.running.add('pod-0')

    assert main.run(world.env, world.deps) == 4
    result = world.result()
    assert result['outcome'] == 'busy' and result['lease']['holder'] == 'job-0/pod-0'
    assert world.deps.make.calls == []


def test_took_over(world):
    held(world.deps.leases, 'validation', 'job-0/pod-0')
    world.copy_in()

    assert main.run(world.env, world.deps) == 0
    assert world.result()['lease']['tookOverFrom'] == 'job-0/pod-0'


def test_nothing_copied(world):
    assert main.run(world.env, world.deps) == 3
    assert world.result()['step'] == 'fetch'


MODEL = {'TARGET': 'model', 'ACTION': 'import'}


def test_model_import(world):
    world.copy_in()
    env = dict(world.env, REQUESTED_BY='alice', **MODEL)

    assert main.run(env, world.deps) == 0
    result = world.result()
    assert result['action'] == 'import' and result['model'] == {'entities': 1, 'create': 1, 'update': 0}
    assert result['package']['digest'] == world.packed.digest
    assert set(world.deps.broker.entities) == {'urn:a'}
    assert world.deps.make.calls == []
    assert world.deps.configmaps.maps == {}          # no deployment state is kept


def test_model_import_twice(world):
    """Scenario: Imported twice."""
    world.copy_in()
    assert main.run(dict(world.env, **MODEL), world.deps) == 0
    world.copy_in()
    world.deps.work += '-second'          # a second Job: a fresh pod, a fresh directory

    assert main.run(dict(world.env, **MODEL), world.deps) == 0
    assert world.result()['model'] == {'entities': 1, 'create': 0, 'update': 1}


def test_model_dry_run(world):
    world.copy_in()

    assert main.run(dict(world.env, DRY_RUN='true', **MODEL), world.deps) == 0
    assert world.result()['model']['create'] == 1 and world.result()['dryRun'] is True
    assert world.deps.broker.entities == {}


@pytest.mark.parametrize('action', ['deploy', 'undeploy'])
def test_the_model_takes_only_import(world, action):
    """Scenario: Invalid parameters (the model target)."""
    env = dict(world.env, TARGET='model', ACTION=action)
    if action == 'undeploy':
        del env['PACKAGE_SOURCE']

    assert main.run(env, world.deps) == 2
    assert 'import' in world.result()['message']


def test_the_validation_takes_no_import(world):
    assert main.run(dict(world.env, ACTION='import'), world.deps) == 2
    assert world.deps.make.calls == []


def test_import_needs_a_package(world):
    env = dict(world.env, **MODEL)
    del env['PACKAGE_SOURCE']

    assert main.run(env, world.deps) == 2


def test_a_package_without_a_main_model(world, tmp_path):
    """Scenario: No main model."""
    root = write_package(str(tmp_path / 'empty'), [], name='empty')
    packed = pack(root, str(tmp_path / 'empty.kms.zip'))
    shutil.copy(packed.path, os.path.join(world.incoming, 'package.kms.zip'))
    open(os.path.join(world.incoming, '.complete'), 'w').close()

    assert main.run(dict(world.env, **MODEL), world.deps) == 5
    assert world.result()['outcome'] == 'precondition'
    assert world.deps.broker.calls == []


def test_requested_by_is_logged_and_in_the_result(world):
    world.copy_in()

    assert main.run(dict(world.env, REQUESTED_BY='alice', **MODEL), world.deps) == 0
    assert world.result()['requestedBy'] == 'alice'
    assert any('requested by alice' in line for line in world.lines)


def test_a_tie_in_the_model_is_rejected(world, tmp_path):
    root = write_package(str(tmp_path / 'tie'), [entity('urn:a', **{STATE: [
        prop(1, '2026-01-01T10:00:00.000Z'), prop(2, '2026-01-01T10:00:00.000Z')]})], name='tie')
    packed = pack(root, str(tmp_path / 'tie.kms.zip'))
    shutil.copy(packed.path, os.path.join(world.incoming, 'package.kms.zip'))
    open(os.path.join(world.incoming, '.complete'), 'w').close()

    assert main.run(dict(world.env, **MODEL), world.deps) == 3
    assert 'urn:a' in world.result()['message']
    assert world.deps.broker.entities == {}


def test_validation_undeploy_dry_run_reports_what_is_deployed(world):
    world.deps.configmaps.put('shacl-validation-fingerprint', {
        'fingerprint': 'f', 'job': 'j', 'package.name': 'p', 'package.version': '1.0.0',
        'package.digest': 'sha256:x'})
    env = dict(world.env, ACTION='undeploy', DRY_RUN='true')
    del env['PACKAGE_SOURCE']

    assert main.run(env, world.deps) == 0
    result = world.result()
    assert result['package']['digest'] == 'sha256:x' and result['validation']['job'] == 'j'
    assert world.deps.make.calls == []


def test_validation_deploy_dry_run(world):
    world.copy_in()
    world.deps.make.result = {'decision': 'unchanged', 'job': 'j1', 'fingerprint': 'f1'}

    assert main.run(dict(world.env, DRY_RUN='true'), world.deps) == 0
    assert world.deps.make.calls[0][1]['DRY_RUN'] == 'true'
    assert world.result()['validation']['decision'] == 'unchanged'


def test_a_lost_lease_fails_the_run(world, monkeypatch):
    world.copy_in()
    original = main.Lease.acquire

    def acquire_then_lose(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.lost = True
        return self
    monkeypatch.setattr(main.Lease, 'acquire', acquire_then_lose)

    assert main.run(world.env, world.deps) == 1
    assert 'Lease' in world.result()['message']
    assert world.deps.make.calls == []


# -- the dry-run cache: a dry run of the deployed package answers at once -------

CACHED = {'decision': 'unchanged', 'job': 'j1', 'fingerprint': 'f1', 'cached': True}


class FakeKnown(FakeMake):
    """deploy_validation.sh KNOWN_ONLY: called with the environment only."""

    def __call__(self, env):
        return super().__call__('known', env)


def _cache(world, code=0, result=None, build_id='build-1'):
    world.deps.build_id = build_id
    world.deps.known = FakeKnown(code=code, result=result)


def test_a_dry_run_of_the_deployed_package_answers_from_the_cache(world):
    """Scenario: A dry run of what is deployed."""
    world.copy_in()
    _cache(world, result=CACHED)

    assert main.run(dict(world.env, DRY_RUN='true'), world.deps) == 0
    assert world.deps.make.calls == []
    _, env = world.deps.known.calls[0]
    assert env['KMS_DEPLOYER_PACKAGE_DIGEST'] == world.packed.digest
    assert env['KMS_DEPLOYER_BUILD_KEY'] == main.build_key(world.env, 'build-1')
    assert env['DRY_RUN'] == 'true'
    result = world.result()
    assert result['outcome'] == 'succeeded' and result['validation'] == CACHED
    assert any('from the cache' in line for line in world.lines)


@pytest.mark.parametrize('code', [3, 1])
def test_a_dry_run_of_anything_else_builds(world, code):
    """Not known (3), or the check failed (1): built as without a cache."""
    world.copy_in()
    _cache(world, code=code)

    assert main.run(dict(world.env, DRY_RUN='true'), world.deps) == 0
    target, env = world.deps.make.calls[0]
    assert target == 'validation-deploy'
    assert env['KMS_DEPLOYER_BUILD_KEY'] == main.build_key(world.env, 'build-1')
    assert world.result()['validation'] == {'decision': 'replace', 'job': 'j1', 'fingerprint': 'f1'}


def test_a_real_deploy_always_builds_and_records_the_build_key(world):
    """A real deploy of an unchanged package re-applies the release (the repair
    path), which needs the build; it records the key for later dry runs."""
    world.copy_in()
    _cache(world, result=CACHED)

    assert main.run(world.env, world.deps) == 0
    assert world.deps.known.calls == []
    assert world.deps.make.calls[0][1]['KMS_DEPLOYER_BUILD_KEY'] == main.build_key(world.env, 'build-1')


@pytest.mark.parametrize('dry, progress', [('false', 'true'), ('true', None)])
def test_a_real_deploy_asks_the_resync_for_its_progress(world, dry, progress):
    """The resync's `kms-deployer progress:` lines say when the validation
    runs and catches up (contracts/kms-deployer); a dry run has none."""
    world.copy_in()
    _cache(world, code=3)

    assert main.run(dict(world.env, DRY_RUN=dry), world.deps) == 0
    assert world.deps.make.calls[0][1].get('KMS_DEPLOYER_PROGRESS') == progress


def test_without_a_build_id_there_is_no_cache(world):
    world.copy_in()
    _cache(world, result=CACHED, build_id='')

    assert main.run(dict(world.env, DRY_RUN='true'), world.deps) == 0
    assert world.deps.known.calls == []
    assert 'KMS_DEPLOYER_BUILD_KEY' not in world.deps.make.calls[0][1]


def test_the_build_key_names_the_build_inputs():
    """The image's build inputs and every setting that changes the build;
    not what only changes how it is deployed."""
    env = {'SPARQL_ENGINE': 'classic', 'KAFKA_HEAP_OPTS': '-Xmx1G'}
    key = main.build_key(env, 'build-1')
    assert key.startswith('sha256:') and key == main.build_key(dict(env), 'build-1')
    assert key != main.build_key(env, 'build-2')
    assert key != main.build_key(dict(env, SPARQL_ENGINE='ladder'), 'build-1')
    assert key != main.build_key(dict(env, HELMFILE_ENVIRONMENT='production'), 'build-1')
    assert key == main.build_key(dict(env, KAFKA_HEAP_OPTS='-Xmx2G'), 'build-1')
    assert main.build_key(env, '') == ''
