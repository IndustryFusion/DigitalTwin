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

"""The Kubernetes API through kubectl, which the image has for the deploy
scripts anyway: ConfigMaps (record.py) and Leases and pods (lease.py)."""

import json
import subprocess

from .lease import Conflict


class KubeError(Exception):
    pass


def run_kubectl(args, stdin=None, timeout=120):
    done = subprocess.run(['kubectl'] + args, input=stdin, capture_output=True, text=True,
                          timeout=timeout)
    return done.returncode, done.stdout, done.stderr


class _Leases:
    def __init__(self, kube):
        self.kube = kube

    def get(self, name):
        return self.kube._get('lease', name)

    def _write(self, verb, obj):
        code, _, err = self.kube.runner(self.kube._ns() + [verb, '-f', '-'], json.dumps(obj))
        if code != 0:
            if 'AlreadyExists' in err or 'has been modified' in err or 'Conflict' in err:
                raise Conflict(err.strip())
            raise KubeError(f'{verb} lease: {err.strip()}')

    def create(self, obj):
        self._write('create', dict(obj, apiVersion='coordination.k8s.io/v1', kind='Lease'))

    def replace(self, obj):
        self._write('replace', dict(obj, apiVersion='coordination.k8s.io/v1', kind='Lease'))

    def pod_running(self, name):
        pod = self.kube._get('pod', name)
        if not pod:
            return False
        return (pod.get('status') or {}).get('phase') == 'Running' and \
            not (pod.get('metadata') or {}).get('deletionTimestamp')


class Kube:
    """Reads ConfigMaps of one namespace (the validation's fingerprint), and the Leases."""

    def __init__(self, namespace, runner=run_kubectl):
        self.namespace = namespace
        self.runner = runner
        self.leases = _Leases(self)

    def _ns(self):
        return ['-n', self.namespace]

    def _get(self, kind, name):
        code, out, err = self.runner(self._ns() + ['get', kind, name, '-o', 'json',
                                                   '--ignore-not-found'])
        if code != 0:
            raise KubeError(f'get {kind} {name}: {err.strip()}')
        return json.loads(out) if out.strip() else None

    def get(self, name):
        found = self._get('configmap', name)
        if found is None:
            return None
        return {'data': found.get('data') or {}, 'binaryData': found.get('binaryData') or {}}

    def merge(self, name, data):
        """A merge patch of a ConfigMap's data (None removes a key), creating
        the ConfigMap when it is missing: only the keys given change, so Jobs
        that write other keys meanwhile lose nothing."""
        patch = self._ns() + ['patch', 'configmap', name, '--type', 'merge', '-p',
                              json.dumps({'data': data})]
        code, _, err = self.runner(patch)
        if code == 0:
            return
        if 'NotFound' in err or 'not found' in err:
            created = {'apiVersion': 'v1', 'kind': 'ConfigMap',
                       'metadata': {'name': name, 'labels': {'app': 'kms-deployer'}},
                       'data': {k: v for k, v in data.items() if v is not None}}
            code, _, err = self.runner(self._ns() + ['create', '-f', '-'], json.dumps(created))
            if code == 0:
                return
            if 'AlreadyExists' in err:
                code, _, err = self.runner(patch)
                if code == 0:
                    return
        raise KubeError(f'patch configmap {name}: {err.strip()}')
