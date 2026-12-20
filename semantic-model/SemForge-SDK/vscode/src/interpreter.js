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

// Which Python runs the language server (#1564). Without VS Code, so that it
// can be tested on its own. In this order:
//   1. the setting semforge.pythonPath;
//   2. an SDK venv found upwards from the opened folder (the development case);
//   3. a `semforge` on the PATH, as `uv tool install` or `pipx install` put it
//      there: the Python its script starts (the global installation);
//   4. python3.

const fs = require('fs');
const os = require('os');
const path = require('path');

// The page that says how to install SemForge.
const INSTALL_DOCS = 'https://github.com/IndustryFusion/DigitalTwin/blob/main/' +
  'semantic-model/SemForge-SDK/docs/installation.md';

// Where an SDK venv sits relative to some ancestor directory.
const VENV_PATHS = [
  ['venv', 'bin', 'python'],
  ['venv', 'Scripts', 'python.exe'],
  ['SemForge-SDK', 'venv', 'bin', 'python'],
  ['SemForge-SDK', 'venv', 'Scripts', 'python.exe'],
  ['semantic-model', 'SemForge-SDK', 'venv', 'bin', 'python'],
  ['semantic-model', 'SemForge-SDK', 'venv', 'Scripts', 'python.exe']
];

/** Every directory from `start` up to the filesystem root. */
function upwards(start) {
  const out = [];
  let here = start;
  for (;;) {
    out.push(here);
    const parent = path.dirname(here);
    if (parent === here) {
      return out;
    }
    here = parent;
  }
}

/**
 * The Python a console script starts, or undefined.
 *
 * uv and pipx write `#!/abs/path/to/python`; pip writes a `/bin/sh` script
 * that execs the Python when the path is too long for a shebang. A script that
 * asks `env` for a python names no installation, so it does not count.
 */
function scriptPython(script) {
  let head;
  try {
    const handle = fs.openSync(script, 'r');
    const buffer = Buffer.alloc(1024);
    const read = fs.readSync(handle, buffer, 0, buffer.length, 0);
    fs.closeSync(handle);
    head = buffer.toString('utf8', 0, read);
  } catch (error) {
    return undefined;
  }
  if (!head.startsWith('#!')) {
    return undefined;
  }
  const first = head.split('\n', 1)[0].slice(2).trim();
  let python;
  if (/^\/bin\/sh\b/.test(first)) {
    const exec = head.match(/exec' "([^"]+)"/);
    python = exec && exec[1];
  } else if (!/(^|\/)env\b/.test(first)) {
    python = first.split(/\s+/)[0];
  }
  return python && path.isAbsolute(python) && fs.existsSync(python) ? python : undefined;
}

/**
 * A `semforge` on the PATH and the Python it runs, or undefined. Also looks in
 * ~/.local/bin, where uv and pipx put it: VS Code started from a desktop menu
 * often has a PATH without it.
 */
function semforgeOnPath(environment, home) {
  const directories = (environment.PATH || '').split(path.delimiter).filter(Boolean);
  const local = path.join(home, '.local', 'bin');
  if (!directories.includes(local)) {
    directories.push(local);
  }
  for (const directory of directories) {
    const script = path.join(directory, 'semforge');
    if (!fs.existsSync(script) || fs.statSync(script).isDirectory()) {
      continue;
    }
    const python = scriptPython(script);
    if (python) {
      return { python, script };
    }
  }
  return undefined;
}

/**
 * Find a Python that has semforge importable: { python, source }.
 *
 * Searches UPWARD from the opened folder for an SDK venv, which is the case
 * that matters in this repository: open `kms` and the SDK is a SIBLING, not a
 * child. Looking only downwards meant that opening the package you actually
 * want to work on fell through to the system python3, which has no semforge --
 * so the server exited and the view showed nothing.
 */
function resolvePython(startDir, configured, environment = process.env, home = os.homedir()) {
  if (configured) {
    return { python: configured, source: 'semforge.pythonPath' };
  }
  if (startDir) {
    for (const dir of upwards(startDir)) {
      for (const relative of VENV_PATHS) {
        const candidate = path.join(dir, ...relative);
        if (fs.existsSync(candidate)) {
          return { python: candidate, source: 'found next to the package' };
        }
      }
    }
  }
  const installed = semforgeOnPath(environment, home);
  if (installed) {
    return { python: installed.python, source: `semforge on the PATH (${installed.script})` };
  }
  return { python: 'python3', source: 'PATH (no semforge installation found)' };
}

module.exports = { INSTALL_DOCS, resolvePython, scriptPython, semforgeOnPath, upwards };
