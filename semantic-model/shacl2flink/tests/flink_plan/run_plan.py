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
"""run_plan.py <plan.sql> [--image IMAGE] [--expect-failure TEXT]

Lets Flink's sql-client (embedded, in the image of FlinkSqlGateway/Dockerfile's
stage plan) run a script of plan_sql.py, and decides from its output (#1236):
sql-client -f ends with 0 after a failed statement too, and runs nothing after
it.

Every statement prints one result: "[INFO] Execute statement succeeded." for
a function, a setting or a table, the plan ("== Abstract Syntax Tree ==") for
an EXPLAIN. The results before an "[ERROR]" therefore name the statement that
failed, from <plan.sql>.json. The check passes when every statement gave its
result and none failed.

--expect-failure turns it round, for the check of the check: it passes only
when a statement fails and the planner's message holds TEXT.
"""

import argparse
import json
import os
import re
import subprocess
import sys

ANSI = re.compile(r'\x1b\[[0-9;]*m')
RESULT = re.compile(r'\[INFO\] Execute statement succeeded\.|== Abstract Syntax Tree ==')
# The validation of the e2e KMS with 1000 subclasses, planned as one job, keeps up to 3 GB alive. The JVM's default
# heap, a quarter of the machine's memory, was 4 GB on a CI runner and ran out at times (#1467).
HEAP = '-Xmx8g'
ERROR = '[ERROR] Could not execute SQL statement. Reason:'
# what sql-client prints after the message of the statement that failed
MESSAGE_END = re.compile(r'^(Shutting down the session|Flink SQL>)', re.M)


class Verdict:
    def __init__(self, ok, report, message=None):
        self.ok = ok
        self.report = report
        self.message = message


def verdict(output, statements):
    """The verdict on sql-client's output for these statements (dicts with
    label and sql, in the order of the script)."""
    output = ANSI.sub('', output)
    error = output.find(ERROR)
    done = len(RESULT.findall(output if error < 0 else output[:error]))
    if error >= 0:
        rest = output[error + len(ERROR):]
        end = MESSAGE_END.search(rest)
        message = (rest[:end.start()] if end else rest).strip()
        if done < len(statements):
            failed = statements[done]
            what = f"{failed['label']} (statement {done + 1} of {len(statements)}):\n{failed['sql']}"
        else:
            what = 'a statement after the last one of the script'
        return Verdict(False, f'Flink could not run {what}\n\nThe planner says:\n{message}', message)
    if done != len(statements):
        return Verdict(False, f'sql-client gave {done} results for {len(statements)} statements, '
                       'and no [ERROR]:\n' + output[-3000:])
    plans = sum(1 for statement in statements if statement['sql'].startswith('EXPLAIN '))
    return Verdict(True, f'Flink planned all {plans} plans ({len(statements)} statements)')


def run(script, image):
    """sql-client's output for the script, embedded in the image."""
    script = os.path.abspath(script)
    command = ['docker', 'run', '--rm', '-e', f'JVM_ARGS={HEAP}', '-v', f'{os.path.dirname(script)}:/plan:ro', image,
               '/opt/flink/bin/sql-client.sh', '-f', f'/plan/{os.path.basename(script)}']
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode != 0 and ERROR not in result.stdout:
        raise SystemExit(f'{" ".join(command)} ended with {result.returncode}:\n{result.stdout[-3000:]}')
    return result.stdout


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('script')
    parser.add_argument('--image', default=os.environ.get('FLINK_PLAN_IMAGE', 'iff-flink-plan'))
    parser.add_argument('--expect-failure', metavar='TEXT')
    args = parser.parse_args(argv)
    with open(args.script + '.json') as handle:
        statements = json.load(handle)
    result = verdict(run(args.script, args.image), statements)
    if args.expect_failure is not None:
        if not result.ok and args.expect_failure in (result.message or ''):
            print(f'{args.script}: fails as expected ({args.expect_failure})')
            return 0
        print(f'{args.script}: expected a failure with "{args.expect_failure}", got:\n{result.report}')
        return 1
    print(f'{args.script}: {result.report}')
    return 0 if result.ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
