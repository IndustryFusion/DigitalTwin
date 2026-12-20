/**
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

/*
 * Finding the package in the opened folder.
 *
 * Each tree used to carry its own copy of this, looking only for the three
 * artifacts directly inside a workspace folder root. Open `semantic-model/`
 * rather than `semantic-model/kms/` and that finds nothing, so the trees
 * started empty and waited for an editor to be opened — which the Constraints
 * and Examples trees then did silently, and the Knowledge tree never did at
 * all, because it had no editor tracking.
 *
 * So: look in the folder, then one level down, and say what was looked for when
 * nothing turns up.
 */

const fs = require('fs');
const path = require('path');
const vscode = require('vscode');

const ARTIFACTS = ['shacl.ttl', 'knowledge.ttl', 'model-instance.jsonld'];

// A role may be a directory of documents instead of one file, and the loader
// reads either. Recognising only the files would leave such a package invisible
// here -- three empty trees over a package the server can read perfectly well.
const FOLDERS = {
  'shacl.ttl': ['shacl', 'shapes'],
  'knowledge.ttl': ['knowledge'],
  'model-instance.jsonld': ['main', 'model-instance', 'model']
};

// `main.jsonld` and `model-instance.jsonld` name the same role.
const FILE_ALIASES = { 'model-instance.jsonld': ['main.jsonld', 'model.jsonld'] };

function documentIn(directory) {
  if (!fs.existsSync(directory) || !fs.statSync(directory).isDirectory()) {
    return undefined;
  }
  const inside = fs.readdirSync(directory).sort()
    .filter((entry) => /\.(ttl|jsonld|json)$/.test(entry));
  return inside.length ? path.join(directory, inside[0]) : undefined;
}

function roleFile(directory, name) {
  for (const candidate of [name].concat(FILE_ALIASES[name] || [])) {
    const file = path.join(directory, candidate);
    if (fs.existsSync(file) && fs.statSync(file).isFile()) {
      return file;
    }
  }
  for (const folder of FOLDERS[name] || []) {
    const candidate = path.join(directory, folder);
    if (!fs.existsSync(candidate) || !fs.statSync(candidate).isDirectory()) {
      continue;
    }
    // Any document inside will do: the server resolves the package from any
    // file in it. `model/` may group the instance beside tests/, so look one
    // level down as well -- otherwise a grouped package looks like no package.
    const found = documentIn(candidate) ||
      documentIn(path.join(candidate, 'main')) ||
      documentIn(path.join(candidate, 'model-instance')) ||
      documentIn(path.join(candidate, 'instance'));
    if (found) {
      return found;
    }
  }
  return undefined;
}

/** True when this directory holds all three artifacts, as files or folders. */
function isPackage(directory) {
  return ARTIFACTS.every((name) => roleFile(directory, name) !== undefined);
}

function firstArtifact(directory) {
  for (const name of ARTIFACTS) {
    const found = roleFile(directory, name);
    if (found) {
      return vscode.Uri.file(found).toString();
    }
  }
  return undefined;
}

/**
 * Every package in the opened folders, down to `depth` levels.
 *
 * More than one is normal -- a repository that holds a model and a test project
 * beside it has two -- and when there is more than one, *which* one a view is
 * showing stops being obvious. So the list exists to be shown and chosen from,
 * not just to pick a winner from silently.
 */
// Directories that are never a package and are expensive to walk into. The
// role folders are here because they belong to the package above them: a
// package nested inside another one is ordinary (a scaffolded test project
// beside the model), but `kms/shacl/` is not a second package.
const SKIP = new Set(['node_modules', 'venv', '__pycache__', 'target', 'dist',
                      'out', 'build', 'tests', 'examples', 'shacl', 'shapes',
                      'knowledge', 'model', 'main', 'model-instance']);

/** The package a `default` link in this directory points to, or undefined
 *  (openspec gh-939-kms-package: semantic-model/kms/default). */
function defaultTarget(directory) {
  const link = path.join(directory, 'default');
  try {
    if (fs.lstatSync(link).isSymbolicLink()) {
      return fs.realpathSync(link);
    }
  } catch (error) {
    // no link
  }
  return undefined;
}

function realpath(directory) {
  try {
    return fs.realpathSync(directory);
  } catch (error) {
    return directory;
  }
}

function listPackages(depth = 2) {
  const found = [];
  const defaults = new Set();
  const add = (directory) => {
    const artifact = isPackage(directory) ? firstArtifact(directory) : undefined;
    // A link to a package is that package, not a second one.
    const real = realpath(directory);
    if (artifact && !found.some((entry) => entry.real === real)) {
      found.push({ directory, real, uri: artifact, name: path.basename(directory) });
      return true;
    }
    return false;
  };
  const walk = (directory, left) => {
    // Keep going after a match: a package nested inside another one is how a
    // scaffolded test project sits beside the model it is testing.
    add(directory);
    const target = defaultTarget(directory);
    if (target) {
      defaults.add(target);
    }
    if (left <= 0) {
      return;
    }
    let names = [];
    try {
      names = fs.readdirSync(directory, { withFileTypes: true })
        .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.') &&
                           !SKIP.has(entry.name))
        .map((entry) => entry.name)
        .sort();
    } catch (error) {
      return;                           // unreadable; nothing to find
    }
    for (const name of names) {
      walk(path.join(directory, name), left - 1);
    }
  };
  for (const folder of vscode.workspace.workspaceFolders || []) {
    walk(folder.uri.fsPath, depth);
  }
  for (const entry of found) {
    entry.isDefault = defaults.has(entry.real);
  }
  return found;
}


/**
 * A URI inside a package in the opened folders, or undefined.
 *
 * The URI is a file rather than the directory because that is what the server
 * resolves a package from: it walks up from a file, which is what an editor
 * hands you.
 */
function findPackageUri() {
  const folders = vscode.workspace.workspaceFolders || [];
  const roots = [];
  for (const folder of folders) {
    roots.push(folder.uri.fsPath);
  }
  // The folder itself wins over anything beneath it.
  for (const root of roots) {
    if (isPackage(root)) {
      return firstArtifact(root);
    }
  }
  for (const root of roots) {
    let names = [];
    try {
      names = fs.readdirSync(root, { withFileTypes: true })
        .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.'))
        .map((entry) => entry.name)
        .sort();
    } catch (error) {
      continue;                       // unreadable folder; nothing to find
    }
    // A directory of packages names the one to use: its `default` link.
    const target = defaultTarget(root);
    if (target && isPackage(target)) {
      return firstArtifact(target);
    }
    for (const name of names) {
      const candidate = path.join(root, name);
      if (isPackage(candidate)) {
        return firstArtifact(candidate);
      }
    }
  }
  return undefined;
}

/**
 * Is this file inside the package the tree is already showing?
 *
 * Following the active editor is how a tree reaches a package in a window
 * opened too high up. But refreshing for a file in the SAME package is pure
 * churn -- it re-validates the whole package -- and worse than wasteful:
 * firing onDidChangeTreeData makes VS Code drop its element handles, so a
 * reveal that follows resolves nothing and logs "Failed to resolve tree node".
 * Which is precisely what happened on every click, because the click opens a
 * file.
 */
function samePackage(currentUri, candidateUri) {
  if (!currentUri || !candidateUri) {
    return false;
  }
  const directory = (uri) => {
    const file = uri.startsWith('file://') ? uri.slice('file://'.length) : uri;
    return path.dirname(decodeURIComponent(file));
  };
  const here = directory(currentUri);
  const there = directory(candidateUri);
  return there === here || there.startsWith(here + path.sep);
}


/** What to tell someone whose tree is empty. */
function noPackageMessage() {
  const folders = (vscode.workspace.workspaceFolders || [])
    .map((folder) => folder.uri.fsPath)
    .join(', ');
  return (
    'No SemForge package found in ' + (folders || 'this window') +
    ' or one level below it. A package is a directory holding ' +
    ARTIFACTS.join(', ') + ' — each of which may be a directory of documents ' +
    'instead (shacl/, knowledge/, model-instance/). Open one, or run ' +
    '"SemForge: Doctor".'
  );
}

/** The package directory a URI lies in, for display. */
function packageDirectory(uri) {
  if (!uri) {
    return undefined;
  }
  const file = uri.startsWith('file://') ? uri.slice('file://'.length) : uri;
  let here = path.dirname(decodeURIComponent(file));
  // An extracted component (.semforge/components/<name>-<digest>/) belongs to
  // the package above it: opening one of its files must not move the views.
  const marker = path.sep + path.join('.semforge', 'components') + path.sep;
  const at = (here + path.sep).indexOf(marker);
  if (at >= 0) {
    here = here.slice(0, at);
  }
  for (;;) {
    if (isPackage(here)) {
      return here;
    }
    const parent = path.dirname(here);
    if (parent === here) {
      return undefined;
    }
    here = parent;
  }
}

module.exports = { ARTIFACTS, isPackage, findPackageUri, listPackages,
                   noPackageMessage, packageDirectory, samePackage };
