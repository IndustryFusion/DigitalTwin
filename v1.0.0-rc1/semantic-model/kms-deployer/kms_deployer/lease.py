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

"""One deploy per target at a time: a coordination.k8s.io Lease.

`kms-deployer-<target>`, holder `<job>/<pod>`, 60 s, renewed every 20 s. A
holder whose pod is gone or not running, or whose renewal expired, is stale:
the Lease is taken over at once. Every write is a replace conditioned on the
resourceVersion that was read, so of two Jobs taking the same Lease exactly
one wins; the other reads again and finds it held.

`api` offers get(name), create(obj), replace(obj) -- both raising Conflict
when the object exists or changed -- and pod_running(name).
"""

import threading
from datetime import datetime, timedelta, timezone

DURATION = 60
RENEW_EVERY = 20


class Conflict(Exception):
    pass


class Busy(Exception):
    def __init__(self, holder, since):
        self.holder, self.since = holder, since
        super().__init__(f'another deploy holds the Lease: {holder} since {since}')


def lease_name(target):
    return f'kms-deployer-{target}'


def _stamp(when=None):
    return (when or datetime.now(timezone.utc)).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def _parse(text):
    if not text:
        return None
    return datetime.strptime(text.replace('Z', '+0000'), '%Y-%m-%dT%H:%M:%S.%f%z') \
        if '.' in text else datetime.strptime(text.replace('Z', '+0000'), '%Y-%m-%dT%H:%M:%S%z')


class Lease:
    def __init__(self, api, target, identity, duration=DURATION, renew_every=RENEW_EVERY):
        self.api, self.name, self.identity = api, lease_name(target), identity
        self.duration, self.renew_every = duration, renew_every
        self.took_over_from = ''
        self.lost = False
        self._stop = threading.Event()
        self._thread = None

    def _stale(self, spec):
        holder = spec.get('holderIdentity') or ''
        if not holder or holder == self.identity:
            return True
        renewed = _parse(spec.get('renewTime') or spec.get('acquireTime'))
        duration = int(spec.get('leaseDurationSeconds') or self.duration)
        if renewed is None or renewed + timedelta(seconds=duration) < datetime.now(timezone.utc):
            return True
        pod = holder.split('/', 1)[-1]
        return not self.api.pod_running(pod)

    def _mine(self, obj):
        now = _stamp()
        obj.setdefault('spec', {}).update({'holderIdentity': self.identity,
                                           'leaseDurationSeconds': self.duration,
                                           'acquireTime': now, 'renewTime': now})
        return obj

    def acquire(self, attempts=3):
        for _ in range(attempts):
            obj = self.api.get(self.name)
            if obj is None:
                try:
                    self.api.create(self._mine({'apiVersion': 'coordination.k8s.io/v1',
                                                'kind': 'Lease',
                                                'metadata': {'name': self.name}}))
                    return self
                except Conflict:
                    continue
            spec = obj.get('spec') or {}
            holder = spec.get('holderIdentity') or ''
            if not self._stale(spec):
                raise Busy(holder, spec.get('acquireTime', ''))
            try:
                self.api.replace(self._mine(obj))
            except Conflict:
                continue
            if holder and holder != self.identity:
                self.took_over_from = holder
            return self
        obj = self.api.get(self.name) or {}
        spec = obj.get('spec') or {}
        raise Busy(spec.get('holderIdentity', ''), spec.get('acquireTime', ''))

    def renew(self):
        try:
            obj = self.api.get(self.name)
            if obj is None or (obj.get('spec') or {}).get('holderIdentity') != self.identity:
                self.lost = True
                return
            obj['spec']['renewTime'] = _stamp()
            self.api.replace(obj)
        except Conflict:
            self.lost = True
        except Exception:            # a failed renewal is retried on the next tick
            pass

    def _loop(self):
        while not self._stop.wait(self.renew_every):
            self.renew()

    def start_renewing(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop_renewing(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def release(self):
        self.stop_renewing()
        try:
            obj = self.api.get(self.name)
            if obj and (obj.get('spec') or {}).get('holderIdentity') == self.identity:
                obj['spec']['holderIdentity'] = ''
                self.api.replace(obj)
        except Conflict:
            pass
