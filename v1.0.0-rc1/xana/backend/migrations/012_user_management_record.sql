--
-- Copyright (c) 2026 IndustryFusion Foundation
--
-- Licensed under the Apache License, Version 2.0 (the "License");
-- you may not use this file except in compliance with the License.
-- You may obtain a copy of the License at
--
--   http://www.apache.org/licenses/LICENSE-2.0
--
-- Unless required by applicable law or agreed to in writing, software
-- distributed under the License is distributed on an "AS IS" BASIS,
-- WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
-- See the License for the specific language governing permissions and
-- limitations under the License.

-- Every change and refusal of user management in XANA (tenant-user-management): who (the operator's id and
-- username), when, whom (the target's id and username, null when unknown), the action (create, roles, disable,
-- enable, reset_password, delete), the role sets held in full before and after (ids, null where they don't apply),
-- every role granted and removed (as they read, such as "Factory-Admin on scorpio"), the outcome (succeeded,
-- failed, refused) and a failure's message. Never a password or token.
CREATE TABLE IF NOT EXISTS user_admin_actions (
    id                BIGSERIAL PRIMARY KEY,
    at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    operator_id       TEXT,
    operator_username TEXT,
    target_id         TEXT,
    target_username   TEXT,
    action            TEXT NOT NULL,
    sets_before       JSONB,
    sets_after        JSONB,
    roles_granted     JSONB NOT NULL DEFAULT '[]',
    roles_removed     JSONB NOT NULL DEFAULT '[]',
    outcome           TEXT NOT NULL,
    message           TEXT
);

-- A test installation may hold the table from before it recorded each role.
ALTER TABLE user_admin_actions ADD COLUMN IF NOT EXISTS roles_granted JSONB NOT NULL DEFAULT '[]';
ALTER TABLE user_admin_actions ADD COLUMN IF NOT EXISTS roles_removed JSONB NOT NULL DEFAULT '[]';

CREATE INDEX IF NOT EXISTS user_admin_actions_at ON user_admin_actions (at DESC);
