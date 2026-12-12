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
"""owl2kms.py and lib/kms_package.py (openspec gh-944-opcua-kms-package)."""

import hashlib
import http.server
import json
import os
import shutil
import threading

import pytest
import yaml
from rdflib import Graph, OWL

import owl2kms
from lib.kms_package import PackagingError, _rewrite_imports, build_package, downloader, import_closure

HEADER = '@prefix owl: <http://www.w3.org/2002/07/owl#> .\n'


def _ontology(path, *imports, iri=None):
    lines = [HEADER, f'<{iri or "urn:" + os.path.basename(path)}> a owl:Ontology']
    if imports:
        lines.append(' ; owl:imports ' + ', '.join(f'<{i}>' for i in imports))
    path.write_text(''.join(lines) + ' .\n')
    return str(path)


def _inputs(src):
    """A small chain output: core <- di <- instance, as nodeset2owl writes it
    for local inputs (file:/// imports), plus owl2instances' files."""
    src.mkdir(parents=True, exist_ok=True)
    core = _ontology(src / 'core.owl.ttl')
    di = _ontology(src / 'di.owl.ttl', f'file://{core}')
    instance = _ontology(src / 'instance.owl.ttl', f'file://{di}', f'file://{core}')
    (src / 'shacl.ttl').write_text(HEADER)
    (src / 'instances.jsonld').write_text('[]\n')
    (src / 'context.jsonld').write_text('{"@context": {}}\n')
    return instance


def _build(src, out, **kwargs):
    instance = _inputs(src)
    kwargs.setdefault('name', 'opcua-test')
    return build_package(str(out), [instance], str(src / 'shacl.ttl'),
                         str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                         'https://example.org/context.jsonld', **kwargs)


def _digest(root):
    """The digest semforge pack would give: SHA256SUMS over all files."""
    lines = []
    for here, _, files in os.walk(root):
        for name in files:
            path = os.path.join(here, name)
            rel = os.path.relpath(path, root).replace(os.sep, '/')
            lines.append(f'{hashlib.sha256(open(path, "rb").read()).hexdigest()}  {rel}\n')
    return hashlib.sha256(''.join(sorted(lines, key=str.encode)).encode()).hexdigest()


# --- the closure -------------------------------------------------------------------

def test_the_closure_follows_file_imports_and_puts_imports_first(tmp_path):
    core = _ontology(tmp_path / 'core.owl.ttl')
    di = _ontology(tmp_path / 'di.owl.ttl', f'file://{tmp_path}/core.owl.ttl')
    pumps = _ontology(tmp_path / 'pumps.owl.ttl', f'file://{tmp_path}/di.owl.ttl',
                      f'file://{tmp_path}/core.owl.ttl')
    instance = _ontology(tmp_path / 'instance.owl.ttl', f'file://{tmp_path}/pumps.owl.ttl')
    assert list(import_closure([instance])) == [core, di, pumps, instance]


def test_a_url_import_is_kept_as_a_url_and_a_cycle_ends():
    graph = {'/a.ttl': ['https://example.org/base.ttl', '/b.ttl'],
             '/b.ttl': ['/a.ttl'],
             'https://example.org/base.ttl': []}
    assert list(import_closure(['/a.ttl'], graph.__getitem__)) == \
        ['/b.ttl', 'https://example.org/base.ttl', '/a.ttl']


def test_standard_vocabularies_are_neither_copied_nor_followed():
    graph = {'/i.ttl': ['https://example.org/base.ttl'],
             'https://example.org/base.ttl': ['http://www.w3.org/2000/01/rdf-schema#',
                                              'https://example.org/v0/ngsild.ttl'],
             'http://www.w3.org/2000/01/rdf-schema#': ['/never.ttl'],
             'https://example.org/v0/ngsild.ttl': ['/never.ttl']}
    assert list(import_closure(['/i.ttl'], graph.__getitem__)) == \
        ['https://example.org/base.ttl', '/i.ttl']


# --- The OPC UA chain produces a KMS package ----------------------------------------

def test_the_package_layout(tmp_path):
    _build(tmp_path / 'src', tmp_path / 'pkg')
    out = tmp_path / 'pkg'
    assert sorted(os.listdir(out)) == ['context.jsonld', 'kms.yaml', 'knowledge',
                                       'model-instance.jsonld', 'shacl.ttl', 'vocabulary']
    assert sorted(os.listdir(out / 'knowledge')) == ['core.owl.ttl', 'di.owl.ttl',
                                                     'instance.owl.ttl']
    assert os.listdir(out / 'vocabulary') == ['ngsild.ttl']


def test_existing_output(tmp_path):
    (tmp_path / 'pkg').mkdir()
    (tmp_path / 'pkg' / 'x').write_text('')
    with pytest.raises(PackagingError, match='exists and is not empty'):
        _build(tmp_path / 'src', tmp_path / 'pkg')
    assert os.listdir(tmp_path / 'pkg') == ['x']


def test_no_examples_suite(tmp_path):
    _build(tmp_path / 'src', tmp_path / 'pkg')
    assert not any(os.path.exists(tmp_path / 'pkg' / d) for d in ('examples', 'model'))


# --- The descriptor names and versions the package -------------------------------------

def test_default_version(tmp_path):
    _build(tmp_path / 'src', tmp_path / 'pkg', name='opcua-pumps')
    text = (tmp_path / 'pkg' / 'kms.yaml').read_text()
    for line in ('name: opcua-pumps', 'version: 0.1.0', 'format: 1',
                 'published: "https://example.org/context.jsonld"',
                 'source: vocabulary/ngsild.ttl', '  local: context.jsonld'):
        assert line in text


@pytest.mark.parametrize('version', ['1.0', 'v1.0.0', '01.0.0'])
def test_invalid_version(tmp_path, version):
    with pytest.raises(PackagingError, match='MAJOR.MINOR.PATCH'):
        _build(tmp_path / 'src', tmp_path / 'pkg', version=version)
    assert not os.path.exists(tmp_path / 'pkg')


@pytest.mark.parametrize('name', ['', '-pumps', 'opcua pumps'])
def test_invalid_name(tmp_path, name):
    with pytest.raises(PackagingError, match='name'):
        _build(tmp_path / 'src', tmp_path / 'pkg', name=name)


# --- Nothing refers to the machine that built the package -----------------------------

def test_local_inputs(tmp_path):
    src = tmp_path / 'deep' / 'build' / 'src'
    _build(src, tmp_path / 'pkg')
    out = tmp_path / 'pkg'
    for here, _, files in os.walk(out):
        for name in files:
            text = open(os.path.join(here, name), encoding='utf-8').read()
            assert 'file:' not in text, name
            assert str(src) not in text, name
    graph = Graph().parse(out / 'knowledge' / 'instance.owl.ttl')
    assert sorted(str(o) for o in graph.objects(None, OWL.imports)) == \
        ['urn:core.owl.ttl', 'urn:di.owl.ttl']
    assert 'knowledge/core.owl.ttl <- core.owl.ttl' in (out / 'kms.yaml').read_text()


def test_only_the_imports_change(tmp_path):
    _build(tmp_path / 'src', tmp_path / 'pkg')
    assert (tmp_path / 'pkg' / 'knowledge' / 'core.owl.ttl').read_text() == \
        (tmp_path / 'src' / 'core.owl.ttl').read_text()


# --- Assembly is reproducible -----------------------------------------------------------

def test_two_builds(tmp_path):
    _build(tmp_path / 'one' / 'src', tmp_path / 'one' / 'pkg')
    _build(tmp_path / 'two' / 'deeper' / 'src', tmp_path / 'two' / 'deeper' / 'pkg')
    assert _digest(tmp_path / 'one' / 'pkg') == _digest(tmp_path / 'two' / 'deeper' / 'pkg')


def test_two_sources_with_one_file_name_do_not_collide(tmp_path):
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    first = _ontology(tmp_path / 'a' / 'base.ttl', iri='urn:a:base')
    second = _ontology(tmp_path / 'b' / 'base.ttl', f'file://{first}', iri='urn:b:base')
    for name in ('shacl.ttl', 'm.jsonld', 'c.jsonld'):
        (tmp_path / name).write_text('{}' if name.endswith('jsonld') else HEADER)
    out = tmp_path / 'pkg'
    build_package(str(out), [second], str(tmp_path / 'shacl.ttl'), str(tmp_path / 'm.jsonld'),
                  str(tmp_path / 'c.jsonld'), 'https://example.org/c.jsonld', name='x')
    assert sorted(os.listdir(out / 'knowledge')) == ['base-2.ttl', 'base.ttl']


# --- The package holds the model and its whole type system ----------------------------

def test_unreadable_import(tmp_path):
    src = tmp_path / 'src'
    instance = _inputs(src)
    os.unlink(src / 'core.owl.ttl')
    with pytest.raises(PackagingError, match='core.owl.ttl'):
        build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                      str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x')
    assert not os.path.exists(tmp_path / 'pkg')


def test_an_ontology_without_a_header_cannot_be_named(tmp_path):
    src = tmp_path / 'src'
    instance = _inputs(src)
    (src / 'core.owl.ttl').write_text(HEADER)
    with pytest.raises(PackagingError, match='declares no owl:Ontology'):
        build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                      str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x')


# --- the command line ---------------------------------------------------------------------

def test_the_command_line(tmp_path, capsys):
    src = tmp_path / 'src'
    instance = _inputs(src)
    code = owl2kms.main(owl2kms.parse_args([instance, '-s', str(src / 'shacl.ttl'),
                                            '-m', str(src / 'instances.jsonld'),
                                            '-c', str(src / 'context.jsonld'),
                                            '-n', 'opcua-test', '-o', str(tmp_path / 'pkg')]))
    assert code == 0 and (tmp_path / 'pkg' / 'kms.yaml').exists()
    bad = owl2kms.main(owl2kms.parse_args([instance, '-s', str(src / 'shacl.ttl'),
                                           '-m', str(src / 'instances.jsonld'),
                                           '-c', str(src / 'context.jsonld'),
                                           '-n', 'x', '-v', '1.0', '-o', str(tmp_path / 'p2')]))
    assert bad == 1 and 'MAJOR.MINOR.PATCH' in capsys.readouterr().err


def test_the_default_vocabulary_is_the_repository_copy(tmp_path):
    from lib.kms_package import DEFAULT_NGSILD
    _build(tmp_path / 'src', tmp_path / 'pkg')
    assert open(tmp_path / 'pkg' / 'vocabulary' / 'ngsild.ttl', 'rb').read() == \
        open(DEFAULT_NGSILD, 'rb').read()
    shutil.rmtree(tmp_path / 'pkg')


# --- the review of #945: speed and layout ---------------------------------------------

def test_create_list_builds_an_rdf_list_with_counter_labels():
    """create_list must not go through rdflib's Collection, whose list nodes
    are random; the counter labels keep shacl.ttl in a stable order."""
    from rdflib import Graph, Literal, RDF
    from rdflib.collection import Collection
    from lib.utils import BNODE_PREFIX, create_list, new_bnode

    g = Graph()
    head = create_list(g, [1, 2, 3], int)
    assert list(Collection(g, head)) == [Literal(1), Literal(2), Literal(3)]
    assert str(head).startswith(BNODE_PREFIX)
    first, second = new_bnode(), new_bnode()
    assert int(str(second)[len(BNODE_PREFIX):]) == int(str(first)[len(BNODE_PREFIX):]) + 1
    assert (None, RDF.rest, RDF.nil) in g


def test_origins_do_not_depend_on_the_layout(tmp_path):
    """An import outside the input directory: kms.yaml, and so the digest,
    must not change with the directory depth."""
    def chain(where):
        deps = where / 'deps'
        deps.mkdir(parents=True)
        core = _ontology(deps / 'core.owl.ttl')
        src = where / 'a' / 'b' / 'src'
        src.mkdir(parents=True)
        instance = _ontology(src / 'instance.owl.ttl', f'file://{core}')
        for name in ('shacl.ttl', 'instances.jsonld', 'context.jsonld'):
            (src / name).write_text('[]\n' if name.endswith('jsonld') else HEADER)
        build_package(str(where / 'pkg'), [instance], str(src / 'shacl.ttl'),
                      str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x')
        return where / 'pkg'

    one = chain(tmp_path / 'one')
    two = chain(tmp_path / 'two' / 'much' / 'deeper')
    assert (one / 'kms.yaml').read_text() == (two / 'kms.yaml').read_text()
    assert 'knowledge/core.owl.ttl <- core.owl.ttl' in (one / 'kms.yaml').read_text()
    assert _digest(one) == _digest(two)


def test_one_ontology_reached_at_two_paths_is_one_file(tmp_path):
    """Build outputs copied from another directory still import the originals
    there: the same ontology must not end up twice in the package."""
    original = tmp_path / 'original'
    original.mkdir()
    core_there = _ontology(original / 'core.owl.ttl')
    copy = tmp_path / 'copy'
    copy.mkdir()
    core_here = _ontology(copy / 'core.owl.ttl')
    di = _ontology(copy / 'di.owl.ttl', f'file://{core_there}')
    instance = _ontology(copy / 'instance.owl.ttl', f'file://{di}', f'file://{core_here}')
    for name in ('shacl.ttl', 'instances.jsonld', 'context.jsonld'):
        (copy / name).write_text('[]\n' if name.endswith('jsonld') else HEADER)
    build_package(str(tmp_path / 'pkg'), [instance], str(copy / 'shacl.ttl'),
                  str(copy / 'instances.jsonld'), str(copy / 'context.jsonld'),
                  'https://example.org/context.jsonld', name='x')
    assert sorted(os.listdir(tmp_path / 'pkg' / 'knowledge')) == \
        ['core.owl.ttl', 'di.owl.ttl', 'instance.owl.ttl']


def test_two_different_files_with_one_ontology_iri(tmp_path):
    a = tmp_path / 'a'
    a.mkdir()
    one = _ontology(a / 'core.owl.ttl', iri='urn:core')
    b = tmp_path / 'b'
    b.mkdir()
    (b / 'core.owl.ttl').write_text(HEADER + '<urn:core> a owl:Ontology .\n<urn:x> a owl:Class .\n')
    instance = _ontology(b / 'instance.owl.ttl', f'file://{one}', f'file://{b}/core.owl.ttl')
    for name in ('shacl.ttl', 'instances.jsonld', 'context.jsonld'):
        (b / name).write_text('[]\n' if name.endswith('jsonld') else HEADER)
    with pytest.raises(PackagingError, match='both declare the ontology urn:core'):
        build_package(str(tmp_path / 'pkg'), [instance], str(b / 'shacl.ttl'),
                      str(b / 'instances.jsonld'), str(b / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x')


# --- which imports are followed ----------------------------------------------------

def test_a_url_cannot_make_the_tool_read_a_local_file():
    graph = {'/i.ttl': ['https://example.org/base.ttl'],
             'https://example.org/base.ttl': ['file:///home/someone/secret.ttl']}
    with pytest.raises(PackagingError, match='only http'):
        import_closure(['/i.ttl'], graph.__getitem__)


@pytest.mark.parametrize('iri', ['ftp://example.org/x.ttl', 'urn:x', 'data:,x'])
def test_other_schemes_are_refused(iri):
    with pytest.raises(PackagingError, match='only http'):
        import_closure(['/i.ttl'], {'/i.ttl': [iri]}.__getitem__)
    graph = {'/i.ttl': ['https://example.org/base.ttl'], 'https://example.org/base.ttl': [iri]}
    with pytest.raises(PackagingError, match='only http'):
        import_closure(['/i.ttl'], graph.__getitem__)


def test_an_excluded_import_of_another_scheme_is_left_alone():
    graph = {'/i.ttl': ['urn:x']}
    assert list(import_closure(['/i.ttl'], graph.__getitem__, exclude=('urn:',))) == ['/i.ttl']


def _side_files(src):
    (src / 'shacl.ttl').write_text(HEADER)
    (src / 'instances.jsonld').write_text('[]\n')
    (src / 'context.jsonld').write_text('{"@context": {}}\n')


def test_a_relative_import_resolves_against_its_file(tmp_path, monkeypatch):
    src = tmp_path / 'src'
    src.mkdir()
    _ontology(src / 'core.owl.ttl', iri='urn:core')
    instance = _ontology(src / 'instance.owl.ttl', 'core.owl.ttl')
    _side_files(src)
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                  str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                  'https://example.org/context.jsonld', name='x')
    text = (tmp_path / 'pkg' / 'knowledge' / 'instance.owl.ttl').read_text()
    assert '<urn:core>' in text and 'core.owl.ttl>' not in text


def test_the_rewrite_does_not_depend_on_the_order_of_the_imports(tmp_path):
    # b's new IRI is what a writes for c: the import of c, once rewritten,
    # must not be rewritten again, and b's must not be taken for c's.
    c = _ontology(tmp_path / 'c.ttl')
    b = _ontology(tmp_path / 'b.ttl')
    a = _ontology(tmp_path / 'a.ttl', f'file://{b}', f'file://{c}')
    closure = import_closure([a])
    iri_of = {c: 'urn:c', b: f'file://{c}', a: 'urn:a'}
    text = _rewrite_imports(a, open(a, 'rb').read(), closure[a], iri_of).decode()
    assert f'owl:imports <file://{c}>, <urn:c>' in text


def test_the_published_context_is_quoted_in_kms_yaml(tmp_path):
    src = tmp_path / 'src'
    instance = _inputs(src)
    build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                  str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                  'https://example.org/c.jsonld\nversion: 9.9.9', name='x')
    config = yaml.safe_load((tmp_path / 'pkg' / 'kms.yaml').read_text())
    assert config['version'] == '0.1.0'
    assert config['context']['published'] == 'https://example.org/c.jsonld\nversion: 9.9.9'


def test_an_uppercase_scheme_is_a_url_not_a_local_path():
    graph = {'/i.ttl': ['https://a.org/b.ttl'],
             'https://a.org/b.ttl': ['HTTP://evil.example/x.ttl'],
             'http://evil.example/x.ttl': []}
    assert list(import_closure(['/i.ttl'], graph.__getitem__)) == \
        ['http://evil.example/x.ttl', 'https://a.org/b.ttl', '/i.ttl']


def test_an_import_not_written_as_an_iri_is_not_rewritten_silently(tmp_path):
    src = tmp_path / 'src'
    src.mkdir()
    core = _ontology(src / 'core.ttl', iri='urn:core')
    a = src / 'a.ttl'
    a.write_text(HEADER + f'@prefix ex: <file://{src}/> .\n'
                 f'<urn:a> a owl:Ontology ; owl:imports ex:core.ttl .\n'
                 f'<file://{core}> <urn:note> "x" .\n')
    closure = import_closure([str(a)])
    with pytest.raises(PackagingError, match='cannot be rewritten'):
        _rewrite_imports(str(a), a.read_bytes(), closure[str(a)],
                         {core: 'urn:core', str(a): 'urn:a'})


@pytest.mark.parametrize('published', ['https://e.org/c.jsonld', 'a"b\\c', 'x y',
                                       'emoji \U0001F600', 'tab\tnul\x00'])
def test_kms_yaml_values_round_trip(tmp_path, published):
    src = tmp_path / 'src'
    instance = _inputs(src)
    build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                  str(src / 'instances.jsonld'), str(src / 'context.jsonld'), published, name='x')
    config = yaml.safe_load((tmp_path / 'pkg' / 'kms.yaml').read_text())
    assert config['context']['published'] == published


@pytest.mark.parametrize('written', ['HTTPS://a.org/c.ttl', 'https://a.org/c.ttl', 'c.ttl'])
def test_an_import_of_the_same_scheme_in_any_case_is_rewritten(tmp_path, written):
    remote = {
        'https://a.org/b.ttl': (HEADER + '<urn:b> a owl:Ontology ; owl:imports <' + written + '> .\n').encode(),
        'https://a.org/c.ttl': (HEADER + '<urn:c> a owl:Ontology .\n').encode(),
    }

    def read(source):
        if source in remote:
            return remote[source]
        with open(source, 'rb') as handle:
            return handle.read()

    src = tmp_path / 'src'
    src.mkdir()
    instance = _ontology(src / 'instance.owl.ttl', 'https://a.org/b.ttl')
    _side_files(src)
    build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                  str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                  'https://example.org/context.jsonld', name='x', read=read)
    text = (tmp_path / 'pkg' / 'knowledge' / 'b.ttl').read_text()
    assert 'owl:imports <urn:c>' in text


# --- #947: downloads ---------------------------------------------------------------

class _Handler(http.server.BaseHTTPRequestHandler):
    """/ok a small ontology, /big more than the test cap, /ftp and /internal
    redirects off http(s) and to a host not allowed, anything else a 404."""

    def do_GET(self):                                          # noqa: N802
        if self.path == '/ok':
            body = (HEADER + '<urn:ok> a owl:Ontology .\n').encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path in ('/big', '/announced'):
            self.send_response(200)
            if self.path == '/announced':
                self.send_header('Content-Length', '5000')
            self.end_headers()
            self.wfile.write(b'#' * 5000)
        elif self.path in ('/ftp', '/elsewhere'):
            self.send_response(302)
            self.send_header('Location', 'ftp://example.org/x.ttl' if self.path == '/ftp'
                             else 'http://example.org/ok')
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    httpd = http.server.HTTPServer(('127.0.0.1', 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{httpd.server_address[1]}'
    httpd.shutdown()
    httpd.server_close()


def test_a_download_reads_an_allowed_host(server):
    assert b'urn:ok' in downloader(allowed_hosts={'127.0.0.1'})(f'{server}/ok')


def test_a_redirect_off_http_is_refused(server):
    with pytest.raises(PackagingError, match='redirects to ftp://example.org/x.ttl'):
        downloader(allowed_hosts={'127.0.0.1'})(f'{server}/ftp')


def test_a_redirect_to_a_host_not_allowed_is_refused(server):
    with pytest.raises(PackagingError, match='example.org is not an allowed host'):
        downloader(allowed_hosts={'127.0.0.1'})(f'{server}/elsewhere')


@pytest.mark.parametrize('path', ['/big', '/announced'])
def test_a_download_is_capped(server, path):
    with pytest.raises(PackagingError, match='more than 1000 bytes'):
        downloader(allowed_hosts={'127.0.0.1'}, max_bytes=1000)(f'{server}{path}')


def test_an_internal_address_is_refused_without_an_allow_list(server):
    with pytest.raises(PackagingError, match='127.0.0.1 is not a public address'):
        downloader()(f'{server}/ok')


def test_a_host_not_on_the_allow_list_is_refused(server):
    with pytest.raises(PackagingError, match='127.0.0.1 is not an allowed host'):
        downloader(allowed_hosts={'example.org'})(f'{server}/ok')


def test_a_url_import_that_cannot_be_fetched_names_the_url(tmp_path, server):
    src = tmp_path / 'src'
    src.mkdir()
    instance = _ontology(src / 'instance.owl.ttl', f'{server}/gone')
    _side_files(src)
    with pytest.raises(PackagingError,
                       match=f'cannot read {server}/gone \\(imported by .*instance.owl.ttl\\): .*404'):
        build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                      str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x',
                      read=downloader(allowed_hosts={'127.0.0.1'}))
    assert not os.path.exists(tmp_path / 'pkg')


def test_every_source_is_read_once(tmp_path):
    src = tmp_path / 'src'
    instance = _inputs(src)
    reads = []

    def read(source):
        reads.append(source)
        with open(source, 'rb') as handle:
            return handle.read()

    build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                  str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                  'https://example.org/context.jsonld', name='x', read=read)
    assert sorted(reads) == sorted(str(src / f) for f in ('core.owl.ttl', 'di.owl.ttl', 'instance.owl.ttl'))


# --- #947: the import rewrite ----------------------------------------------------------

def test_only_the_objects_of_owl_imports_are_rewritten(tmp_path):
    """The IRI of an import written elsewhere -- in a string literal, as a
    datatype, as the object of another property, in a comment -- stays."""
    core = _ontology(tmp_path / 'core.owl.ttl')
    a = tmp_path / 'a.ttl'
    a.write_text(HEADER + '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
                 f'<urn:a> a owl:Ontology ;\n'
                 f'    rdfs:comment "built from <file://{core}>" , \'\'\'and "<file://{core}>"\'\'\' ;\n'
                 f'    rdfs:label "x"^^<file://{core}> ;\n'
                 f'    rdfs:seeAlso [ rdfs:seeAlso <file://{core}> ] ;\n'
                 f'    owl:imports <file://{core}> .\n'
                 f'# owl:imports <file://{core}> in a comment\n')
    closure = import_closure([str(a)])
    iri_of = {str(a): 'urn:a', core: 'urn:core.owl.ttl'}
    text = _rewrite_imports(str(a), a.read_bytes(), closure[str(a)], iri_of).decode()
    assert text.count(f'<file://{core}>') == 5
    assert 'owl:imports <urn:core.owl.ttl> .' in text


@pytest.mark.parametrize('form', [
    'owl:imports <{c}>',
    '<http://www.w3.org/2002/07/owl#imports> <{c}>',
    'o:imports <{c}>',
    'owl:imports\n        <{c}> ; owl:imports <{c}>',
    'owl:versionInfo "1" ; owl:imports <{c}>',
    'owl:versionInfo "a;b" , """c.\n"""@en ; owl:imports <{c}>',
])
def test_an_import_is_rewritten_in_every_turtle_form(tmp_path, form):
    core = _ontology(tmp_path / 'core.owl.ttl')
    a = tmp_path / 'a.ttl'
    a.write_text(f'{HEADER}PREFIX o: <http://www.w3.org/2002/07/owl#>\n'
                 f'<urn:a> a owl:Ontology ; {form.format(c=f"file://{core}")} .\n')
    closure = import_closure([str(a)])
    text = _rewrite_imports(str(a), a.read_bytes(), closure[str(a)],
                            {str(a): 'urn:a', core: 'urn:core'}).decode()
    assert f'file://{core}' not in text and '<urn:core>' in text


# --- #947: nothing local ---------------------------------------------------------------

def test_text_that_only_resembles_a_local_place_is_harmless(tmp_path):
    """Input under .../opt and a literal mentioning .../options, or a literal
    with file:/ in it, is text, not a reference to this machine."""
    src = tmp_path / 'opt'
    instance = _inputs(src)
    (src / 'shacl.ttl').write_text(
        HEADER + '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
        f'<urn:s> rdfs:comment "see {src}ions and file:/etc/x" .\n')
    (src / 'instances.jsonld').write_text(json.dumps([{'id': 'urn:e', 'note': f'{src}ions, file:/x'}]))
    build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                  str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                  'https://example.org/context.jsonld', name='x')
    assert (tmp_path / 'pkg' / 'kms.yaml').exists()


def test_a_file_iri_in_a_member_is_refused(tmp_path):
    src = tmp_path / 'src'
    instance = _inputs(src)
    (src / 'shacl.ttl').write_text(HEADER + '<urn:s> owl:sameAs <file:///etc/hosts> .\n')
    with pytest.raises(PackagingError, match='shacl.ttl still names a file: IRI'):
        build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                      str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x')


def test_the_directory_of_an_import_that_is_no_root_is_local_too(tmp_path):
    src = tmp_path / 'src'
    lib = tmp_path / 'lib'
    lib.mkdir()
    core = _ontology(lib / 'core.owl.ttl')
    src.mkdir()
    instance = _ontology(src / 'instance.owl.ttl', f'file://{core}')
    _side_files(src)
    (src / 'instances.jsonld').write_text(json.dumps([{'id': 'urn:e', 'source': f'{lib}/data.csv'}]))
    with pytest.raises(PackagingError, match=f'model-instance.jsonld names {lib}, a directory'):
        build_package(str(tmp_path / 'pkg'), [instance], str(src / 'shacl.ttl'),
                      str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x')


# --- #947: errors and what a failure leaves --------------------------------------------

def test_imported_by_names_the_importer(tmp_path):
    """z imports b, b imports the missing c: c is imported by b, not by z,
    the alphabetically last of its ancestors."""
    c = tmp_path / 'c.ttl'
    b = _ontology(tmp_path / 'b.ttl', f'file://{c}')
    z = _ontology(tmp_path / 'z.ttl', f'file://{b}')
    with pytest.raises(PackagingError, match=f'cannot read {c} \\(imported by {b}\\)'):
        import_closure([z])


def test_an_output_path_that_is_a_file(tmp_path):
    (tmp_path / 'pkg').write_text('')
    with pytest.raises(PackagingError, match='is not a directory'):
        _build(tmp_path / 'src', tmp_path / 'pkg')
    with pytest.raises(PackagingError, match='cannot create'):
        _build(tmp_path / 'src', tmp_path / 'pkg' / 'below')
    assert (tmp_path / 'pkg').read_text() == ''


def test_a_failure_leaves_no_directory_it_created(tmp_path):
    src = tmp_path / 'src'
    instance = _inputs(src)
    (src / 'context.jsonld').write_text('{"@context": {"x": "file:///etc/x"}}\n')
    with pytest.raises(PackagingError, match='context.jsonld still names a file: IRI'):
        build_package(str(tmp_path / 'new' / 'er' / 'pkg'), [instance], str(src / 'shacl.ttl'),
                      str(src / 'instances.jsonld'), str(src / 'context.jsonld'),
                      'https://example.org/context.jsonld', name='x')
    assert not os.path.exists(tmp_path / 'new')


# --- #947: -x adds to the default exclusions, the blank-node labels ----------------------

def test_exclude_adds_to_the_defaults(tmp_path):
    src = tmp_path / 'src'
    src.mkdir()
    instance = _ontology(src / 'instance.owl.ttl', 'http://www.w3.org/ns/sosa/', 'urn:skip:me')
    _side_files(src)
    code = owl2kms.main(owl2kms.parse_args([instance, '-s', str(src / 'shacl.ttl'),
                                            '-m', str(src / 'instances.jsonld'),
                                            '-c', str(src / 'context.jsonld'), '-n', 'x',
                                            '-x', 'urn:skip:', '--rulesets', 'none',
                                            '-o', str(tmp_path / 'pkg')]))
    assert code == 0
    assert os.listdir(tmp_path / 'pkg' / 'knowledge') == ['instance.owl.ttl']


def test_the_blank_node_labels_are_specific():
    """A parsed _:n0 (JSON-LD keeps labels) must not meet the generated ones."""
    from lib.utils import BNODE_PREFIX, new_bnode
    label = str(new_bnode())
    assert BNODE_PREFIX != 'n' and label.startswith(BNODE_PREFIX)
    assert label[len(BNODE_PREFIX):].isdigit()


# --- the strict host mode (#1354) --------------------------------------------------

def test_the_help_names_the_limit_of_the_default_host_check(capsys):
    with pytest.raises(SystemExit):
        owl2kms.parse_args(['--help'])
    text = ' '.join(capsys.readouterr().out.split())
    assert 'resolves the name again' in text
    assert 'strict mode' in text


PACKAGE_MAKEFILES = ['translate_pumpExample.make', 'translate_simpleExample.make', 'translate_laserExample.make']


@pytest.mark.parametrize('makefile', PACKAGE_MAKEFILES)
def test_the_package_builds_of_ci_use_the_strict_host_mode(makefile):
    """make kms-packages (CI's package build) runs the package target of each
    example; its owl2kms.py call carries --allow-host with the hosts it needs."""
    import subprocess
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, makefile)) as handle:
        recipe = handle.read().split('\npackage:', 1)[1].split('\n\n', 1)[0]
    call = recipe[recipe.index('owl2kms.py'):]
    assert '$(KMS_ALLOW_HOST_ARGS)' in call
    args = subprocess.run(['make', '-s', '-f', makefile, '--eval', 'print-host-args: ; @echo $(KMS_ALLOW_HOST_ARGS)',
                           'print-host-args'], cwd=here, capture_output=True, text=True, check=True).stdout.split()
    assert args[0::2] == ['--allow-host'] * (len(args) // 2) and len(args) >= 2
    assert set(args[1::2]) >= {'industryfusion.github.io'}
