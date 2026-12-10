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

"""The Job's entrypoint (contracts/kms-deployer).

Parameters (environment):
  TARGET          validation | model
  ACTION          deploy | undeploy
  DRY_RUN         true | false (default false)
  PACKAGE_SOURCE  url | copy (deploy only)
  PACKAGE_URL, PACKAGE_DIGEST     with url
  PACKAGE_DIR, COPY_TIMEOUT       with copy (default /package/incoming, 300 s)
  REQUESTED_BY    who asked, recorded with a model
  POD_NAME, JOB_NAME, NAMESPACE   from the Job template (downward API)
  build settings of `make flink-deploy`: see PASSED

Order: parameters (exit 2), Lease (exit 4), package (exit 3), target (exit 1
or 5), then the result in the termination message and the log, and the exit
code. The Lease is released whatever happened.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

from . import source
from .lease import Busy, Lease
from .model import ModelRejected, read_model
from .model_target import NothingDeployed, deploy as model_deploy, undeploy as model_undeploy
from .record import Record
from .result import Result, write

TARGETS = ('validation', 'model')
ACTIONS = ('deploy', 'undeploy')
FINGERPRINT = 'shacl-validation-fingerprint'
# What a caller may set for the validation build and deploy, nothing else.
PASSED = ('SPARQL_ENGINE', 'SHARED_JOINS', 'AGGREGATE_HORIZON', 'AGGREGATE_VERSIONS',
          'NOROCKSDB', 'CHECKPOINT', 'HELMFILE_ENVIRONMENT', 'KAFKA_BOOTSTRAP',
          'KAFKA_HEAP_OPTS')
PASSED_PREFIXES = ('VALIDATION_', 'RESYNC_')
SHACL2FLINK = '/opt/kms-deployer/semantic-model/shacl2flink'


class StepFailed(Exception):
    def __init__(self, message, outcome='failed'):
        super().__init__(message)
        self.outcome = outcome


@dataclass
class Deps:
    leases: object
    configmaps: object
    broker: object
    make: object
    log: object = print
    work: str = ''


def _stamp():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _parameters(env):
    target, action = env.get('TARGET', ''), env.get('ACTION', '')
    if target not in TARGETS:
        raise source.Invalid(f'TARGET must be one of {", ".join(TARGETS)}, not "{target}"')
    if action not in ACTIONS:
        raise source.Invalid(f'ACTION must be one of {", ".join(ACTIONS)}, not "{action}"')
    dry = env.get('DRY_RUN', 'false').lower()
    if dry not in ('true', 'false', ''):
        raise source.Invalid(f'DRY_RUN must be true or false, not "{dry}"')
    kind = env.get('PACKAGE_SOURCE', '')
    if action == 'undeploy' and kind:
        raise source.Invalid('undeploy takes no package: PACKAGE_SOURCE must be unset')
    if action == 'deploy':
        if kind not in ('url', 'copy'):
            raise source.Invalid(f'PACKAGE_SOURCE must be url or copy, not "{kind}"')
        if kind == 'url':
            source.check_url(env.get('PACKAGE_URL', ''))
            if not env.get('PACKAGE_DIGEST', '').startswith('sha256:'):
                raise source.Invalid('PACKAGE_DIGEST (sha256:…) is required with PACKAGE_SOURCE=url')
    return target, action, dry == 'true', kind


def _make_env(env, tree, verified, dry, result_file):
    passed = {k: v for k, v in env.items()
              if k in PASSED or k.startswith(PASSED_PREFIXES)}
    passed.update({'KAFKA_MODE': 'direct', 'KMS_DEPLOYER_VALIDATION_RESULT': result_file})
    if tree:
        passed.update({'KMS': tree, 'KMS_DEPLOYER_PACKAGE_NAME': verified.name,
                       'KMS_DEPLOYER_PACKAGE_VERSION': verified.version,
                       'KMS_DEPLOYER_PACKAGE_DIGEST': verified.digest})
    if dry:
        passed['DRY_RUN'] = 'true'
    return passed


def run(env, deps):
    log = deps.log
    result = Result(target=env.get('TARGET', ''), action=env.get('ACTION', ''))
    lease = None
    current = ['parameters']
    work = deps.work or tempfile.mkdtemp(prefix='kms-deployer-')
    os.makedirs(work, exist_ok=True)

    @contextmanager
    def step(name):
        current[0] = name
        log(f'{_stamp()} kms-deployer: {name} started')
        try:
            yield
        except BaseException as exc:
            log(f'{_stamp()} kms-deployer: {name} failed: {exc}')
            raise
        log(f'{_stamp()} kms-deployer: {name} completed')

    def check_lease():
        if lease is not None and lease.lost:
            raise StepFailed('the Lease was lost to another deploy; stopped')

    try:
        target, action, dry, kind = _parameters(env)
        result.dry_run = dry
        identity = f'{env.get("JOB_NAME", "local")}/{env.get("POD_NAME", "local")}'
        with step('lease'):
            lease = Lease(deps.leases, target, identity).acquire()
        result.lease = {'holder': identity}
        if lease.took_over_from:
            result.lease['tookOverFrom'] = lease.took_over_from
            log(f'kms-deployer: took over the stale Lease of {lease.took_over_from}')
        lease.start_renewing()

        verified, tree = None, ''
        if action == 'deploy':
            with step('fetch'):
                if kind == 'url':
                    archive = source.fetch(env['PACKAGE_URL'], env['PACKAGE_DIGEST'],
                                           os.path.join(work, 'package.kms.zip'),
                                           token_file=env.get('PACKAGE_TOKEN_FILE', source.TOKEN_FILE))
                else:
                    archive = source.wait_copy(env.get('PACKAGE_DIR', '/package/incoming'),
                                               timeout=float(env.get('COPY_TIMEOUT', '300')))
            with step('verify'):
                verified = source.verify(archive, env.get('PACKAGE_DIGEST', ''),
                                         os.path.join(work, 'package'))
                tree = verified.tree
                result.package = {'name': verified.name, 'version': verified.version,
                                  'digest': verified.digest}
                log(f'kms-deployer: package {verified.name} {verified.version} {verified.digest}')
        check_lease()

        with step(action):
            if target == 'validation':
                _validation(env, deps, result, action, dry, tree, verified, work)
            else:
                _model(env, deps, result, action, dry, tree, verified)
        check_lease()
        result.outcome = 'succeeded'
    except source.Invalid as exc:
        result.fail('parameters', exc, 'invalid')
    except Busy as exc:
        result.fail(current[0], exc, 'busy')
        result.lease = {'holder': exc.holder, 'since': exc.since}
    except (source.Rejected, ModelRejected) as exc:
        result.fail(current[0], exc, 'rejected')
    except NothingDeployed as exc:
        result.fail(current[0], exc, 'precondition')
    except StepFailed as exc:
        result.fail(current[0], exc, exc.outcome)
    except Exception as exc:          # anything else is a failed step, named
        result.fail(current[0], f'{type(exc).__name__}: {exc}')
    finally:
        if lease is not None:
            try:
                lease.release()
            except Exception as exc:  # noqa: BLE001 - the result comes first; the Lease expires
                log(f'kms-deployer: the Lease could not be released, it expires on its own: {exc}')
        if not deps.work:
            shutil.rmtree(work, ignore_errors=True)
    write(result, env.get('TERMINATION_LOG', '/dev/termination-log'), out=log)
    return result.code


def _validation(env, deps, result, action, dry, tree, verified, work):
    if action == 'undeploy' and dry:
        kept = deps.configmaps.get(FINGERPRINT)
        data = (kept or {}).get('data') or {}
        result.package = {k[len('package.'):]: v for k, v in data.items() if k.startswith('package.')}
        result.validation = {k: data[k] for k in ('job', 'fingerprint') if k in data}
        result.message = 'would undeploy this validation' if kept else 'no validation is recorded as deployed'
        return
    result_file = os.path.join(work, 'validation-result.json')
    code = deps.make(f'validation-{action}', _make_env(env, tree, verified, dry, result_file))
    if os.path.exists(result_file):
        with open(result_file, encoding='utf-8') as handle:
            result.validation = json.load(handle)
    if code != 0:
        raise StepFailed(f'make validation-{action} exited with {code}; see the log above')


def _model(env, deps, result, action, dry, tree, verified):
    record = Record(deps.configmaps)
    if action == 'deploy':
        entities = read_model(tree)
        package = {'name': verified.name, 'version': verified.version, 'digest': verified.digest}
        result.model = model_deploy(entities, package, record, deps.broker, dry_run=dry,
                                    log=deps.log, requested_by=env.get('REQUESTED_BY', ''))
    else:
        state = record.load()
        if state is not None:
            result.package = dict(state.package)
        result.model = model_undeploy(record, deps.broker, dry_run=dry, log=deps.log)


# -- production wiring --------------------------------------------------------

SYSTEM_ENV = ('PATH', 'HOME', 'LANG', 'LC_ALL', 'KUBERNETES_SERVICE_HOST',
              'KUBERNETES_SERVICE_PORT', 'NAMESPACE', 'PYTHONPATH', 'JAVA_HOME', 'KAFKA_HOME',
              'XDG_STATE_HOME')


def make_runner(directory=SHACL2FLINK):
    def make(target, env):
        full = {k: os.environ[k] for k in SYSTEM_ENV if k in os.environ}
        full.update(env)
        sys.stdout.flush()
        return subprocess.run(['make', '-C', directory, target], env=full).returncode
    return make


class _LazyBroker:
    """The broker client, built at first use: only the model target needs it,
    and only then its credentials."""

    def __init__(self, env):
        self.env, self.client = env, None

    def __getattr__(self, name):
        if self.client is None:
            from .broker import Broker
            self.client = Broker(self.env['NGSILD_URL'], self.env['KEYCLOAK_TOKEN_URL'],
                                 self.env.get('KEYCLOAK_CLIENT_ID', 'kms-deployer'),
                                 self.env['KEYCLOAK_CLIENT_SECRET'])
        return getattr(self.client, name)


def production(env):
    from .kube import Kube
    kube = Kube(env.get('NAMESPACE', 'iff'))
    return Deps(leases=kube.leases, configmaps=kube, broker=_LazyBroker(env),
                make=make_runner(env.get('SHACL2FLINK_DIR', SHACL2FLINK)),
                log=lambda line: print(line, flush=True))


def cli():               # pragma: no cover - the image's entrypoint
    env = dict(os.environ)
    sys.exit(run(env, production(env)))


if __name__ == '__main__':   # pragma: no cover
    cli()
