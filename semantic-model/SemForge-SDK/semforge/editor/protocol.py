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

"""The server object and what every handler reads its requests with.

Architecture section 8.3: LSP is used where the operation IS an LSP
operation. A constraint tree and an edit-by-address are not, and forcing them
through workspace/executeCommand would make them opaque to any other client:
they are named `semforge/...` methods instead. The handlers live by what
they do -- documents.py (the LSP features), views.py (requests
that read), edits.py (requests that write) -- over session.py (the loaded
package versions) and validation.py (diagnostics and verdicts).
"""

import os

from pygls.lsp.server import LanguageServer

from .. import __version__


# One worker for the views below: they are pure Python, so views run side
# by side only take the interpreter from each other and from the request
# thread -- a page answered slower than with none. One at a time, off the
# request thread, a page waits for at most the view the worker is computing.
server = LanguageServer('semforge', __version__, max_workers=1)


# The views computed over the whole package: on the OPC UA pumps the Shapes
# view takes ~10 s. Served on the request thread, every request after one --
# the Main page, a click on a row -- waited for it. In a worker thread they no
# longer hold the others up; they read only (a loaded package is frozen, its
# load is locked), and the package history is recorded on the request thread
# alone (session.before_request).
# Only the slow ones: the trees a click reveals a row in (model, project,
# entity types, attributes) stay on the request thread, in order with the
# clicks, as a worker queued behind Shapes made a reveal wait for it.
THREADED = frozenset({'semforge/knowledge', 'semforge/shapes', 'semforge/health'})


def _outside_changes_first(feature):
    """Every `semforge/…` request commits what changed outside SemForge
    before it reads or writes (package/history.py, session.before_request):
    a write that never reads the package first (a version raised, a
    descriptor value set) must not take a hand edit into its own commit.
    The handler as written is what the module keeps, so it is called
    directly without this."""
    import functools

    def registering(name, *args, **kwargs):
        register = feature(name, *args, **kwargs)
        if not str(name).startswith('semforge/'):
            return register

        def decorate(handler):
            @functools.wraps(handler)
            def handled(ls, params):
                from .session import before_request
                from .validation import remember_loop
                remember_loop()               # a no-op in a worker thread
                before_request(params)
                return _switched_off(_composed(_component_refusal(handler(ls, params)),
                                               params), params, name)
            if name in THREADED:
                from pygls.constants import ATTR_EXECUTE_IN_THREAD
                setattr(handled, ATTR_EXECUTE_IN_THREAD, True)
            register(handled)
            return handler
        return decorate
    return registering


def _composed(result, params):
    """Every row a component wrote marked as its (editor/composed.py), for a
    package with components; nothing is touched for any other."""
    if not isinstance(result, (dict, list)):
        return result
    try:
        from ..package.prefixes import _component_roots
        from . import session
        from .analysis import package_root
        from .composed import mark

        uri = field(params, 'uri', '')
        root = package_root(uri_to_path(uri)) if uri else None
        if root is None or session.wrote() or not _component_roots(root):
            # An edit's answer holds no rows; marking it would load the
            # package it just wrote again before the answer is sent.
            return result
        return mark(result, session.package_for(root))
    except Exception:                              # noqa: BLE001 -- marking never fails a request
        import logging
        logging.getLogger(__name__).warning('marking components failed', exc_info=True)
        return result


_maybe_off = {}


def _switched_off(result, params, name=''):
    """Every row of a switched-off shape marked so (cooked/switchedoff.py), for
    a package with or without components; nothing is touched when no file of
    the package says anything is switched off."""
    if not isinstance(result, (dict, list)):
        return result
    try:
        from ..cooked.switchedoff import mark, maybe
        from . import session
        from .analysis import package_root
        from .cache import fingerprint

        uri = field(params, 'uri', '')
        root = package_root(uri_to_path(uri)) if uri else None
        if root is None or session.wrote():
            return result
        stamp = fingerprint(root)
        if _maybe_off.get(root, (None,))[0] != stamp:
            _maybe_off[root] = (stamp, maybe(root))
        if not _maybe_off[root][1]:
            return result
        return mark(result, session.package_for(root), name)
    except Exception:                              # noqa: BLE001 -- marking never fails a request
        import logging
        logging.getLogger(__name__).warning('marking switched-off shapes failed',
                                            exc_info=True)
        return result


def _component_refusal(result):
    """A write that hit a component's read-only file says why, in words
    (package/components.py), rather than as `[Errno 13] Permission denied`."""
    if isinstance(result, dict) and result.get('ok') is False:
        error = str(result.get('error') or '')
        marker = os.sep + os.path.join('.semforge', 'components') + os.sep
        if 'Permission denied' in error and marker in error:
            from ..package.components import refusal
            path = error.split("'")[1] if "'" in error else error
            result = dict(result, error=refusal(path))
    return result


server.feature = _outside_changes_first(server.feature)


def uri_to_path(uri):
    from urllib.parse import unquote, urlparse
    return unquote(urlparse(uri).path)


def path_to_uri(path):
    from urllib.request import pathname2url
    return 'file://' + pathname2url(os.path.abspath(path))


def local(iri):
    return str(iri).rstrip('/#').rsplit('/', 1)[-1].rsplit('#', 1)[-1]


def field(params, name, default=None):
    """Read a parameter whichever way pygls handed it over.

    Custom methods have no registered type, so pygls deserialises their params
    into a namedtuple-like object rather than a dict -- and a handler written
    for one shape fails on the other with a TypeError the client never sees.
    """
    if isinstance(params, dict):
        return params.get(name, default)
    value = getattr(params, name, default)
    # That object is a tuple underneath: a parameter the client did not send
    # and that shares a name with a tuple method -- `index`, `count` -- would
    # come back as the bound method, not as missing.
    return default if callable(value) else value


def serialise(node):
    return {
        'kind': node.kind, 'label': node.label, 'detail': node.detail,
        'shape': node.shape, 'path': list(node.path_chain),
        'parameter': node.parameter, 'value': node.value,
        'editable': node.editable,
        'inheritedFrom': node.inherited_from,
        'inheritedClass': node.inherited_class,
        'definedAt': node.defined_at,
        'targetClass': node.target_class,
        'children': [serialise(child) for child in node.children],
    }


def holder_index(package, shape, params):
    """Which of a shape's queries: by its text when the page knows it (pages
    list them in graph order, not file order), else by `holder`."""
    from ..cooked.sparqlbench import holders, pick
    from ..errors import PackageError

    found = holders(package, shape)
    if not found:
        raise PackageError('this shape has no SPARQL query')
    return pick(found, field(params, 'holder'), field(params, 'query'),
                field(params, 'kind'))['index']


@server.feature('initialize')
def _initialize(ls, params):
    """The loop the requests run on, known before the first view answers from
    a worker thread (THREADED): the verdicts' notification is sent on it.
    `initialize` is the one request every client sends first."""
    from .validation import remember_loop
    remember_loop()
