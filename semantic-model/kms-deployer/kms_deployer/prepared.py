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

"""The prepared build (openspec gh-1328-kms-deployer, design 15).

A verify Job builds the package once, at its upload, and stores what a deploy
reads (shacl2flink's `validation-prepare`) with the package's server: PUT and
GET at PREPARED_URL, with the Job's projected token, as the package itself.
The server need not be trusted: the deployer alone writes the ConfigMap
kms-deployer-prepared, with the archive's SHA-256 and size per package
digest, and the current build key under `build`. A deploy uses a stored build
only when all of them match; otherwise it builds as before.
"""

import hashlib
import json
import os
import re
import tarfile

import requests

from . import source

CONFIGMAP = 'kms-deployer-prepared'
BUILD = 'build'
KEEP = 50
LIMIT = 64 << 20
HEADER = 'X-KMS-Build-Key'


class NotUsable(Exception):
    """No usable prepared build: the deploy builds."""


class PrepareFailed(Exception):
    """The build could not be prepared; the package is not rejected for it."""


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(directory):
    """The validation fingerprint a deploy of this build compares with the
    kept one (``shacl-validation-fingerprint``): recorded in the entry, so a
    GUI tells unchanged from replace without a Job."""
    try:
        with open(os.path.join(directory, 'fingerprint')) as handle:
            value = handle.read().strip()
    except OSError as exc:
        raise PrepareFailed(f'the build has no fingerprint: {exc.strerror}') from exc
    if not re.fullmatch(r'[0-9a-f]{64}', value):
        raise PrepareFailed(f'the build has no valid fingerprint: {value[:80]!r}')
    return value


def pack(directory, target):
    """The directory as a gzip'd tar of regular files and directories:
    (sha256, size)."""
    def clean(info):
        info.uid = info.gid = 0
        info.uname = info.gname = ''
        return info
    with tarfile.open(target, 'w:gz') as tar:
        for base, dirs, files in os.walk(directory):
            dirs.sort()
            for name in sorted(files):
                path = os.path.join(base, name)
                if os.path.islink(path) or not os.path.isfile(path):
                    raise PrepareFailed(f'{path} is not a regular file')
                tar.add(path, arcname=os.path.relpath(path, directory), filter=clean)
    return sha256(target), os.path.getsize(target)


def unpack(archive, into):
    """Regular files and directories inside `into`, or NotUsable."""
    os.makedirs(into, exist_ok=True)
    root = os.path.realpath(into)
    try:
        with tarfile.open(archive, 'r:gz') as tar:
            members = tar.getmembers()
            for member in members:
                target = os.path.realpath(os.path.join(root, member.name))
                if not (member.isfile() or member.isdir()) or os.path.isabs(member.name) \
                        or not (target == root or target.startswith(root + os.sep)):
                    raise NotUsable(f'the prepared build is refused: {member.name} is not a '
                                    f'file or directory inside it')
            for member in members:
                member.mode = 0o755 if member.isdir() else 0o644
                tar.extract(member, root, set_attrs=False)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise NotUsable(f'the prepared build does not unpack: {exc}') from exc


def _data(configmaps):
    found = configmaps.get(CONFIGMAP)
    return (found or {}).get('data') or {}


def current_build(configmaps):
    return _data(configmaps).get(BUILD, '')


def record_build(configmaps, key):
    configmaps.merge(CONFIGMAP, {BUILD: key})


def _name(digest):
    return digest.split(':', 1)[-1]


def entry(configmaps, digest):
    text = _data(configmaps).get(_name(digest))
    try:
        found = json.loads(text) if text else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def record(configmaps, digest, value):
    """The entry of a package; only the latest KEEP are kept."""
    data = dict(_data(configmaps))
    data[_name(digest)] = json.dumps(value, sort_keys=True)

    def at(item):
        try:
            return json.loads(item[1]).get('at', '')
        except (ValueError, AttributeError):
            return ''
    entries = sorted(((k, v) for k, v in data.items() if k != BUILD), key=at, reverse=True)
    change = {_name(digest): data[_name(digest)]}
    change.update({k: None for k, _ in entries[KEEP:]})
    configmaps.merge(CONFIGMAP, change)


def _token(token_file):
    with open(token_file, encoding='utf-8') as handle:
        return handle.read().strip()


def upload(url, archive, key, token_file=source.TOKEN_FILE, check=True, timeout=120):
    try:
        if check:
            source.check_url(url)
        with open(archive, 'rb') as body:
            answer = requests.put(url, data=body, allow_redirects=False, timeout=timeout,
                                  headers={'Authorization': f'Bearer {_token(token_file)}',
                                           'Content-Type': 'application/gzip', HEADER: key})
    except (source.Invalid, OSError, requests.RequestException) as exc:
        raise PrepareFailed(f'the prepared build could not be stored at {url}: {exc}') from exc
    if answer.status_code not in (200, 201, 204):
        raise PrepareFailed(f'the prepared build could not be stored: {url} answered {answer.status_code}')


def download(url, target, token_file=source.TOKEN_FILE, check=True, limit=LIMIT, timeout=120):
    """The stored build in target; its build key."""
    try:
        if check:
            source.check_url(url)
        with requests.get(url, headers={'Authorization': f'Bearer {_token(token_file)}'},
                          allow_redirects=False, stream=True, timeout=timeout) as answer:
            if answer.status_code == 404:
                raise NotUsable(f'none is stored at {url}')
            if 300 <= answer.status_code < 400:
                raise NotUsable(f'{url} answered with a redirect ({answer.status_code}), which is not followed')
            if answer.status_code != 200:
                raise NotUsable(f'{url} answered {answer.status_code}')
            size = 0
            with open(target, 'wb') as out:
                for chunk in answer.iter_content(1 << 16):
                    size += len(chunk)
                    if size > limit:
                        raise NotUsable(f'{url} sent more than {limit} bytes')
                    out.write(chunk)
            return answer.headers.get(HEADER, '')
    except (source.Invalid, OSError, requests.RequestException) as exc:
        raise NotUsable(f'the prepared build could not be fetched from {url}: {exc}') from exc


class HttpStore:
    """The production store: the package's server, with the Job's token."""

    def __init__(self, token_file=source.TOKEN_FILE):
        self.token_file = token_file

    def upload(self, url, archive, key):
        upload(url, archive, key, token_file=self.token_file)

    def download(self, url, target):
        return download(url, target, token_file=self.token_file)
