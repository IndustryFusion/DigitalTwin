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
"""The rdf table holds the knowledge transitively closed (#1257).

The classic engine translates `?a rdfs:subClassOf* ?b` with both ends known as
`?a = ?b` or a `rdfs:subClassOf` row of the rdf table: right only while every
path that fills the table closes the knowledge. All of them build it with
create_rdf_table.py (make build, the KMS deployer through deploy_validation.sh,
the SemForge cross-check), whose rdf.postgres Debezium copies to iff.rdf."""

import os
import sqlite3
import subprocess
import sys

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
EX = 'https://example.org/'
SUB_CLASS_OF = '<http://www.w3.org/2000/01/rdf-schema#subClassOf>'
KNOWLEDGE = f'''@prefix ex: <{EX}> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Plasmacutter rdfs:subClassOf ex:Cutter .
ex:Cutter rdfs:subClassOf ex:Machine .
ex:state_ON ex:isValidFor ex:Cutter .
'''


def subclass_rows(tmp_path):
    (tmp_path / 'knowledge.ttl').write_text(KNOWLEDGE)
    subprocess.run([sys.executable, os.path.join(TOOLS, 'create_rdf_table.py'), 'knowledge.ttl'], cwd=tmp_path,
                   check=True, capture_output=True, env=dict(os.environ, PYTHONPATH=TOOLS))
    database = sqlite3.connect(':memory:')
    database.executescript((tmp_path / 'output' / 'rdf.sqlite').read_text())
    return {(s[len(EX) + 1:-1], o[len(EX) + 1:-1]) for s, o in
            database.execute('SELECT subject, object FROM rdf WHERE predicate = ?', (SUB_CLASS_OF,))}


def test_the_rdf_table_holds_the_closure_of_subclass_of(tmp_path):
    rows = subclass_rows(tmp_path)
    assert ('Plasmacutter', 'Machine') in rows                        # transitive, two steps
    assert {('Plasmacutter', 'Plasmacutter'), ('Cutter', 'Cutter'), ('Machine', 'Machine')} <= rows  # reflexive
    # a value that is no class has no row: its zero-length step is the translation's `?a = ?b`
    assert not [row for row in rows if 'state_ON' in row]
