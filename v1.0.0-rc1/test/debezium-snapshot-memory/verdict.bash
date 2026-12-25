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
# The verdicts of test.sh, apart from Docker, so that test/bats-unit can check them.

# heap_mb <-Xmx value, such as 128M or 1g>: the heap in MB
heap_mb() {
  local v=${1,,}
  case "$v" in
    *g) echo $(( ${v%g} * 1024 )) ;;
    *m) echo "${v%m}" ;;
    *k) echo $(( ${v%k} / 1024 )) ;;
    *) echo $(( v / 1048576 )) ;;
  esac
}

# EXHAUSTED_PERCENT: the share of the heap that the live heap must reach for a
# snapshot that neither completes nor fails within the time to count as out of memory
EXHAUSTED_PERCENT=${EXHAUSTED_PERCENT:-90}

# defaults_reproduce <result> <peak live heap MB> <records> <rows> <heap MB>: do the
# connector defaults run out of the heap? Yes on an OutOfMemoryError, and also when
# the time runs out with the snapshot incomplete and the live heap at the limit: the
# JVM then spends its time collecting garbage, and whether it throws within the time
# is chance (#1268). Prints the reason; returns 1 when the defaults do not reproduce it.
defaults_reproduce() {
  local result=$1 peak=$2 records=$3 rows=$4 heap=$5
  if [ "$result" = OOM ]; then
    echo "reproduced: OutOfMemoryError"
    return 0
  fi
  if [ "$result" = timeout ] && [ "$records" -lt "$rows" ] && [ $(( peak * 100 )) -ge $(( heap * EXHAUSTED_PERCENT )) ]; then
    echo "reproduced: at the time limit the snapshot is incomplete ($records/$rows) and the live heap is ${peak} of ${heap} MB"
    return 0
  fi
  echo "not reproduced: result=$result, live heap ${peak} of ${heap} MB, $records/$rows records"
  return 1
}
