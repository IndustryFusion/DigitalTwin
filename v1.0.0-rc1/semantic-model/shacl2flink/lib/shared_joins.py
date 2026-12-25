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
"""
One join chain for every constraint kind of the property and the relationship statement (--shared-joins).

Each of the two statements defines its join chain once, as the CTE A1 (entity x constraint row x the attribute
at the constraint's depth x the class lookup), and reads it in one UNION ALL branch per constraint kind. SQLite
evaluates the CTE as written. Flink inlines a CTE into every branch that reads it and pushes each branch's own
filter (`pattern IS NOT NULL`, ...) and column set into the joins; the copies then differ in their digest, sub-plan
reuse cannot merge them, and every kind runs its own copy of the chain. Every attribute record is stored and
probed once per kind.

The shared form reads A1 exactly once:

    V AS (SELECT this, K.kind, ..., CASE K.kind WHEN 0 THEN <event 0> WHEN 1 THEN <event 1> ... END AS event,
                 CASE K.kind WHEN 1 THEN <text 1> ... END AS `text`, ..., <counted item> AS citem
          FROM A1 CROSS JOIN <the kinds that fire on the row> AS K)
    SELECT this, event, ..., CASE WHEN kind = 0 THEN <count text> ELSE MAX(`text`) END, `instance`
    FROM V GROUP BY this, kind, constraint_id, event, `instance`, severity, propertyPath, minCount, maxCount
    HAVING kind <> 0 OR <count condition>

The event, text and WHERE of every kind are those of its classic branch: each branch template names them as
Jinja set blocks (`event`, `text`, `where`; the count also `counted_case` and its `constraint_cond`), and this
module reads them from the rendered template module. Nothing is parsed out of rendered SQL.

* The row-level kinds pass the same GROUP BY as the count, so that the chain has a single consumer: a second
  consumer of V next to the aggregate would be inlined again and the chain duplicated. The WHERE of a kind is
  evaluated before the aggregate, so a row-level group only ever holds violating rows.
* The count kind is the classic count with its counted expression moved into the column `citem`; the template is
  rendered with `counted_column='citem'`, so its HAVING and its text aggregate that column. The group key is a
  superset of the classic one: constraint_id fixes the target class and the path, and with the path fixed the
  event and `instance` are the parent path and the parent instance. `edeleted` stays an aggregate in the HAVING
  and is never a grouping key (sql_check_relationship_property_count).
* Flink: the kinds come from an UNNEST of an array built from the row, the kind's number where its WHERE holds and
  NULL otherwise. It must depend on the row: the UNNEST of a constant array is decorrelated into a cross join with
  a Values source, a non-equi join through a single-parallelism exchange that stores both inputs. Built from the
  row it stays a stateless Correlate. SQLite has no UNNEST: a constant table of the kinds, and the WHERE of the
  kind as a CASE.
* Retraction: everything upstream of V is unchanged. The Correlate and the Calc are deterministic per row, so a
  withdrawn A1 row withdraws the same V rows from the same groups, and a row-level group whose last violating row
  is withdrawn is deleted by the aggregate, as the classic row was withdrawn from the sink. The job keeps no state
  TTL (validation-state), so the aggregate's accumulators never expire.
"""

COUNT_KIND = 0


class Kind:
    """The parts of one constraint kind, read from its rendered template module."""

    def __init__(self, module, count=False):
        self.event = str(module.event)
        self.text = str(module.text)
        self.where = str(module.where)
        self.count = count
        if count:
            self.counted_case = str(module.counted_case)
            self.having = str(module.constraint_cond)


def _case(arms, default='NULL'):
    whens = '\n            '.join(f'WHEN {kind} THEN {expression}' for kind, expression in arms)
    return f'CASE K.kind\n            {whens}\n            ELSE {default} END'


def _kinds_source(conditions, sqlite):
    """The fan-out of an A1 row into the kinds that fire on it, and the WHERE that keeps those."""
    if sqlite:
        source = '(' + ' UNION ALL '.join(f'SELECT {kind} AS kind' for kind, _ in conditions) + ') AS K'
        return source, _case(conditions, 'false')
    arms = ',\n        '.join(f'CASE WHEN {condition} THEN {kind} ELSE CAST(NULL AS INTEGER) END'
                              for kind, condition in conditions)
    return f'UNNEST(ARRAY[\n        {arms}]) AS K(kind)', 'K.kind IS NOT NULL'


def shared_statement(base, count, kinds, sqlite):
    """
    `base` is the rendered head of the statement, `INSERT ... WITH ... A1 AS (...)`; `count` is the Kind of the
    count, rendered with counted_column='citem'; `kinds` are the row-level Kinds in the order of the classic
    branches. Returns the statement, before the dialect is processed.
    """
    assert count.count and not any(kind.count for kind in kinds)
    numbered = [(COUNT_KIND, count)] + list(enumerate(kinds, start=COUNT_KIND + 1))
    events = [(number, kind.event) for number, kind in numbered]
    texts = [(number, kind.text) for number, kind in numbered if not kind.count]
    conditions = [(number, f'({kind.where}\n        )') for number, kind in numbered]
    source, where = _kinds_source(conditions, sqlite)
    timestamp = '\n    ,CURRENT_TIMESTAMP' if sqlite else ''
    return f"""{base.rstrip()},
V AS (
    SELECT this, K.kind AS kind, constraint_id, severity, propertyPath, minCount, maxCount,
        {_case(events)} AS event,
        {_case(texts)} AS `text`,
        CASE WHEN K.kind = {COUNT_KIND} THEN `parentInstance` ELSE `instance` END AS `instance`,
        edeleted,
        CASE WHEN K.kind = {COUNT_KIND} THEN {count.counted_case} ELSE NULL END AS citem
    FROM A1 CROSS JOIN {source}
    WHERE {where}
)
SELECT this AS resource,
    event,
    constraint_id,
    true AS triggered,
    severity,
    CASE WHEN kind = {COUNT_KIND} THEN {count.text} ELSE MAX(`text`) END AS `text`{timestamp}
    , `instance` AS `instance`
FROM V
GROUP BY this, kind, constraint_id, event, `instance`, severity, propertyPath, minCount, maxCount
HAVING kind <> {COUNT_KIND} OR ({count.having})"""
