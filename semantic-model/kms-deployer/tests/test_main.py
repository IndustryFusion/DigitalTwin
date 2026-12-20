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


@pytest.mark.parametrize('dry', ['true', 'false'])
def test_a_published_context_the_broker_cannot_load_rejects_the_import(world, tmp_path, dry):
    """gh-1568: the dry run finds what the import would fail on, and neither writes."""
    published = 'https://example.org/unpublished/context.jsonld'
    root = write_package(str(tmp_path / 'ctx'), [entity('urn:a', **{STATE: prop(1)})], name='ctx', published=published)
    packed = pack(root, str(tmp_path / 'ctx.kms.zip'))
    shutil.copy(packed.path, os.path.join(world.incoming, 'package.kms.zip'))
    open(os.path.join(world.incoming, '.complete'), 'w').close()
    world.deps.broker.contexts[published] = 'not JSON: HTTP 200 with text/html'

    assert main.run(dict(world.env, DRY_RUN=dry, **MODEL), world.deps) == 3
    result = world.result()
    assert (result['outcome'], result['step'], result['dryRun']) == ('rejected', 'import', dry == 'true')
    assert published in result['message'] and 'context.published in kms.yaml' in result['message']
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


# -- the prepared build (design 15) -------------------------------------------

from kms_deployer import prepared  # noqa: E402

PREPARED_URL = 'http://xana.iff.svc:8080/internal/kms/packages/x/prepared'


class FakeStore:
    """The package server's prepared builds: PUT keeps, GET gives back."""

    def __init__(self, fail_upload=None):
        self.kept = {}
        self.fail_upload = fail_upload
        self.calls = []

    def upload(self, url, archive, key):
        self.calls.append(('PUT', url, key))
        if self.fail_upload:
            raise prepared.PrepareFailed(self.fail_upload)
        with open(archive, 'rb') as handle:
            self.kept[url] = (key, handle.read())

    def download(self, url, target):
        self.calls.append(('GET', url))
        if url not in self.kept:
            raise prepared.NotUsable(f'none is stored at {url}')
        key, body = self.kept[url]
        with open(target, 'wb') as handle:
            handle.write(body)
        return key


class PrepareMake(FakeMake):
    """validation-prepare fills PREPARED_OUT as shacl2flink does."""

    fingerprint = None

    def __call__(self, target, env):
        if target == 'validation-prepare' and self.code == 0:
            out = env['PREPARED_OUT']
            for part, text in (('output/rdf.postgres', 'INSERT;\n'), ('chart/Chart.yaml', 'name: shacl\n'),
                               ('merged/shacl.ttl', ''), ('merged/knowledge.ttl', ''),
                               ('fingerprint', self.fingerprint)):
                if text is None:
                    continue
                os.makedirs(os.path.dirname(os.path.join(out, part)), exist_ok=True)
                with open(os.path.join(out, part), 'w') as handle:
                    handle.write(text)
        return super().__call__(target, env)


FINGERPRINT = 'a' * 64


def _prepare_world(world, code=0, fail_upload=None, fingerprint=FINGERPRINT + '\n'):
    world.deps.build_id = 'build-1'
    world.deps.store = FakeStore(fail_upload)
    world.deps.make = PrepareMake(code=code, result={'decision': 'replace', 'job': 'j1', 'fingerprint': 'f1'})
    world.deps.make.fingerprint = fingerprint
    world.key = main.build_key(world.env, 'build-1')
    return dict(world.env, TARGET='package', ACTION='verify', PREPARED_URL=PREPARED_URL,
                PACKAGE_DIGEST=world.packed.digest)


def test_verify_prepares_the_build_once_and_records_it(world):
    world.copy_in()
    env = _prepare_world(world)

    assert main.run(env, world.deps) == 0
    target, make_env = world.deps.make.calls[0]
    assert target == 'validation-prepare'
    assert make_env['KMS'] and make_env['PREPARED_OUT']
    assert world.deps.leases.leases == {}
    result = world.result()
    assert result['outcome'] == 'succeeded' and result['target'] == 'package'
    assert result['prepared'] is True and result['prepareMessage'] is None
    assert result['build'] == world.key
    key, body = world.deps.store.kept[PREPARED_URL]
    assert key == world.key
    found = prepared.entry(world.deps.configmaps, world.packed.digest)
    assert found['build'] == world.key and found['size'] == len(body)
    assert found['sha256'] == __import__('hashlib').sha256(body).hexdigest()
    assert (found['name'], found['version'], found['job']) == ('p', world.packed.version, 'job-1')
    assert prepared.current_build(world.deps.configmaps) == world.key
    # what a deploy of it compares with the kept fingerprint: a GUI tells
    # unchanged from replace without a Job
    assert found['fingerprint'] == FINGERPRINT


@pytest.mark.parametrize('fingerprint', [None, '', 'f1\n', 'A' * 64, 'a' * 63 + '\n'])
def test_a_build_without_a_fingerprint_is_not_prepared(world, fingerprint):
    world.copy_in()
    env = _prepare_world(world, fingerprint=fingerprint)

    assert main.run(env, world.deps) == 0
    result = world.result()
    assert result['outcome'] == 'succeeded'
    assert result['prepared'] is False and 'fingerprint' in result['prepareMessage']
    assert prepared.entry(world.deps.configmaps, world.packed.digest) is None
    assert world.deps.store.kept == {}


def test_a_rejected_package_is_not_prepared(world):
    world.copy_in()
    env = _prepare_world(world)
    env['PACKAGE_DIGEST'] = 'sha256:' + '0' * 64

    assert main.run(env, world.deps) == 3
    assert world.deps.make.calls == []
    result = world.result()
    assert result['outcome'] == 'rejected' and result['prepared'] is False


@pytest.mark.parametrize('code, fail_upload, says', [
    (2, None, 'make validation-prepare exited with 2'),
    (0, 'the server answered 413', 'the server answered 413'),
])
def test_a_build_that_fails_does_not_reject_the_package(world, code, fail_upload, says):
    world.copy_in()
    env = _prepare_world(world, code=code, fail_upload=fail_upload)

    assert main.run(env, world.deps) == 0
    result = world.result()
    assert result['outcome'] == 'succeeded' and result['prepared'] is False
    assert says in result['prepareMessage']
    assert prepared.entry(world.deps.configmaps, world.packed.digest) is None


def test_verify_without_a_store_only_verifies(world):
    world.copy_in()
    env = _prepare_world(world)
    del env['PREPARED_URL']

    assert main.run(env, world.deps) == 0
    assert world.deps.make.calls == []
    result = world.result()
    assert result['prepared'] is False and 'PREPARED_URL' in result['prepareMessage']


def test_a_package_target_is_never_a_dry_run(world):
    env = _prepare_world(world)
    assert main.run(dict(env, DRY_RUN='true'), world.deps) == 2


def test_the_build_key_action_records_the_current_key(world):
    env = _prepare_world(world)
    env = {k: v for k, v in env.items() if not k.startswith('PACKAGE_') and k != 'PREPARED_URL'}

    assert main.run(dict(env, ACTION='build-key'), world.deps) == 0
    assert prepared.current_build(world.deps.configmaps) == world.key
    assert world.result()['build'] == world.key
    assert world.deps.leases.leases == {}


def test_every_job_records_the_current_build_key(world):
    world.copy_in()
    _prepare_world(world)

    assert main.run(world.env, world.deps) == 0
    assert prepared.current_build(world.deps.configmaps) == world.key


def _prepared_for_deploy(world):
    """A verify Job ran before: the build is stored and recorded."""
    world.copy_in()
    env = _prepare_world(world)
    assert main.run(env, world.deps) == 0
    world.deps.make.calls.clear()
    world.lines.clear()
    shutil.rmtree(world.deps.work)       # a Job has a work directory of its own
    return dict(world.env, PACKAGE_SOURCE='url', PACKAGE_URL='http://xana.iff.svc/p',
                PACKAGE_DIGEST=world.packed.digest, PREPARED_URL=PREPARED_URL)


def test_a_deploy_of_a_prepared_package_neither_fetches_nor_builds(world):
    env = _prepared_for_deploy(world)

    assert main.run(env, world.deps) == 0
    target, make_env = world.deps.make.calls[0]
    assert target == 'validation-deploy'
    assert 'KMS' not in make_env
    assert os.path.isfile(os.path.join(make_env['PREPARED'], 'chart', 'Chart.yaml'))
    assert make_env['KMS_DEPLOYER_PACKAGE_DIGEST'] == world.packed.digest
    assert make_env['KMS_DEPLOYER_PACKAGE_NAME'] == 'p'
    result = world.result()
    assert result['outcome'] == 'succeeded' and result['prepared'] is True
    assert result['package'] == {'name': 'p', 'version': world.packed.version, 'digest': world.packed.digest}
    assert any(' kms-deployer: prepared completed' in line for line in world.lines)
    assert not any(' kms-deployer: fetch started' in line for line in world.lines)


@pytest.mark.parametrize('spoil, says', [
    (lambda world: world.deps.store.kept.update(
        {PREPARED_URL: (world.key, world.deps.store.kept[PREPARED_URL][1] + b'x')}), 'sha256'),
    (lambda world: world.deps.store.kept.update(
        {PREPARED_URL: ('sha256:other', world.deps.store.kept[PREPARED_URL][1])}), 'build key'),
    (lambda world: world.deps.store.kept.clear(), 'none is stored'),
    (lambda world: world.deps.configmaps.merge(prepared.CONFIGMAP, {world.packed.digest[7:]: None}),
     'no prepared build is recorded'),
    (lambda world: setattr(world.deps, 'build_id', 'build-2'), 'another build key'),
], ids=['tampered', 'other key header', 'not stored', 'not recorded', 'other image'])
def test_a_prepared_build_that_does_not_match_is_not_used(world, spoil, says):
    env = dict(_prepared_for_deploy(world), PACKAGE_SOURCE='copy')
    spoil(world)
    world.copy_in()

    assert main.run(env, world.deps) == 0, '\n'.join(world.lines)
    usable = [line for line in world.lines if 'prepared build not usable' in line]
    assert usable and says in usable[-1]
    # built as without a prepared build
    target, make_env = world.deps.make.calls[0]
    assert target == 'validation-deploy' and make_env['KMS'] and 'PREPARED' not in make_env
    assert world.result()['prepared'] is False
