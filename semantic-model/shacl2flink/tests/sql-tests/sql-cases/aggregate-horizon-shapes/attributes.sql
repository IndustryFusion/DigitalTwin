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
-- The three forms of shacl.ttl over a history, every rule with PT1H. A
-- window keeps the versions of an attribute instance newer than its newest
-- time minus one hour (all times 2026-01-01).
--
--   urn:cutter:1  availabilityState 10:00, 11:00, 11:30 (window: 11:00, 11:30),
--                 speed 09:00, 11:20 (window: 11:20), hasOutWorkpiece
--                 workpiece:1 at 10:00, workpiece:2 at 11:10 and 11:40
--                 (window: the two of workpiece:2).
--   urn:cutter:2  speed 11:00, hasOutWorkpiece workpiece:2 at 11:00.
--   urn:cutter:3  speed 12:00, no workpiece.
--
-- (a) goodCount, the versions of availabilityState and speed: cutter:1
--     2 + 1 = 3 (5 without the window), cutter:2 1, cutter:3 1.
-- (b) totalCount, the pairs of a version of $this and a version of any
--     cutter pointing at the same workpiece: cutter:1 2 x 3 = 6 (7 without
--     the window: workpiece:1 adds 1 x 1), cutter:2 1 x 3 = 3.
-- (c) availabilityTimeAgg, the workpiece versions in the OPTIONAL: cutter:1
--     2 (3 without the window), cutter:2 1, cutter:3 0.

INSERT INTO `attributes` VALUES
('urn:cutter:1\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T10:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '0', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/oee/v0.9/availabilityState\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/oee/v0.9/availabilityState', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:30:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/speed\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/speed', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '5', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T09:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/speed\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/speed', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '6', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:20:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:1', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T10:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:2', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:10:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:1\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:1', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:2', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:40:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:2\https://industry-fusion.com/types/v0.9/speed\@none', CAST(NULL as STRING), 'urn:cutter:2', 'https://industry-fusion.com/types/v0.9/speed', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '3', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:2\https://industry-fusion.com/types/v0.9/hasOutWorkpiece\@none', CAST(NULL as STRING), 'urn:cutter:2', 'https://industry-fusion.com/types/v0.9/hasOutWorkpiece', '@id', NULL, 'https://uri.etsi.org/ngsi-ld/Relationship', 'urn:workpiece:2', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T11:00:00.000Z', CURRENT_TIMESTAMP),
('urn:cutter:3\https://industry-fusion.com/types/v0.9/speed\@none', CAST(NULL as STRING), 'urn:cutter:3', 'https://industry-fusion.com/types/v0.9/speed', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '4', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T12:00:00.000Z', CURRENT_TIMESTAMP),
('urn:workpiece:1\https://industry-fusion.com/types/v0.9/weight\@none', CAST(NULL as STRING), 'urn:workpiece:1', 'https://industry-fusion.com/types/v0.9/weight', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '10', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T09:00:00.000Z', CURRENT_TIMESTAMP),
('urn:workpiece:2\https://industry-fusion.com/types/v0.9/weight\@none', CAST(NULL as STRING), 'urn:workpiece:2', 'https://industry-fusion.com/types/v0.9/weight', '@value', NULL, 'https://uri.etsi.org/ngsi-ld/Property', '20', '@none', NULL, CAST(NULL AS STRING), CAST(NULL AS BOOLEAN), CAST(NULL AS BOOLEAN), '2026-01-01T09:00:00.000Z', CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:cutter:1', 'https://industry-fusion.com/types/v0.9/cutter', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:cutter:2', 'https://industry-fusion.com/types/v0.9/cutter', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:cutter:3', 'https://industry-fusion.com/types/v0.9/cutter', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:1', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
INSERT INTO `entities` VALUES
('urn:workpiece:2', 'https://industry-fusion.com/types/v0.9/workpiece', false, CURRENT_TIMESTAMP);
