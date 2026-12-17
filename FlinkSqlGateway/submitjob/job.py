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

from pyflink.table import TableEnvironment, EnvironmentSettings
import json
import pathlib
import os
import sys


JARDIR = '/opt/gateway/jars'

with open('data/SQL-structures.json') as f:
    d = json.load(f)

    env_settings = EnvironmentSettings.in_streaming_mode()
    table_env = TableEnvironment.create(env_settings)

    # Get all jars from /opt/gateway/jar
    jars = ';'.join(list(map(lambda x: "file://"+str(x),
                             pathlib.Path(JARDIR).glob('*.jar'))))

    table_env.get_config().set("pipeline.classpaths", jars)

    # Register the functions of shacl2flink's SPARQL_ENGINE=ladder. Their
    # jar is in /opt/flink/lib, for the Task Managers as well.
    for name in ('Route', 'Step', 'Match', 'Value', 'Text', 'Group'):
        table_env.create_java_temporary_system_function(
            f'sparql_{name.lower()}',
            f'org.industryfusion.sparql.Functions${name}')

    # Register udf models
    for file in os.scandir('udf'):
        if file.name.endswith('.py') and file.name != '__init__.py':
            try:
                print(f"Executing {file.name}")
                f = open('udf/' + file.name).read()
                exec(f)
                register(table_env)  # noqa: F821
            except Exception as error:
                print(error)

    # Create SETs
    if 'sqlsettings' in d:
        sets = d['sqlsettings']
        for set in sets:
            keys = list(set.keys())
            key = keys[0]
            value = set[key]
            print(f'SET: {key}, {value}')
            table_env.get_config().set(key, value)

    # Create Tables
    if 'tables' in d:
        tables = d['tables']
        for table in tables:
            table_env.execute_sql(table)

    # Create Views
    if 'views' in d:
        views = d['views']
        for view in views:
            table_env.execute_sql(view)

    # CREATE SQL Statement SET

    statement_set = table_env.create_statement_set()
    for statement in d["sqlstatementset"]:
        statement_set.add_insert_sql(statement)

    try:
        jobresult = statement_set.execute()
        print(f'JobID=[{jobresult.get_job_client().get_job_id()}]')
    except Exception as e:
        print(f'Error executing statement set: {e}')
        sys.exit(1)
