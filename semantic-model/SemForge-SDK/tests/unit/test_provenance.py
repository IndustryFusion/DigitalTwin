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

"""Provenance and tiers: why a constraint exists."""

from click.testing import CliRunner

from semforge.cli import cli
from semforge.provenance import Origin, Provenance, Tier, build_provenance


def test_every_corpus_shape_has_an_origin_with_a_locator(corpus):
    """M3 acceptance: why() on an imported constraint reports origin, file and line."""
    from semforge.validate.shapes import node_shapes

    provenance = build_provenance(corpus)
    for shape in node_shapes(corpus.shapes):
        origin = provenance.of(shape)
        assert origin is not None, f'{shape} has no provenance'
        assert origin.kind == 'imported-shacl'
        assert origin.tier == Tier.DECLARED.value
        assert ':' in origin.locator and origin.locator.rsplit(':', 1)[1].isdigit()


def test_ontology_elements_are_distinguished_from_shapes(corpus):
    provenance = build_provenance(corpus)
    kinds = {origin.kind for origin in provenance.origins.values()}
    assert kinds == {'imported-shacl', 'imported-ontology'}


def test_provenance_round_trips_through_the_sidecar(corpus, tmp_path):
    """Stored out of band, never as triples in knowledge.ttl or shacl.ttl.

    Those files feed shacl2flink, closure computation and Fuseki, all of which
    would read tooling triples as domain knowledge.
    """
    provenance = build_provenance(corpus)
    path = str(tmp_path / '.semforge' / 'provenance.jsonl')
    provenance.save(path)

    reloaded = Provenance.load(path)
    assert len(reloaded) == len(provenance)
    for subject, origin in provenance.origins.items():
        assert reloaded.of(subject).locator == origin.locator


def test_loading_absent_provenance_is_empty_not_an_error(tmp_path):
    assert len(Provenance.load(str(tmp_path / 'nothing.jsonl'))) == 0


def test_tiers_exist_and_declared_is_the_only_one_that_compiles():
    assert {t.value for t in Tier} == {'observed', 'proposed', 'declared'}
    assert Origin(subject='x', kind='derived-proposal',
                  tier=Tier.PROPOSED.value).tier != Tier.DECLARED.value


def test_coverage_of_one_shape_names_where_it_is_declared(corpus_path):
    """`semforge test --shape` took over `semforge explain` (#1564)."""
    result = CliRunner().invoke(cli, ['test', corpus_path, '--shape', 'StateOnFilterShape'])
    assert 'StateOnFilterShape' in result.output
    assert 'declared  ' in result.output and 'shacl.ttl:' in result.output
    assert 'fires on' in result.output and 'holds on' in result.output


def test_coverage_of_one_shape_says_when_no_example_makes_it_fire(corpus_path):
    """The H6 warning, surfaced where an author will actually read it."""
    result = CliRunner().invoke(cli, ['test', corpus_path, '--shape', 'StateOnFilterShape'])
    assert 'fires on  no test case' in result.output


def test_coverage_of_an_unknown_shape_says_so(corpus_path):
    result = CliRunner().invoke(cli, ['test', corpus_path, '--shape', 'NoSuchShape'])
    assert result.exit_code == 1
    assert "no shape whose name contains 'NoSuchShape'" in result.output
