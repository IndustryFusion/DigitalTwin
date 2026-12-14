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

"""sh:deactivated on an sh:SPARQLConstraint or an sh:SPARQLRule itself (#1319).

Both methods read the constraints and the rules through the same two queries,
so what they leave out neither method compiles.
"""

import rdflib
from rdflib.namespace import RDFS, SH

from lib.shacl_construct_to_sql import sparql_get_all_rule_nodes
from lib.shacl_sparql_to_sql import sparql_get_all_sparql_nodes

PREFIXES = {'sh': SH, 'rdfs': RDFS}
SHAPES = '''
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix ex: <http://example.com/> .

sh:Violation rdfs:label "critical" .
sh:Warning rdfs:label "warning" .

ex:S a sh:NodeShape ; sh:targetClass ex:C ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "on" ; sh:severity sh:Warning ;
                sh:select "SELECT $this WHERE { $this ex:p ?v }" ] ,
              [ a sh:SPARQLConstraint ; sh:deactivated true ; sh:message "off" ; sh:severity sh:Violation ;
                sh:select "SELECT $this WHERE { $this ex:q ?v }" ] ,
              [ a sh:SPARQLConstraint ; sh:deactivated false ; sh:message "explicitly on" ;
                sh:select "SELECT $this WHERE { $this ex:r ?v }" ] ;
    sh:rule [ a sh:SPARQLRule ; sh:construct "CONSTRUCT { $this ex:on 1 } WHERE { }" ] ,
            [ a sh:SPARQLRule ; sh:deactivated true ; sh:construct "CONSTRUCT { $this ex:off 1 } WHERE { }" ] .

ex:Off a sh:NodeShape ; sh:targetClass ex:C ; sh:deactivated true ;
    sh:sparql [ a sh:SPARQLConstraint ; sh:message "shape off" ; sh:select "SELECT $this WHERE { }" ] ;
    sh:rule [ a sh:SPARQLRule ; sh:construct "CONSTRUCT { $this ex:shapeOff 1 } WHERE { }" ] .
'''


def graph():
    return rdflib.Graph().parse(data=SHAPES, format='turtle')


def test_a_deactivated_constraint_is_left_out_and_its_severity_with_it():
    rows = sorted((str(row.message), str(row.severitylabel) if row.severitylabel else None)
                  for row in graph().query(sparql_get_all_sparql_nodes, initNs=PREFIXES))
    assert rows == [('explicitly on', None), ('on', 'warning')]


def test_a_deactivated_rule_is_left_out():
    rows = [str(row.construct) for row in graph().query(sparql_get_all_rule_nodes)]
    assert rows == ['CONSTRUCT { $this ex:on 1 } WHERE { }']
