-- Copyright (c) 2026 IndustryFusion Foundation
--
-- Licensed under the Apache License, Version 2.0 (the "License");
-- you may not use this file except in compliance with the License.
-- You may obtain a copy of the License at
--
--    http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS,
-- WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
-- See the License for the specific language governing permissions and
-- limitations under the License.
--
-- The time horizon of the aggregates over attribute history (lib/horizon.py)
-- with deletes and write times, which no model file can express. The rules
-- are those of kms-rules/test8: totalCount = COUNT(DISTINCT workpiece) over
-- the window PT1H of hasOutWorkpiece, availabilityTimeAgg = SUM(state) over
-- the window PT24H of availabilityState (the default) and goodCount =
-- COUNT(state) over its window PT2H (the shape's): one window per (attribute,
-- horizon). A window keeps the versions of one attribute instance newer than
-- its newest time minus the horizon.
--
--   urn:cutter:1  live. Its last availabilityState version is deleted=true:
--                 it is a version of the instance, so it anchors the window
--                 (13:00), but it counts nowhere; 10:30 is within PT24H and
--                 still counts in the sum (0+1+1 = 2), but not within PT2H
--                 (> 11:00): 2 observations.
--   urn:cutter:3  the entity is deleted (the bridge deletes it and every
--                 attribute): its history rows stay in the topic, but the
--                 live-only entities_view retracts the entity, so every
--                 aggregate of it is withdrawn -- no row at all.
--   urn:cutter:4  live; one workpiece relationship points at a deleted
--                 workpiece entity, which retracts that row from the group:
--                 the count is of what is left, the window does not change.
--   urn:cutter:5  versions without observedAt: their time is the write time
--                 ts. hasOutWorkpiece 10:00, 10:30, 11:05 (ts only): the
--                 window PT1H of 11:05 keeps 10:30 and 11:05 (2 workpieces).
--                 availabilityState 1 at ts 10:00 and 11:00, then 0 observed
--                 the next day 10:30: within PT24H 10:00 is out, 11:00 in
--                 (sum 1); within PT2H only the day-2 version (1 observation).

INSERT INTO `attributes` VALUES
('urn:cutter:1\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T10:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:2', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:3', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:30:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:4', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T12:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '0', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T10:30:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:30:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T12:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', CAST(NULL AS STRING), '@none', NULL, CAST(NULL AS STRING), true, CAST(NULL AS BOOLEAN), '2026-01-01T13:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:3\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:3', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T10:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:3\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:3', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:2', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:3\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:3', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:3\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:3', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', CAST(NULL AS STRING), '@none', NULL, CAST(NULL AS STRING), true, CAST(NULL AS BOOLEAN), '2026-01-01T13:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:3\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:3', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', CAST(NULL AS STRING), '@none', NULL, CAST(NULL AS STRING), true, CAST(NULL AS BOOLEAN), '2026-01-01T13:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:4\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:4', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:5', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:10:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:4\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:4', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:9', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:40:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:4\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:4', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:6', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:50:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:4\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:4', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:50:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:5\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:5', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), CAST(NULL AS STRING), '2026-01-01 10:00:00'),
('urn:cutter:5\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:5', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:2', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), CAST(NULL AS STRING), '2026-01-01 10:30:00'),
('urn:cutter:5\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:5', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:3', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), CAST(NULL AS STRING), '2026-01-01 11:05:00'),
('urn:cutter:5\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:5', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), CAST(NULL AS STRING), '2026-01-01 10:00:00'),
('urn:cutter:5\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:5', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), CAST(NULL AS STRING), '2026-01-01 11:00:00'),
('urn:cutter:5\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:5', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '0', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-02T10:30:00.000Z', '2026-01-02 10:30:01');
INSERT INTO `entities` VALUES
('urn:cutter:1', 'https://industry-fusion.com/types/v0.9/cutter', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:cutter:3', 'https://industry-fusion.com/types/v0.9/cutter', true, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:cutter:4', 'https://industry-fusion.com/types/v0.9/cutter', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:cutter:5', 'https://industry-fusion.com/types/v0.9/cutter', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:1', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:2', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:3', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:4', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:5', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:6', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:9', 'https://industry-fusion.com/types/v0.9/workpiece', true, CURRENT_TIMESTAMP);
