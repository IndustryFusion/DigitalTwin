/*
* Copyright (c) 2026 IndustryFusion Foundation
*
* Licensed under the Apache License, Version 2.0 (the "License");
* you may not use this file except in compliance with the License.
* You may obtain a copy of the License at
*
*    http://www.apache.org/licenses/LICENSE-2.0
*
* Unless required by applicable law or agreed to in writing, software
* distributed under the License is distributed on an "AS IS" BASIS,
* WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
* See the License for the specific language governing permissions and
* limitations under the License.
*/

'use strict';

// Which Python runs the language server (#1564): the setting, an SDK venv
// upwards from the opened folder, a `semforge` on the PATH (uv tool install,
// pipx), python3 -- in this order. Real files in a throwaway directory.

const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');

const { resolvePython, scriptPython } = require('../../src/interpreter');

function scratch() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'semforge-interpreter-'));
}

function file(target, text, mode = 0o755) {
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, text, { mode });
  return target;
}

// A tool installation as uv writes it: <tools>/semforge/bin/python, and a
// script on the PATH whose shebang names it.
function installed(root, shebang) {
  const python = file(path.join(root, 'tools', 'semforge', 'bin', 'python'), '');
  const bin = path.join(root, 'bin');
  file(path.join(bin, 'semforge'), (shebang || `#!${python}`) + '\nimport sys\n');
  return { python, bin };
}

test('a semforge on the PATH: the Python its script starts', () => {
  const root = scratch();
  const { python, bin } = installed(root);
  const found = resolvePython(path.join(root, 'work'), undefined, { PATH: bin }, path.join(root, 'home'));
  assert.strictEqual(found.python, python);
  assert.strictEqual(found.source, `semforge on the PATH (${path.join(bin, 'semforge')})`);
});

test('the setting comes first, then an SDK venv next to the package, then the PATH', () => {
  const root = scratch();
  const { bin } = installed(root);
  const venv = file(path.join(root, 'repo', 'semantic-model', 'SemForge-SDK', 'venv', 'bin', 'python'), '');
  const opened = path.join(root, 'repo', 'semantic-model', 'kms');
  fs.mkdirSync(opened, { recursive: true });
  const home = path.join(root, 'home');
  assert.deepStrictEqual(resolvePython(opened, '/x/python', { PATH: bin }, home),
    { python: '/x/python', source: 'semforge.pythonPath' });
  assert.strictEqual(resolvePython(opened, undefined, { PATH: bin }, home).python, venv);
});

test('without any: python3', () => {
  const root = scratch();
  const found = resolvePython(root, undefined, { PATH: path.join(root, 'empty') }, path.join(root, 'home'));
  assert.deepStrictEqual(found, { python: 'python3', source: 'PATH (no semforge installation found)' });
});

test('~/.local/bin counts when the PATH lacks it, as for VS Code started from a menu', () => {
  const root = scratch();
  const home = path.join(root, 'home');
  const python = file(path.join(home, '.local', 'share', 'uv', 'tools', 'semforge', 'bin', 'python'), '');
  file(path.join(home, '.local', 'bin', 'semforge'), `#!${python}\n`);
  assert.strictEqual(resolvePython(root, undefined, { PATH: '/nowhere' }, home).python, python);
});

test("pip's /bin/sh script for a long path names its Python too", () => {
  const root = scratch();
  const python = file(path.join(root, 'v', 'bin', 'python'), '');
  const script = file(path.join(root, 'semforge'),
    `#!/bin/sh\n'''exec' "${python}" "$0" "$@"\n' '''\nimport sys\n`);
  assert.strictEqual(scriptPython(script), python);
});

test('a script that asks env for a python, or names one that is gone, does not count', () => {
  const root = scratch();
  assert.strictEqual(scriptPython(file(path.join(root, 'a'), '#!/usr/bin/env python3\n')), undefined);
  assert.strictEqual(scriptPython(file(path.join(root, 'b'), '#!/gone/python\n')), undefined);
  assert.strictEqual(scriptPython(file(path.join(root, 'c'), 'MZ binary')), undefined);
  assert.strictEqual(scriptPython(path.join(root, 'missing')), undefined);
  const { bin } = installed(path.join(root, 'env'), '#!/usr/bin/env python3');
  assert.strictEqual(resolvePython(root, undefined, { PATH: bin }, path.join(root, 'home')).python, 'python3');
});

test('a real uv tool installation, when uv is there', { skip: !process.env.SEMFORGE_UV_TOOL_BIN && 'set SEMFORGE_UV_TOOL_BIN' }, () => {
  const bin = process.env.SEMFORGE_UV_TOOL_BIN;
  const found = resolvePython(scratch(), undefined, { PATH: bin }, scratch());
  assert.match(found.source, /^semforge on the PATH/);
  assert.ok(fs.existsSync(found.python));
});
