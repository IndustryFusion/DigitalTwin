--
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
-- The two tables the platform's Debezium connectors read, with rows that cover
-- the column types the records carry: Scorpio's entity table (jsonb, timestamp,
-- geometry, text[]; REPLICA IDENTITY FULL, so an update has its before) and
-- shacl2flink's rdf table (create_rdf_table.py).
CREATE EXTENSION IF NOT EXISTS postgis;
-- Scorpio's entity table as the platform's Scorpio has it (V20221122.1__move161 and earlier)
CREATE TABLE public.entity (id TEXT NOT NULL PRIMARY KEY, entity JSONB, createdat TIMESTAMP, modifiedat TIMESTAMP,
  location GEOMETRY(Geometry, 4326), e_types TEXT[], scopes TEXT[]);
ALTER TABLE public.entity REPLICA IDENTITY FULL;
INSERT INTO public.entity VALUES
 ('urn:a:1', '{"@id":"urn:a:1","@type":["urn:T"],"urn:p":[{"@type":["https://uri.etsi.org/ngsi-ld/Property"],"https://uri.etsi.org/ngsi-ld/hasValue":[{"@value":1.5}]}]}',
  '2026-01-01 10:00:00.123', '2026-01-01 10:00:00.120', ST_SetSRID(ST_MakePoint(8.5, 49.1), 4326), '{urn:T}', NULL),
 ('urn:a:2', '{"@id":"urn:a:2","@type":["urn:T"]}', '2026-01-01 10:00:00', NULL, NULL, '{urn:T,urn:U}', '{/a/b}');
-- shacl2flink's rdf table (create_rdf_table.py)
CREATE TABLE public.rdf (subject text NOT NULL, predicate text NOT NULL, object text, index bigint NOT NULL,
  PRIMARY KEY (subject, predicate, index));
INSERT INTO public.rdf VALUES ('<urn:s1>','<urn:p>','"o1"',0), ('<urn:s2>','<urn:p>',NULL,0), ('<urn:s3>','<urn:p>','<urn:o>',1);
SELECT pg_create_logical_replication_slot('rdf_slot', 'decoderbufs');
