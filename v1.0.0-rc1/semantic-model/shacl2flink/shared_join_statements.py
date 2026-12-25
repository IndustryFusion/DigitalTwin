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
"""
The statements of the shared join chain (lib/shared_joins.py) in a Flink job's plan.

    shared_join_statements.py <plan.json>    (Flink REST /jobs/<id>/plan)

Prints their number. The build writes how many statements read their join
chain once into output/shared-join-statements.txt. Each of them has one
aggregate grouped by the constraint kind and the constraint, which no other
statement of the validation has. Standard library only: it runs where the
end-to-end tests run.
"""
import json
import re
import sys

SHARED_AGGREGATE = re.compile(r'GroupAggregate\(groupBy=\[[^\]]*\bkind, constraint_id\b')


def shared_statements(plan):
    """The number of shared aggregates in a plan."""
    return sum(len(SHARED_AGGREGATE.findall(node['description'])) for node in plan['plan']['nodes'])


if __name__ == '__main__':
    with open(sys.argv[1]) as planfile:
        print(shared_statements(json.load(planfile)))
