#!/bin/bash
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

set -e
export LANG=en_EN.UTF-8
OUTPUTDIR=output
TOOLDIR=$(cd ../..; echo $PWD)
KMS_CONSTRAINTS=kms-constraints
KMS_RULES=kms-rules
KMS_UDF=kms-udf
# Cases whose input is the attributes table itself, for states no model
# file can express. See sql-cases/*/attributes.sql for what and why.
SQL_CASES=sql-cases
TESTOUT=testout
SHACLOUT=shaclout
RESULT=result
testdirs_constraints=${@:-"$(ls ${KMS_CONSTRAINTS})"}
testdirs_rules=${@:-"$(ls ${KMS_RULES})"}
testdirs_udf=${@:-"$(ls ${KMS_UDF})"}
testdirs_sqlcases=${@:-"$(ls ${SQL_CASES})"}
for testdir in ${testdirs_constraints}; do
    echo ----------------------------------------
    echo Entering test ${testdir} in  ${KMS_CONSTRAINTS}
    KNOWLEDGE=knowledge.ttl
    SHACL=shacl.ttl
    CONTEXT=context.jsonld
    pushd .
    cd $KMS_CONSTRAINTS/$testdir || break
    mkdir -p $OUTPUTDIR

    python3 $TOOLDIR/create_rdf_table.py ${KNOWLEDGE}
    python3 $TOOLDIR/create_core_tables.py
    echo now executing $TOOLDIR/create_sql_checks_from_shacl.py -c ${CONTEXT} ${SHACL} ${KNOWLEDGE} 
    python3 $TOOLDIR/create_sql_checks_from_shacl.py -c ${CONTEXT} ${SHACL} ${KNOWLEDGE}
    echo Generic Setup Done, now iterating through models
    echo ------------------------------------------------
    for model in $(ls model*.jsonld); do
        MODEL=$model
        DATABASE=$OUTPUTDIR/database.db
        rm -f ${DATABASE}
        echo -n "Test with model ${MODEL} in dir ${testdir} ..."
        if [ -f ${MODEL}_model ]; then
            cp ${MODEL}_model ${OUTPUTDIR}/ngsild-models.sqlite
        else
            python3 $TOOLDIR/create_ngsild_models.py  ${SHACL} ${KNOWLEDGE} ${MODEL}
        fi
        python3 $TOOLDIR/create_ngsild_tables.py
        # Test logic
        sqlite3 ${DATABASE} < $OUTPUTDIR/rdf.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/core.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild-models.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/shacl-validation.sqlite
        echo "select resource, event, severity from alerts_bulk_view;" | sqlite3 -quote  -noheader ${DATABASE}| sort > ${OUTPUTDIR}/${MODEL}_${TESTOUT}
        diff ${OUTPUTDIR}/${MODEL}_${TESTOUT} ${MODEL}_${RESULT} || { echo "failed"; exit 1; }
        # Compare it with pyshacl results
        # pyshacl -s ${SHACL} -df json-ld ${MODEL} -e ${KNOWLEDGE} > ${OUTPUTDIR}/${MODEL}_${SHACLOUT} # disabled due to CWE-918 Reported by Snyk
        echo " ok"
    done;
    [ "$DEBUG" = "true" ] || rm -rf $OUTPUTDIR
    popd
done;

for testdir in ${testdirs_sqlcases}; do
    echo ----------------------------------------
    echo Entering sql case ${testdir} in ${SQL_CASES}
    KNOWLEDGE=knowledge.ttl
    SHACL=shacl.ttl
    CONTEXT=context.jsonld
    pushd .
    cd $SQL_CASES/$testdir || break
    mkdir -p $OUTPUTDIR
    python3 $TOOLDIR/create_rdf_table.py ${KNOWLEDGE}
    python3 $TOOLDIR/create_core_tables.py
    python3 $TOOLDIR/create_sql_checks_from_shacl.py -c ${CONTEXT} ${SHACL} ${KNOWLEDGE}
    DATABASE=$OUTPUTDIR/database.db
    rm -f ${DATABASE}
    echo -n "Test with attributes.sql in case ${testdir} ..."
    # The attributes table IS the input here -- no model file is read.
    cp attributes.sql ${OUTPUTDIR}/ngsild-models.sqlite
    python3 $TOOLDIR/create_ngsild_tables.py
    sqlite3 ${DATABASE} < $OUTPUTDIR/rdf.sqlite
    sqlite3 ${DATABASE} < $OUTPUTDIR/core.sqlite
    sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild.sqlite
    sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild-models.sqlite
    sqlite3 ${DATABASE} < $OUTPUTDIR/shacl-validation.sqlite
    # `text` is compared, not just the event. The message is the only part of
    # an alert an operator actually reads, and nothing anywhere asserted it --
    # so `Found 0 relationships instead of [[1, 1]!` shipped on a Property
    # check, with the wrong noun, a doubled bracket and a missing one, and
    # every test stayed green. A message is a product surface; pin it.
    echo "select resource, event, severity, text from alerts_bulk_view;" | sqlite3 -quote  -noheader ${DATABASE}| sort > ${OUTPUTDIR}/${TESTOUT}
    diff ${OUTPUTDIR}/${TESTOUT} expected || { echo "failed"; exit 1; }
    # What the rules write, where the case has rules: their input is the
    # attributes table as well (versions, deletes).
    if [ -f expected-rules ]; then
        echo "select entityId, name, nodeType, valueType, datasetId, \`type\`, attributeValue from attributes_insert_filter;" | sqlite3 -quote  -noheader ${DATABASE} | LC_ALL="en_US.UTF-8" sort > ${OUTPUTDIR}/${TESTOUT}-rules
        diff ${OUTPUTDIR}/${TESTOUT}-rules expected-rules || { echo "failed"; exit 1; }
    fi
    echo " ok"
    [ "$DEBUG" = "true" ] || rm -rf $OUTPUTDIR
    popd
done;

for testdir in ${testdirs_rules}; do
    echo Entering test ${testdir} in ${KMS_RULES}
    KNOWLEDGE=knowledge.ttl
    SHACL=shacl.ttl
    pushd .
    cd $KMS_RULES/$testdir || break
    mkdir -p $OUTPUTDIR
    python3 $TOOLDIR/create_rdf_table.py ${KNOWLEDGE}
    python3 $TOOLDIR/create_core_tables.py
    python3 $TOOLDIR/create_sql_checks_from_shacl.py  -c ${CONTEXT} ${SHACL} ${KNOWLEDGE}

    for model in $(ls model*.jsonld); do
        MODEL=$model
        DATABASE=$OUTPUTDIR/database.db
        rm -f ${DATABASE}
        echo -n "Test with model ${MODEL} in dir ${testdir} ..."
        python3 $TOOLDIR/create_ngsild_models.py  ${SHACL} ${KNOWLEDGE} ${MODEL}
        python3 $TOOLDIR/create_ngsild_tables.py 
        # Test logic
        sqlite3 ${DATABASE} < $OUTPUTDIR/rdf.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/core.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild-models.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/shacl-validation.sqlite
        echo "select entityId, name, nodeType, valueType, datasetId, \`type\`, attributeValue from attributes_insert_filter;" | sqlite3 -quote  -noheader ${DATABASE} | LC_ALL="en_US.UTF-8" sort > ${OUTPUTDIR}/${MODEL}_${TESTOUT}
        diff ${OUTPUTDIR}/${MODEL}_${TESTOUT} ${MODEL}_${RESULT} || { echo "failed"; exit 1; }
        echo " ok"
    done;
    [ "$DEBUG" = "true" ] || rm -rf $OUTPUTDIR
    popd
done;

for testdir in ${testdirs_udf}; do
    echo Entering test ${testdir} in ${KMS_UDF}
    KNOWLEDGE=knowledge.ttl
    SHACL=shacl.ttl
    pushd .
    cd $KMS_UDF/$testdir
    mkdir -p $OUTPUTDIR

    python3 $TOOLDIR/create_rdf_table.py ${KNOWLEDGE}
    python3 $TOOLDIR/create_core_tables.py
    python3 $TOOLDIR/create_sql_checks_from_shacl.py -c ${CONTEXT} ${SHACL} ${KNOWLEDGE}

    for model in $(ls model*.jsonld); do
        MODEL=$model
        DATABASE=$OUTPUTDIR/database.db
        rm -f ${DATABASE}
        echo -n "Test with model ${MODEL} in dir ${testdir} ..."
        python3 $TOOLDIR/create_ngsild_models.py  ${SHACL} ${KNOWLEDGE} ${MODEL}
        python3 $TOOLDIR/create_ngsild_tables.py
        # Test logic
        sqlite3 ${DATABASE} < $OUTPUTDIR/rdf.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/core.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild.sqlite
        sqlite3 ${DATABASE} < $OUTPUTDIR/ngsild-models.sqlite
        #sqlite3 ${DATABASE} < $OUTPUTDIR/shacl-validation.sqlite
        python3 ${TOOLDIR}/udf/sqlite3_insert.py ${DATABASE} ${OUTPUTDIR}/shacl-validation.sqlite
        echo "select entityId, name, nodeType, valueType, datasetId, \`type\`, attributeValue from attributes_insert_filter;" | sqlite3 -quote  -noheader ${DATABASE} | LC_ALL="en_US.UTF-8" sort > ${OUTPUTDIR}/${MODEL}_${TESTOUT}
        diff ${OUTPUTDIR}/${MODEL}_${TESTOUT} ${MODEL}_${RESULT} || { echo "failed"; exit 1; }
        echo " ok"
    done;
    [ "$DEBUG" = "true" ] || rm -rf $OUTPUTDIR
    popd
done;
