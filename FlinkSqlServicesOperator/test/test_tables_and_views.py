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
Unittests for tables_and_views.py
"""
from unittest import TestCase
import unittest
from bunch_py3 import Bunch
from mock import patch

import tables_and_views as target


# Mock functions
# --------------
GLOBAL_MESSAGE = ''

class Logger():
    """
    mock for logger
    """
    def info(self, message):
        """
        mock for info
        """

    def debug(self, message):
        """
        mock for debug
        """

    def error(self, message):
        """
        mock for error
        """

   # pylint: disable=global-statement,no-self-use
    def warning(self, message):
        """
        mock for warning
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = message

# pylint: disable=unused-argument
def kopf_info(body, reason, message):
    """
    mock for kopf_info
    """



class TestDdlCreation(TestCase):
    """
    tests for ddl creation
    """
    create_kafka_ddl_used = False
    create_upsert_kafka_ddl_used = False

    @staticmethod
    # pylint: disable=global-statement
    def create_kafka_ddl(beamsqltable, logger):
        """
        mock for create_kafka_ddl
        """
        TestDdlCreation.create_kafka_ddl_used = True


    @patch('tables_and_views.create_kafka_ddl',
        create_kafka_ddl)
    def test_create_ddl_from_beamsqltable(self):
        """
        test for create_ddl_from_beamsqltable
        """
        TestDdlCreation.create_kafka_ddl_used = False

        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka"
        }

        target.create_ddl_from_beamsqltables(beamsqltable, Logger())
        self.assertEqual(TestDdlCreation.create_kafka_ddl_used, True)

    @staticmethod
    # pylint: disable=global-statement
    def create_upsert_kafka_ddl(beamsqltable, logger):
        """
        mock for create_upsert_kafka_ddl
        """
        TestDdlCreation.create_upsert_kafka_ddl_used = True


    @patch('tables_and_views.create_upsert_kafka_ddl',
        create_upsert_kafka_ddl)
    def test_create_upsert_ddl_from_beamsqltable(self):
        """
        test for create_upsert_ddl_from_beamsqlable
        """
        TestDdlCreation.create_upsert_kafka_ddl_used = False

        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "upsert-kafka"
        }

        target.create_ddl_from_beamsqltables(beamsqltable, Logger())
        self.assertEqual(TestDdlCreation.create_upsert_kafka_ddl_used, True)

    def test_warning(self):
        """
        test warnings for create_ddl_from_beamsqltables without connector spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""

        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "wrong"
        }

        target.create_ddl_from_beamsqltables(beamsqltable, Logger())
        self.assertTrue(GLOBAL_MESSAGE.startswith("Beamsqltable name has not supported connector:"))


class TestcreateKafkaDdl(TestCase):
    """
    tests for create_kafka_ddl
    """
    # pylint: disable=global-statement
    def test_create_ddl_from_beamsqltable(self):
        """
        test successful kafka_ddl creation
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
                "format": "json"
            },
            "kafka": {
                "topic": "topic",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, "CREATE TABLE `name` (`field1` field1,`field2` field2) WITH "\
            "('connector' = 'kafka','format' = 'json', 'topic' = 'topic',"\
            "'properties.bootstrap.servers' = 'bootstrap.servers');")

    def test_create_ddl_from_beamsqltable_noformat(self):
        """
        test create_ddl_from_eamsqltable withtout format spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
            },
            "kafka": {
                "topic": "topic",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, None)

    def test_create_ddl_from_beamsqltable_no_value(self):
        """
        test create_ddl_from_beamsqltable with no value in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
                "format": "json"
            },
            "kafka": {
                "topic": "topic",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, "CREATE TABLE `name` (`field1` field1,`field2` field2) WITH "\
            "('connector' = 'kafka','format' = 'json', 'topic' = 'topic'"\
            ",'properties.bootstrap.servers' = 'bootstrap.servers');")


    def test_create_ddl_from_beamsqltable_notopic(self):
        """
        test create_ddl_from_beamsqltable with no topic in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
                "format": "json"
            },
            "kafka": {
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, None)


    def test_create_ddl_from_beamsqltable_noname(self):
        """
        test create_ddl_from_beamsqltable with no name in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
                "format": "json"
            },
            "kafka": {
                "topic": "topic",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, "CREATE TABLE `name` (`field1` field1,`field2` field2) WITH "\
            "('connector' = 'kafka','format' = 'json', 'topic' = 'topic'"\
            ",'properties.bootstrap.servers' = 'bootstrap.servers');")




    def test_create_ddl_from_beamsqltable_nobootstrap(self):
        """
        test creae_ddl_from_beamsqltable with no bootstrap in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
                "format": "json"
            },
            "kafka": {
                "topic": "topic",
                "properties": {
                }
            }
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, None)


    def test_create_ddl_from_beamsqltable_nokafka(self):
        """
        test create_ddl_from_beamsqltable with no kafka in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
                "format": "json"
            }
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, None)


    def test_create_ddl_from_beamsqltable_novalue(self):
        """
        test create_ddl_from_beamsqltable wiht no value in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ]
        }

        result = target.create_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, None)

    def test_create_upsert_ddl_from_beamsqltable(self):
        """
        test create_upsert_ddl_from_beamsqltable
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "upsert-kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "primaryKey": ["primaryKey"],
            "value": {
                "format": "json"
            },
            "kafka": {
                "topic": "topic",
                "key.format":  "json",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_upsert_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, "CREATE TABLE `name` (`field1` field1,`field2` field2,"\
            " PRIMARY KEY (primaryKey) NOT ENFORCED) WITH "\
            "('connector' = 'upsert-kafka','value.format' = 'json', 'topic' = 'topic',"\
            " 'key.format' = 'json',"\
            "'properties.bootstrap.servers' = 'bootstrap.servers');")


    def test_create_upsert_ddl_from_beamsqltable_novalue(self):
        """
        test create_upsert_ddl_from_beamsqltable with no value in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "upsert-kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "primaryKey": ["primaryKey"],
            "kafka": {
                "topic": "topic",
                "key.format":  "json",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_upsert_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, None)

    def test_create_upsert_ddl_from_beamsqltable_noname(self):
        """
        test create_upsert_ddl_from_beamsqltable with no name in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "upsert-kafka",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "primaryKey": ["primaryKey"],
            "value": {
                "format": "json"
            },
            "kafka": {
                "topic": "topic",
                "key.format":  "json",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_upsert_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, "CREATE TABLE `name` (`field1` field1,`field2` field2,"\
            " PRIMARY KEY (primaryKey) NOT ENFORCED) WITH "\
            "('connector' = 'upsert-kafka','value.format' = 'json', 'topic' = 'topic',"\
            " 'key.format' = 'json',"\
            "'properties.bootstrap.servers' = 'bootstrap.servers');")

    def test_create_upsert_ddl_from_beamsqltable_fail(self):
        """
        test create_upsert_ddl_from_beamsqltable
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "name"
        beamsqltable.metadata.namespace = "namespace"
        beamsqltable.spec = {
            "connector": "upsert-kafka",
            "name": "name",
            "fields": [
                {"field1": "field1"},
                {"field2": "field2"}
            ],
            "value": {
                "format": "json"
            },
            "kafka": {
                "topic": "topic",
                "key.format":  "json",
                "properties": {
                    "bootstrap.servers": "bootstrap.servers"
                }
            }
        }

        result = target.create_upsert_kafka_ddl(beamsqltable, Logger())
        self.assertEqual(result, None)

    def test_create_create_view(self):
        """
        test create_view
        """
        beamsqlview = Bunch()
        beamsqlview.metadata = Bunch()
        beamsqlview.metadata.name = "name"
        beamsqlview.metadata.namespace = "namespace"
        beamsqlview.spec = {
            "name": "name",
            "sqlstatement": "sqlstatement"
        }

        result = target.create_view(beamsqlview)
        self.assertEqual(result, "CREATE VIEW `name` AS sqlstatement;")

class TestCreateCdcDdl(TestCase):
    """
    tests for create_cdc_ddl
    """
    def test_create_cdc_ddl_success(self):
        """
        test successful cdc ddl creation
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "cdc_table"
        beamsqltable.metadata.namespace = "default"
        beamsqltable.spec = {
            "name": "cdc_table",
            "fields": [
                {"field1": "STRING"},
                {"field2": "INT"}
            ],
            "cdc": {
                "hostname": "localhost",
                "port": "5432"
            }
        }
        result = target.create_cdc_ddl(beamsqltable, "postgres-cdc", Logger())
        self.assertEqual(result, "CREATE TABLE `cdc_table` (`field1` STRING,`field2` INT) WITH ('connector' = 'postgres-cdc', 'hostname' = 'localhost', 'port' = '5432');")

    def test_create_cdc_ddl_no_name(self):
        """
        test cdc ddl creation with no name in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "cdc_table"
        beamsqltable.metadata.namespace = "default"
        beamsqltable.spec = {
            "fields": [
                {"field1": "STRING"},
                {"field2": "INT"}
            ],
            "cdc": {
                "hostname": "localhost",
                "port": "5432"
            }
        }
        result = target.create_cdc_ddl(beamsqltable, "mysql-cdc", Logger())
        self.assertEqual(result, "CREATE TABLE `cdc_table` (`field1` STRING,`field2` INT) WITH ('connector' = 'mysql-cdc', 'hostname' = 'localhost', 'port' = '5432');")
        self.assertTrue(GLOBAL_MESSAGE.startswith("BeamsqlTable default/cdc_table has no defined name in spec:"))

    def test_create_cdc_ddl_no_cdc(self):
        """
        test cdc ddl creation with no cdc in spec
        """
        global GLOBAL_MESSAGE
        GLOBAL_MESSAGE = ""
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "cdc_table"
        beamsqltable.metadata.namespace = "default"
        beamsqltable.spec = {
            "name": "cdc_table",
            "fields": [
                {"field1": "STRING"},
                {"field2": "INT"}
            ]
            # no "cdc" key
        }
        result = target.create_cdc_ddl(beamsqltable, "postgres-cdc", Logger())
        self.assertEqual(result, None)
        self.assertTrue(GLOBAL_MESSAGE.startswith("Beamsqltable cdc_table has no cdc connector descriptor."))

    def test_create_cdc_ddl_watermark_field(self):
        """
        test cdc ddl creation with watermark field
        """
        beamsqltable = Bunch()
        beamsqltable.metadata = Bunch()
        beamsqltable.metadata.name = "cdc_table"
        beamsqltable.metadata.namespace = "default"
        beamsqltable.spec = {
            "name": "cdc_table",
            "fields": [
                {"watermark": "FOR TABLE"},
                {"field2": "INT"}
            ],
            "cdc": {
                "hostname": "localhost"
            }
        }
        result = target.create_cdc_ddl(beamsqltable, "postgres-cdc", Logger())
        self.assertIn("watermark FOR TABLE", result)
        self.assertIn("`field2` INT", result)

if __name__ == '__main__':
    unittest.main()
