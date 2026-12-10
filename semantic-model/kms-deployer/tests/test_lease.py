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

"""contracts/kms-deployer: one deploy per target, and stale Leases."""

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from kms_deployer.lease import Busy, Conflict, Lease, lease_name


class FakeLeases:
    """Leases and pods of one namespace with resourceVersion semantics."""

    def __init__(self):
        self.leases = {}
        self.version = 0
        self.running = set()
        self.lock = threading.Lock()
        self.before_replace = None

    def get(self, name):
        with self.lock:
            found = self.leases.get(name)
            return None if found is None else json.loads(json.dumps(found))

    def create(self, obj):
        with self.lock:
            name = obj['metadata']['name']
            if name in self.leases:
                raise Conflict(name)
            self.version += 1
            obj = json.loads(json.dumps(obj))
            obj['metadata']['resourceVersion'] = str(self.version)
            self.leases[name] = obj

    def replace(self, obj):
        if self.before_replace:
            hook, self.before_replace = self.before_replace, None
            hook()
        with self.lock:
            name = obj['metadata']['name']
            current = self.leases.get(name)
            if current is None or current['metadata']['resourceVersion'] != obj['metadata'].get('resourceVersion'):
                raise Conflict(name)
            self.version += 1
            obj = json.loads(json.dumps(obj))
            obj['metadata']['resourceVersion'] = str(self.version)
            self.leases[name] = obj

    def pod_running(self, name):
        return name in self.running


def stamp(when):
    return when.strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def held(api, target, holder, renewed_ago=5, acquired_ago=100):
    now = datetime.now(timezone.utc)
    api.create({'apiVersion': 'coordination.k8s.io/v1', 'kind': 'Lease',
                'metadata': {'name': lease_name(target)},
                'spec': {'holderIdentity': holder, 'leaseDurationSeconds': 60,
                         'acquireTime': stamp(now - timedelta(seconds=acquired_ago)),
                         'renewTime': stamp(now - timedelta(seconds=renewed_ago))}})


def test_take_a_free_lease_and_release_it():
    api = FakeLeases()
    lease = Lease(api, 'validation', 'job-1/pod-1')

    lease.acquire()
    assert api.get('kms-deployer-validation')['spec']['holderIdentity'] == 'job-1/pod-1'

    lease.release()
    assert api.get('kms-deployer-validation')['spec']['holderIdentity'] == ''


def test_a_second_caller_is_busy():
    """Scenario: A second caller."""
    api = FakeLeases()
    held(api, 'validation', 'job-1/pod-1')
    api.running.add('pod-1')

    with pytest.raises(Busy) as raised:
        Lease(api, 'validation', 'job-2/pod-2').acquire()

    assert raised.value.holder == 'job-1/pod-1'
    assert raised.value.since
    assert api.get('kms-deployer-validation')['spec']['holderIdentity'] == 'job-1/pod-1'


def test_the_holder_died():
    """Scenario: The holder died (pod gone, Lease still fresh)."""
    api = FakeLeases()
    held(api, 'validation', 'job-1/pod-1')

    lease = Lease(api, 'validation', 'job-2/pod-2')
    lease.acquire()

    assert lease.took_over_from == 'job-1/pod-1'
    assert api.get('kms-deployer-validation')['spec']['holderIdentity'] == 'job-2/pod-2'


def test_an_expired_lease_is_taken_over():
    api = FakeLeases()
    held(api, 'model', 'job-1/pod-1', renewed_ago=90)
    api.running.add('pod-1')         # a pod that hangs and no longer renews

    lease = Lease(api, 'model', 'job-2/pod-2')
    lease.acquire()

    assert lease.took_over_from == 'job-1/pod-1'


def test_two_at_once():
    """Scenario: Two at once: the conditional update lets exactly one win."""
    api = FakeLeases()
    held(api, 'validation', 'job-0/pod-0', renewed_ago=300)
    second = Lease(api, 'validation', 'job-2/pod-2')
    api.running.add('pod-2')
    # the second Job takes the stale Lease between the first's read and its write
    api.before_replace = second.acquire
    first = Lease(api, 'validation', 'job-1/pod-1')

    with pytest.raises(Busy) as raised:
        first.acquire()

    assert raised.value.holder == 'job-2/pod-2'
    assert api.get('kms-deployer-validation')['spec']['holderIdentity'] == 'job-2/pod-2'


def test_different_targets():
    """Scenario: Different targets."""
    api = FakeLeases()
    Lease(api, 'validation', 'job-1/pod-1').acquire()
    Lease(api, 'model', 'job-2/pod-2').acquire()

    assert api.get('kms-deployer-validation')['spec']['holderIdentity'] == 'job-1/pod-1'
    assert api.get('kms-deployer-model')['spec']['holderIdentity'] == 'job-2/pod-2'


def test_renew_moves_the_renew_time():
    api = FakeLeases()
    lease = Lease(api, 'model', 'job-1/pod-1')
    lease.acquire()
    before = api.get('kms-deployer-model')['spec']['renewTime']

    lease.renew()

    assert api.get('kms-deployer-model')['spec']['renewTime'] >= before
    assert not lease.lost


def test_a_lost_lease_is_noticed():
    api = FakeLeases()
    lease = Lease(api, 'model', 'job-1/pod-1')
    lease.acquire()
    obj = api.get('kms-deployer-model')
    obj['spec']['holderIdentity'] = 'job-9/pod-9'
    api.replace(obj)

    lease.renew()

    assert lease.lost


def test_the_renew_loop_runs_and_stops():
    api = FakeLeases()
    lease = Lease(api, 'model', 'job-1/pod-1', renew_every=0.05)
    lease.acquire()
    renewed = []
    original = lease.renew
    lease.renew = lambda: (renewed.append(1), original())
    lease.start_renewing()
    threading.Event().wait(0.3)
    lease.stop_renewing()

    assert len(renewed) >= 2


def test_release_leaves_another_holder_alone():
    api = FakeLeases()
    lease = Lease(api, 'model', 'job-1/pod-1')
    lease.acquire()
    obj = api.get('kms-deployer-model')
    obj['spec']['holderIdentity'] = 'job-9/pod-9'
    api.replace(obj)

    lease.release()

    assert api.get('kms-deployer-model')['spec']['holderIdentity'] == 'job-9/pod-9'
