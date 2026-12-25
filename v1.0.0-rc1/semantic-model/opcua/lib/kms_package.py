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
"""Assemble the output of nodeset2owl/owl2instances into a KMS package.

openspec change gh-944-opcua-kms-package, capability `opcua/kms-packaging`;
the package format is `contracts/kms-package`.

A KMS package is a directory: knowledge, shapes, model, a local context, the
NGSI-LD vocabulary and kms.yaml. The knowledge is the hard part. nodeset2owl
writes the type system into separate ontologies (core, di, machinery, pumps,
...) and points at them with owl:imports -- `file:///` paths on the machine
that built them, or urls. A package holding only the instance ontology has no
type system: every sh:targetClass names a class nothing declares.

So the knowledge becomes a directory holding the whole import closure, one
file per ontology. Each file is copied as it is, with one change: an import of
another copied file names that file's ontology IRI instead of where it was on
the building machine. Nothing in the package points outside it, and the same
inputs give the same package -- the same digest -- on every machine.

The package holds the model only: no examples suite. It is a draft.
"""

import ipaddress
import json
import os
import pathlib
import re
import shutil
import socket
import urllib.parse
import urllib.request
from collections import OrderedDict

from rdflib import Graph, Literal, OWL, RDF, URIRef

# Remote JSON-LD contexts: the NGSI-LD core context from the repository, never from uri.etsi.org (#1420).
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_CONTEXTS = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), _os.pardir, _os.pardir, 'contexts')
if _CONTEXTS not in _sys.path:
    _sys.path.insert(0, _CONTEXTS)
try:
    import vendored_contexts  # noqa: E402
except ImportError:  # a copy outside the repository
    vendored_contexts = None
if vendored_contexts is not None:
    vendored_contexts.install()

KNOWLEDGE_DIR = 'knowledge'
VOCABULARY = os.path.join('vocabulary', 'ngsild.ttl')
FORMAT_VERSION = 1

# The repository's shared NGSI-LD vocabulary, copied into every package.
DEFAULT_NGSILD = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ontology', 'ngsild.ttl'))

# Not copied, and not followed: the W3C vocabularies, and the NGSI-LD
# vocabulary, which the package carries once as vocabulary/ngsild.ttl.
EXCLUDED = ('http://www.w3.org/', 'https://www.w3.org/', '*/ngsild.ttl')

# The KMS package format's rules for a name and a version.
NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
SEMVER = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)'
                    r'(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$')

# The most a download may hold, and the redirects one may take.
MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_REDIRECTS = 5

# The base a member is read against when it is checked: a relative IRI stays
# inside the package, and is neither a file: IRI nor a path on this machine.
CHECK_BASE = 'http://kms.invalid/'


class PackagingError(Exception):
    """The package cannot be written; the message says what and where."""


def _is_url(source):
    # urlparse lowercases the scheme: HTTP:// is a url too, never a local path.
    return urllib.parse.urlparse(source).scheme in ('http', 'https')


def excluded(source, patterns=EXCLUDED):
    for pattern in patterns:
        if pattern.startswith('*'):
            if source.endswith(pattern[1:]):
                return True
        elif source.startswith(pattern):
            return True
    return False


def _normal(iri):
    """An http(s) IRI in the form urllib gives it (scheme lowercased), so the
    same import compares equal however its scheme was written."""
    parsed = urllib.parse.urlparse(iri)
    return urllib.parse.urlunparse(parsed) if parsed.scheme in ('http', 'https') else iri


def _base(source):
    """The IRI a source's relative IRIs resolve against: the url itself, or the
    file: URI of the local file -- never the working directory."""
    return source if _is_url(source) else pathlib.Path(os.path.abspath(source)).as_uri()


def _location(iri, source):
    """Where an import of `source` is read from: a local path or a url.

    A local source may import local files (file: or relative) and urls. A url
    may import only other http(s) urls: an ontology fetched from the network
    must not make the tool read a file on this machine. Every other scheme is
    an error.
    """
    resolved = urllib.parse.urljoin(_base(source), iri)
    scheme = urllib.parse.urlparse(resolved).scheme
    if scheme in ('http', 'https'):
        return _normal(resolved)
    if scheme == 'file' and not _is_url(source):
        return os.path.normpath(urllib.parse.unquote(urllib.parse.urlparse(resolved).path))
    besides = '' if _is_url(source) else ' besides local files'
    raise PackagingError(f'{source} imports {iri}: only http(s) imports are followed{besides}')


# --- downloads ------------------------------------------------------------------------

def _check_host(url, allowed_hosts):
    """A url may be fetched from a host on the allow-list, or, without one,
    from a host whose every address is public: an import must not make the
    tool reach this machine or its network."""
    host = (urllib.parse.urlparse(url).hostname or '').lower()
    if not host:
        raise PackagingError(f'{url} names no host')
    if allowed_hosts is not None:
        if host not in allowed_hosts:
            raise PackagingError(f'{url}: {host} is not an allowed host (owl2kms.py --allow-host)')
        return
    try:
        addresses = {info[4][0].split('%')[0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return                                   # the download itself reports the name
    for address in sorted(addresses):
        if not ipaddress.ip_address(address).is_global:
            raise PackagingError(f'{url}: {host} is not a public address ({address}); '
                                 f'allow it with owl2kms.py --allow-host {host}')


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to http(s), and only to a host a download may
    reach (urllib itself would follow one to ftp:)."""

    max_redirections = MAX_REDIRECTS

    def __init__(self, allowed_hosts):
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme not in ('http', 'https'):
            raise PackagingError(f'{req.full_url} redirects to {newurl}: only http(s) is followed')
        _check_host(newurl, self.allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def downloader(allowed_hosts=None, max_bytes=MAX_DOWNLOAD, timeout=60):
    """A reader of local files and urls: the bytes of a source.

    A url is fetched from an allowed host -- any host whose addresses are all
    public when `allowed_hosts` is None -- following at most MAX_REDIRECTS
    redirects, each to http(s) and an allowed host, and holding at most
    `max_bytes` bytes.
    """
    allowed = None if allowed_hosts is None else {host.lower() for host in allowed_hosts}
    opener = urllib.request.build_opener(_Redirects(allowed))

    def read(source):
        if not _is_url(source):
            with open(source, 'rb') as handle:
                return handle.read()
        _check_host(source, allowed)
        with opener.open(source, timeout=timeout) as response:
            announced = response.headers.get('Content-Length', '')
            if announced.isdigit() and int(announced) > max_bytes:
                raise PackagingError(f'{source} holds more than {max_bytes} bytes')
            data = response.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise PackagingError(f'{source} holds more than {max_bytes} bytes')
        return data

    return read


_read = downloader()


def _graph(source, data, base=None):
    graph = Graph()
    graph.parse(data=data.decode('utf-8'), format='turtle',
                publicID=base or _base(source))
    return graph


def _imports(source, read=_read):
    return [str(o) for o in _graph(source, read(source)).objects(None, OWL.imports)]


def import_closure(roots, resolve=_imports, exclude=EXCLUDED):
    """Every source reachable from `roots` through owl:imports, imports first.

    Returns an OrderedDict {source: [(iri, location), ...]} in a fixed order;
    a source is a local path or a url, and each pair is an owl:imports as
    written in the source and where it was found. A source matching `exclude`
    is neither copied nor followed. A source that cannot be read raises
    PackagingError naming it and the source that imports it.
    """
    found = OrderedDict()

    def visit(source, trail):
        if source in found or source in trail or excluded(source, exclude):
            return
        try:
            iris = resolve(source)
        except PackagingError:
            raise
        except Exception as exc:                   # noqa: BLE001
            via = f' (imported by {trail[-1]})' if trail else ''
            raise PackagingError(f'cannot read {source}{via}: {exc}') from exc
        imported = []
        for iri in iris:
            try:
                imported.append((iri, _location(iri, source)))
            except PackagingError:
                if not excluded(iri, exclude):
                    raise
                imported.append((iri, iri))         # excluded: never read
        for _, child in sorted(imported, key=lambda pair: pair[1]):
            visit(child, trail + (source,))
        found[source] = imported

    for root in roots:
        visit(os.path.abspath(root), ())
    return found


def _file_name(source, taken):
    """A file name for a source in knowledge/, unique within the package."""
    name = os.path.basename(urllib.parse.urlparse(source).path if _is_url(source)
                            else source) or 'ontology.ttl'
    if not name.endswith('.ttl'):
        name += '.ttl'
    stem, suffix = name[:-4], '.ttl'
    candidate, n = name, 1
    while candidate in taken:
        n += 1
        candidate = f'{stem}-{n}{suffix}'
    taken.add(candidate)
    return candidate


def _ontology_iri(source, graph):
    """The IRI of the one owl:Ontology a file declares."""
    subjects = sorted(str(s) for s in graph.subjects(RDF.type, OWL.Ontology))
    if not subjects:
        raise PackagingError(f'{source} declares no owl:Ontology, so an import of it '
                             f'cannot name it')
    return subjects[0]


# --- the import rewrite -----------------------------------------------------------------

# The tokens of Turtle as far as the rewrite needs them: what is no term
# (white space, comments), strings, whose text is never an IRI, IRI
# references, punctuation, and words (prefixed names, keywords, numbers,
# datatype and language suffixes). Anything else is a word of one character.
_TOKENS = re.compile('|'.join((
    r'(?P<space>\s+)',
    r'(?P<comment>#[^\n\r]*)',
    r'(?P<string>"""(?:(?:"|"")?(?:[^"\\]|\\.))*"""' r"|'''(?:(?:'|'')?(?:[^'\\]|\\.))*'''"
    r'|"(?:[^"\\\n\r]|\\.)*"' r"|'(?:[^'\\\n\r]|\\.)*')",
    r'(?P<iri><[^<>"{}|^`\\\x00-\x20]*>)',
    r'(?P<punct>[;,\[\]()])',
    r'''(?P<word>(?:[^\s;,\[\]()<>"'#\\]|\\.)+)''',
    r'(?P<other>.)',
)), re.S)


def _tokens(text):
    """(kind, text, start, end) of every token; a word's closing dots are
    statement ends of their own."""
    for match in _TOKENS.finditer(text):
        kind, token, start = match.lastgroup, match.group(), match.start()
        if kind in ('space', 'comment'):
            continue
        if kind == 'word':
            word = token.rstrip('.')
            while word.endswith('\\'):           # an escaped dot belongs to the name
                word += '.'
            if word:
                yield 'word', word, start, start + len(word)
            for at in range(start + len(word), match.end()):
                yield 'punct', '.', at, at + 1
            continue
        yield kind, token, start, match.end()


def _import_spans(text, base):
    """Where the text writes the objects of owl:imports as IRI references:
    (start, end) of each. A string, a comment, a datatype or the object of any
    other predicate is never one of them."""
    imports = str(OWL.imports)
    prefixes = {}
    spans = []
    frames = [['statement', 'subject', None]]    # kind, what comes next, predicate
    directive = None                            # ['prefix' | 'base', name]
    datatype = False                            # the next IRI is a literal's datatype
    for kind, token, start, end in _tokens(text):
        frame = frames[-1]
        if directive is not None:
            if directive[0] == 'prefix' and directive[1] is None and kind == 'word':
                directive[1] = token[:-1] if token.endswith(':') else token
                continue
            if kind == 'iri' and directive[0] == 'prefix':
                prefixes[directive[1]] = urllib.parse.urljoin(base, token[1:-1])
            directive = None
            if kind == 'iri':
                continue
        if kind == 'word' and len(frames) == 1 and frame[1] == 'subject' and \
                token.lower() in ('@prefix', 'prefix', '@base', 'base'):
            directive = ['prefix' if token.lower().endswith('prefix') else 'base', None]
            continue
        if kind == 'punct':
            if token == '.':
                frames[:] = [['statement', 'subject', None]]
            elif token == ';':
                frame[1] = 'predicate'
            elif token == ',':
                frame[1] = 'object'
            elif token in '[(':
                frames.append(['blank node', 'predicate', None] if token == '['
                              else ['list', 'item', None])
            elif len(frames) > 1:                # ] or )
                frames.pop()
                if frames[-1][1] == 'subject':
                    frames[-1][1] = 'predicate'
            datatype = False
            continue
        if kind == 'word' and token.startswith(('^^', '@')):
            datatype = token == '^^'             # "x"^^<iri> or "x"^^p:x or "x"@en
            continue
        if kind == 'iri' and datatype:
            datatype = False
            continue
        datatype = False
        if frame[0] == 'list':
            continue
        if frame[1] == 'subject':
            frame[1] = 'predicate'
        elif frame[1] == 'predicate':
            frame[2] = _predicate(kind, token, prefixes, base)
            frame[1] = 'object'
        elif frame[2] == imports and kind == 'iri':
            spans.append((start, end))
    return spans


def _predicate(kind, token, prefixes, base):
    if kind == 'iri':
        return urllib.parse.urljoin(base, token[1:-1])
    if token == 'a':
        return str(RDF.type)
    prefix, colon, local = token.partition(':')
    if colon and prefix in prefixes:
        return prefixes[prefix] + re.sub(r'\\(.)', r'\1', local)
    return None


def _rewrite(source, data, imports, iri_of):
    """`data` with every import of a copied source naming that ontology's IRI,
    and its graph, read against CHECK_BASE.

    Only the objects of owl:imports change. Each is resolved as rdflib
    resolved it (against the file, so relative imports work) and replaced if
    it is an import of a copied source. A replacement is never looked at
    again, so the order of the imports does not matter.
    """
    text = data.decode('utf-8')
    targets = {}
    for written, location in imports:
        if location in iri_of and written != iri_of[location]:
            targets[_normal(written)] = iri_of[location]   # excluded imports stay as written
    base = _base(source)
    pieces, last = [], 0
    for start, end in _import_spans(text, base):
        resolved = _normal(urllib.parse.urljoin(base, text[start + 1:end - 1]))
        if resolved in targets:
            pieces += [text[last:start], f'<{targets[resolved]}>']
            last = end
    pieces.append(text[last:])
    data = ''.join(pieces).encode('utf-8')
    # What counts is what the file imports once rewritten, not what the text
    # looks like: an import written another way (a prefixed name, @base, an
    # escape) is not rewritten.
    expected = sorted({targets.get(_normal(written), written) for written, _ in imports})
    graph = _graph(source, data, CHECK_BASE)
    found = sorted({str(o) for o in graph.objects(None, OWL.imports)})
    if found != expected:
        missing = ', '.join(sorted(set(expected) - set(found)) or found)
        raise PackagingError(f'{source}: after rewriting, its imports are not the copied '
                             f'ontologies ({missing}); an import not written as an IRI <...> '
                             f'cannot be rewritten')
    return data, graph


def _rewrite_imports(source, data, imports, iri_of):
    """`data` with every import of a copied source naming that ontology's IRI."""
    return _rewrite(source, data, imports, iri_of)[0]


def _origin(source):
    """Where a knowledge file came from, as recorded in kms.yaml: a url, or
    the file's name -- never a path, which would depend on the directory
    layout of the building machine and so change the digest."""
    if _is_url(source):
        return source
    return os.path.basename(source)


def _yaml_string(value):
    """`value` as a YAML double-quoted scalar: printable ASCII as it is, every
    other character escaped, so no value can end the line or the string."""
    out = []
    for ch in str(value):
        code = ord(ch)
        if ch in '"\\':
            out.append('\\' + ch)
        elif 0x20 <= code < 0x7f:
            out.append(ch)
        elif code <= 0xffff:
            out.append(f'\\u{code:04x}')
        else:
            out.append(f'\\U{code:08x}')
    return '"' + ''.join(out) + '"'


def _config(name, version, published, origins):
    lines = [
        f'# {name}: a KMS package (Knowledge, Model, Shapes), written by owl2kms.py',
        '# from the output of nodeset2owl.py and owl2instances.py. It holds the',
        '# model only, no examples, so it is a draft: generated packages are not',
        '# published.',
        '',
        f'name: {name}',
        f'version: {version}',
        f'format: {FORMAT_VERSION}',
        '',
        '# The entities name the PUBLISHED context; tools answer it from the local',
        '# copy, so nothing here depends on the network.',
        'context:',
        '  local: context.jsonld',
        f'  published: {_yaml_string(published)}',
        '',
        '# The NGSI-LD vocabulary, inside the package.',
        'ngsild:',
        f'  source: {VOCABULARY.replace(os.sep, "/")}',
        '',
        '# knowledge/ is the owl:imports closure, one file per ontology:',
    ]
    lines += [f'#   {target} <- {origin}' for target, origin in origins]
    return '\n'.join(lines) + '\n'


def _check_name_and_version(name, version):
    if not name or not NAME.match(name):
        raise PackagingError(f'name {name!r} must be letters, digits, ".", "_" and "-", '
                             f'starting with a letter or digit')
    if not SEMVER.match(str(version)):
        raise PackagingError(f'version {version!r} must be a semantic version '
                             f'MAJOR.MINOR.PATCH')


# --- nothing local ------------------------------------------------------------------------

def _in_place(path, places):
    """The directory of `places` that `path` lies in, or None: whole path
    components only, so /opt/x lies in /opt and /options does not."""
    for place in places:
        if path == place or path.startswith(place + '/'):
            return place
    return None


def _check_iri(rel, iri, places):
    if iri.lower().startswith('file:'):
        raise PackagingError(f'{rel} still names a file: IRI ({iri})')
    if iri.startswith(CHECK_BASE):              # a path, read as a relative IRI
        place = _in_place('/' + urllib.parse.unquote(iri[len(CHECK_BASE):]), places)
        if place:
            raise PackagingError(f'{rel} names {place}, a directory on this machine')


def _check_rdf(rel, graph, places):
    """Every IRI of an RDF member: a literal is text, whatever it says."""
    for triple in graph:
        for term in triple:
            if isinstance(term, URIRef):
                _check_iri(rel, str(term), places)
            elif isinstance(term, Literal) and term.datatype is not None:
                _check_iri(rel, str(term.datatype), places)


def _check_json(rel, value, places):
    """Every string of a JSON member that is a file: IRI or a path in one of
    the places; JSON-LD can make any string an IRI."""
    if isinstance(value, dict):
        for key, item in value.items():
            _check_json(rel, key, places)
            _check_json(rel, item, places)
    elif isinstance(value, list):
        for item in value:
            _check_json(rel, item, places)
    elif isinstance(value, str):
        if value.lower().startswith('file:'):
            raise PackagingError(f'{rel} still names a file: IRI ({value})')
        place = _in_place(value, places)
        if place:
            raise PackagingError(f'{rel} names {place}, a directory on this machine')


def _check_nothing_local(out_dir, sources, graphs=None):
    """No member names a file: IRI or a directory the inputs came from.

    `sources` are the inputs: their directories, and the output directory,
    are this machine's. In an RDF member every IRI counts (`graphs` holds the
    members already read, by path), in a JSON member every string, and
    kms.yaml holds only names and the published context.
    """
    places = {os.path.dirname(os.path.abspath(s)) for s in sources if not _is_url(s)}
    places.add(os.path.abspath(out_dir))
    places = sorted((p for p in places if p != os.sep), key=len, reverse=True)
    graphs = graphs or {}
    for here, _, files in os.walk(out_dir):
        for name in sorted(files):
            path = os.path.join(here, name)
            rel = os.path.relpath(path, out_dir)
            if name.endswith('.ttl'):
                graph = graphs.get(path)
                if graph is None:
                    with open(path, 'rb') as handle:
                        graph = _graph(path, handle.read(), CHECK_BASE)
                _check_rdf(rel, graph, places)
            elif name.endswith(('.jsonld', '.json')):
                with open(path, encoding='utf-8') as handle:
                    _check_json(rel, json.load(handle), places)


# --- the package ---------------------------------------------------------------------------

def _first_missing(path):
    """The outermost directory of `path` that does not exist yet -- what
    creating `path` creates -- or None."""
    path, first = os.path.abspath(path), None
    while not os.path.lexists(path):
        first = path
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return first


def build_package(out_dir, knowledge, shacl, instances, context, published, name,
                  version='0.1.0', ngsild=DEFAULT_NGSILD, resolve=None, read=_read,
                  exclude=EXCLUDED):
    """Write a KMS package into `out_dir`. Returns the files written.

    Every source is read once (`read`: a local path or a url, e.g. from
    downloader()), so its imports and its copy are the same bytes. Nothing is
    left behind when it fails: the directory, and every directory above it
    that it created, is written in full or not at all.
    """
    _check_name_and_version(name, version)
    if os.path.lexists(out_dir) and not os.path.isdir(out_dir):
        raise PackagingError(f'{out_dir} is not a directory')
    if os.path.isdir(out_dir) and os.listdir(out_dir):
        raise PackagingError(f'{out_dir} exists and is not empty')
    for role, path in (('NGSI-LD vocabulary', ngsild), ('shapes', shacl),
                       ('instances', instances), ('context', context)):
        if not os.path.isfile(path):
            raise PackagingError(f'the {role} file {path} does not exist')
    if str(published).lower().startswith('file:'):
        raise PackagingError(f'the published context {published} is a file: IRI')

    contents, graphs = {}, {}

    def read_once(source):
        if source not in contents:
            contents[source] = read(source)
        return contents[source]

    def parsed(source):
        if source not in graphs:
            graphs[source] = _graph(source, read_once(source))
        return graphs[source]

    resolve = resolve or (lambda source: [str(o) for o in parsed(source).objects(None, OWL.imports)])
    closure = import_closure(knowledge, resolve, exclude)

    for source in closure:
        try:
            read_once(source)
        except PackagingError:
            raise
        except Exception as exc:                   # noqa: BLE001
            raise PackagingError(f'cannot read {source}: {exc}') from exc
    iri_of = {source: _ontology_iri(source, parsed(source)) for source in closure}
    rewritten = {source: _rewrite(source, contents[source], closure[source], iri_of)
                 for source in closure}

    # One file per ontology. The same ontology can be reached at two paths --
    # build outputs copied from another directory still import the originals
    # there -- and must not become two files. Two different files claiming one
    # ontology IRI are an error.
    kept = OrderedDict()
    for source in closure:
        first = kept.setdefault(iri_of[source], source)
        if first != source and rewritten[first][0] != rewritten[source][0]:
            raise PackagingError(f'{first} and {source} both declare the ontology '
                                 f'{iri_of[source]} but differ')
    taken, targets = set(), OrderedDict()
    for source in kept.values():
        targets[source] = _file_name(source, taken)

    created = _first_missing(out_dir)
    try:
        try:
            os.makedirs(os.path.join(out_dir, KNOWLEDGE_DIR), exist_ok=True)
        except OSError as exc:
            raise PackagingError(f'cannot create {out_dir}: {exc}') from exc
        written, origins, members = [], [], {}
        for source, target in targets.items():
            where = os.path.join(out_dir, KNOWLEDGE_DIR, target)
            with open(where, 'wb') as handle:
                handle.write(rewritten[source][0])
            members[where] = rewritten[source][1]
            origins.append((f'{KNOWLEDGE_DIR}/{target}', _origin(source)))
            written.append(where)

        for source, target in ((shacl, 'shacl.ttl'), (instances, 'model-instance.jsonld'),
                               (context, 'context.jsonld')):
            shutil.copyfile(source, os.path.join(out_dir, target))
            written.append(os.path.join(out_dir, target))

        vocabulary = os.path.join(out_dir, VOCABULARY)
        os.makedirs(os.path.dirname(vocabulary), exist_ok=True)
        shutil.copyfile(ngsild, vocabulary)
        written.append(vocabulary)

        config = os.path.join(out_dir, 'kms.yaml')
        with open(config, 'w', encoding='utf-8') as handle:
            handle.write(_config(name, version, published, origins))
        written.append(config)

        _check_nothing_local(out_dir, list(knowledge) + list(closure), members)
    except BaseException:
        if created:
            shutil.rmtree(created, ignore_errors=True)
        elif os.path.isdir(out_dir):
            for entry in os.listdir(out_dir):
                path = os.path.join(out_dir, entry)
                shutil.rmtree(path) if os.path.isdir(path) else os.unlink(path)
        raise
    return written
