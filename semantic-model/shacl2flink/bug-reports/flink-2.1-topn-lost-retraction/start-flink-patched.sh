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

# Runs INSIDE the Flink container. Same as start_flink.sh, but swaps the
# stock planner for the patched one: the distribution loads the planner
# through lib/flink-table-planner-loader-*.jar, so to use a custom build the
# loader is removed and the planner jar itself is placed in lib/.
set -e
cp /data/"$JARNAME" /opt/flink/lib/
cd /opt/flink
rm -f lib/flink-table-planner-loader-*.jar
cp /data/patched-planner.jar lib/flink-table-planner_2.12-2.3.0.jar
echo "planner in lib:"; ls -l lib/ | grep -i planner
sed -i 's/numberOfTaskSlots: .*/numberOfTaskSlots: 8/' conf/config.yaml 2>/dev/null || true
./bin/start-cluster.sh
sleep 3600
