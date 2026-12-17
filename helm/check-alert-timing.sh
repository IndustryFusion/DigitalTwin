#!/bin/bash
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
# Warns when Core Services waits too short for the validation's mini-batches
# (openspec contracts/alert-forwarding). A hook of helmfile.yaml and
# helmfile-shacl.yaml, which both read the two values; the defaults in their
# arguments are the ones of values.yaml.gotmpl.
#
#   check-alert-timing.sh <mini-batch latency ms> <quiet time ms>
#
# On standard output: it is all helmfile shows of a hook, and it goes to
# helmfile's standard error, not among the rendered manifests. It never fails:
# an environment may accept some false changes for a shorter delay.
latency=$1 quiet=$2
if [[ "$latency" =~ ^[0-9]+$ && "$quiet" =~ ^[0-9]+$ ]] && [ "$quiet" -lt $(( 4 * latency )) ]; then
    echo "WARNING: alertForwarding.quietMilliseconds is ${quiet}, less than four times flink.miniBatchLatencyMilliseconds (${latency}): alerts can close and reopen in Alerta although nothing changed. Recommended: at least $(( 4 * latency ))."
fi
exit 0
