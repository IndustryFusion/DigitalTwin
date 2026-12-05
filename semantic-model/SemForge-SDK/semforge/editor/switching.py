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

"""Switch on what is switched off (semforge-sdk/switched-off-shapes).

The rows of a switched-off shape carry `switchedOff` (cooked/switchedoff.py);
Switch on, offered on the row that is switched off itself, undoes what it
names: an override in kms.yaml, or `sh:deactivated true` in the package's own
shapes.
"""

from . import session, validation
from .analysis import package_root
from .protocol import field, path_to_uri, server, uri_to_path


@server.feature('semforge/switchOn')
def switch_on_feature(ls, params):
    """{uri, shape, path?, query?, override?} -> {ok, switchedOn} or {ok: False, error}."""
    from ..cooked.switchedoff import switch_on

    root = package_root(uri_to_path(field(params, 'uri', '')))
    if root is None:
        return {'ok': False, 'error': 'not a SemForge package'}
    override = field(params, 'override')
    try:
        done = switch_on(session.package_for(root), str(field(params, 'shape', '') or ''),
                         list(field(params, 'path') or []), str(field(params, 'query', '') or ''),
                         None if override is None or override == '' else int(override))
    except Exception as exc:                       # noqa: BLE001
        return {'ok': False, 'error': str(exc)}
    session.forget(root, title='SemForge: switch on')
    if done.get('file'):
        validation.publish(ls, path_to_uri(done['file']))
    return dict(done, ok=True, root=root)
