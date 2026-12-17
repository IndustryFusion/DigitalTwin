#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

import rdflib
import argparse

# Remote JSON-LD contexts: the NGSI-LD core context from the repository, never from uri.etsi.org (#1420).
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_CONTEXTS = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), _os.pardir, _os.pardir, _os.pardir, 'contexts')
if _CONTEXTS not in _sys.path:
    _sys.path.insert(0, _CONTEXTS)
try:
    import vendored_contexts  # noqa: E402
except ImportError:  # a copy outside the repository
    vendored_contexts = None
if vendored_contexts is not None:
    vendored_contexts.install()

def load_ttl_and_query(input_file, input_format, sparql_query_file, additional_files=()):
    # Initialize an RDF graph
    graph = rdflib.Graph()
    contextgraph = rdflib.Graph()

    # Load the Turtle file into the graph, with the files to add (e.g. the ontologies a nodeset imports)
    graph.parse(input_file, format=input_format)
    for additional_file in additional_files:
        graph.parse(additional_file)
    contextgraph.parse("context.jsonld", format="json-ld")
    # Extract namespaces from the graph
    init_ns = {prefix: rdflib.Namespace(ns) for prefix, ns in contextgraph.namespaces()}

    # Load the SPARQL query from the file
    with open(sparql_query_file, "r") as f:
        sparql_query = f.read()

    # Execute the SPARQL query against the graph with initial namespaces
    results = graph.query(sparql_query, initNs=init_ns)

    # Write the results to stdout
    for row in results:
        print(row)

    if not results:
        print("No results found.")

def main():
    # Set up argument parsing
    parser = argparse.ArgumentParser(description="Apply a SPARQL query to a Turtle file and output the results.")
    parser.add_argument("input_file", help="The path to the input file")
    parser.add_argument("-f", "--input_format", help="Format of input file, e.g. ttl or json-ld", default="ttl")
    parser.add_argument("sparql_query_file", help="The path to the SPARQL query file")
    parser.add_argument("-a", "--add", action="append", default=[],
                        help="A further file to load into the graph, e.g. an imported ontology (repeatable)")

    # Parse the arguments
    args = parser.parse_args()

    # Load the TTL and SPARQL query, and execute
    load_ttl_and_query(args.input_file, args.input_format, args.sparql_query_file, args.add)

if __name__ == "__main__":
    main()
