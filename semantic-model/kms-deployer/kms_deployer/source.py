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

"""How the package gets into the Job (contracts/kms-deployer).

`url`: only from a service in the cluster, without redirects, with the
Job's projected ServiceAccount token (audience kms-deployer-package) as the
bearer token, and with the expected package digest, which the archive must
have. `copy`: the caller copies the archive and then a marker into the pod.
Either way the archive is verified (contracts/kms-package) before any of it is
used.
"""

import ipaddress
import os
import time
from urllib.parse import urlsplit

import requests

from semforge.package.archive import DEFAULT_LIMIT, verify as verify_archive

TOKEN_FILE = '/var/run/secrets/kms-deployer/token'
ARCHIVE = 'package.kms.zip'
MARKER = '.complete'
CLUSTER_SUFFIXES = ('.svc', '.svc.cluster.local')


class Invalid(Exception):
    """A parameter is wrong: exit 2."""


class Rejected(Exception):
    """The package could not be got or does not verify: exit 3."""


def _is_ip(host):
    try:
        ipaddress.ip_address(host.strip('[]'))
        return True
    except ValueError:
        return False


def check_url(url):
    """Refuse anything but http(s) to a service of the cluster."""
    parts = urlsplit(url)
    host = parts.hostname or ''
    if parts.scheme not in ('http', 'https') or not host:
        raise Invalid(f'PACKAGE_URL {url} is not an http(s) URL with a host')
    if parts.username or parts.password:
        raise Invalid(f'PACKAGE_URL {url} carries credentials')
    if _is_ip(host):
        raise Invalid(f'PACKAGE_URL {url} is not in the cluster: an IP address, not a service')
    in_cluster = ('.' not in host) or any(
        host.endswith(suffix) and host[:-len(suffix)].count('.') == 1
        for suffix in CLUSTER_SUFFIXES)
    if not in_cluster:
        raise Invalid(f'PACKAGE_URL {url} is not in the cluster: the host must be a service '
                      f'name or <service>.<namespace>.svc[.cluster.local]')


def fetch(url, digest, target, token_file=TOKEN_FILE, limit=DEFAULT_LIMIT, check=True,
          timeout=120):
    if not digest:
        raise Invalid('PACKAGE_DIGEST is required with PACKAGE_SOURCE=url')
    if check:
        check_url(url)
    try:
        with open(token_file, encoding='utf-8') as handle:
            token = handle.read().strip()
    except OSError as exc:
        raise Rejected(f'the ServiceAccount token {token_file} cannot be read: {exc}') from exc
    try:
        with requests.get(url, headers={'Authorization': f'Bearer {token}'},
                          allow_redirects=False, stream=True, timeout=timeout) as answer:
            if 300 <= answer.status_code < 400:
                raise Rejected(f'{url} answered with a redirect ({answer.status_code}), '
                               f'which is not followed')
            if answer.status_code != 200:
                raise Rejected(f'{url} answered {answer.status_code}')
            size = 0
            with open(target, 'wb') as out:
                for chunk in answer.iter_content(1 << 16):
                    size += len(chunk)
                    if size > limit:
                        raise Rejected(f'{url} sent more than {limit} bytes')
                    out.write(chunk)
    except requests.RequestException as exc:
        raise Rejected(f'{url} could not be fetched: {exc}') from exc
    return target


def wait_copy(directory, timeout=300, poll=1.0):
    deadline = time.monotonic() + timeout
    archive, marker = os.path.join(directory, ARCHIVE), os.path.join(directory, MARKER)
    while time.monotonic() < deadline:
        if os.path.exists(marker):
            if not os.path.isfile(archive):
                raise Rejected(f'the marker arrived without {ARCHIVE}')
            return archive
        time.sleep(poll)
    raise Rejected(f'no package arrived in {directory} within {timeout} s')


def verify(path, digest, into):
    """The verified, extracted package (semforge Verified), or Rejected."""
    verified = verify_archive(path, into=into)
    if not verified.ok:
        raise Rejected('the package does not verify: '
                       + '; '.join(f'{p.path}: {p.message}' if p.path else p.message
                                   for p in verified.problems))
    if digest and verified.digest != digest:
        import shutil
        shutil.rmtree(verified.tree, ignore_errors=True)
        raise Rejected(f'the package digest {verified.digest} differs from PACKAGE_DIGEST {digest}')
    return verified
