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
 * The knowledge, as a tree: the third ingredient beside shapes and examples.
 *
 * Entity types nest by rdfs:subClassOf; vocabulary classes list their members.
 * What makes it more than an outline of knowledge.ttl is the joins it shows --
 * which shape judges a class, how many examples instantiate it, which terms the
 * data actually uses -- and the two jumps that follow those joins: one to the
 * class in knowledge.ttl, one to the shape in shacl.ttl.
 */

const vscode = require('vscode');
const readonly = require('./readonly');

const search = require('./search');
const { noPackageMessage } = require('./locate');
const { showLocation, treeDetail, treeClick, icon, rowClicks } = require('./reveal');

class KnowledgeTreeNode {
  constructor(key, raw, packageUri) {
    this.key = key;
    this.raw = raw;
    this.packageUri = packageUri;
  }
}

/** A node's address in the tree, stable across refetches. */
function keyOf(raw, parentKey, position) {
  return `${parentKey}/${position}:${raw.kind}:${raw.iri || raw.label}`;
}

class KnowledgeTreeProvider {
  constructor(clientHolder) {
    this.clientHolder = clientHolder;
    this._onDidChangeTreeData = new vscode.EventEmitter();
    this.onDidChangeTreeData = this._onDidChangeTreeData.event;
    // Keyed by address, not by the raw object: the server sends fresh objects
    // on every fetch, and a view holding a wrapper from the previous fetch
    // cannot resolve it -- which is the "Failed to resolve tree node" that made
    // reveal() a no-op.
    this.nodes = new Map();
    this.parents = new Map();
  }

  refresh(uri) {
    if (uri) {
      this.uri = uri;
    }
    this._onDidChangeTreeData.fire();
  }

  /**
   * Point at another package, or at none.
   *
   * Separate from `refresh`, which means "ask again about the package you
   * already have" and therefore ignores a falsy uri. Nothing could clear a
   * provider, so a deleted package went on being displayed.
   */
  setPackage(uri) {
    this.uri = uri || undefined;
    // The wrappers are keyed by address within a package; carrying them across
    // means a row of the old one answering for a row of the new.
    if (this.nodes && this.nodes.clear) {
      this.nodes.clear();
    }
    if (this.parents && this.parents.clear) {
      this.parents.clear();
    }
    this._onDidChangeTreeData.fire();
  }

  wrap(raw, key) {
    const existing = this.nodes.get(key);
    if (existing) {
      existing.raw = raw;             // same row, fresher data
      existing.packageUri = this.uri;
      return existing;
    }
    const made = new KnowledgeTreeNode(key, raw, this.uri);
    this.nodes.set(key, made);
    return made;
  }

  getParent(node) {
    return this.parents.get(node.key);
  }

  /** The nearest row above `node` that has a page: an entity type, or a
   *  vocabulary class. */
  pageAbove(node) {
    for (let up = this.getParent(node); up; up = this.getParent(up)) {
      if (up.raw.role === 'entityType' ||
          (up.raw.kind === 'class' && up.raw.role === 'vocabulary')) {
        return up;
      }
    }
    return undefined;
  }

  getTreeItem(node) {
    const raw = node.raw;
    const children = raw.children || [];
    const item = new vscode.TreeItem(
      raw.label || raw.kind,
      children.length
        ? // Groups open; a class with a long member list does not, or the
          // vocabularies bury the hierarchy.
          raw.kind === 'group'
          ? vscode.TreeItemCollapsibleState.Expanded
          : vscode.TreeItemCollapsibleState.Collapsed
        : vscode.TreeItemCollapsibleState.None
    );
    item.description = raw.detail || '';
    // Spelled out, because `when: viewItem == x` matches a string and a row
    // whose contextValue drifts from package.json silently loses its icons.
    // Spelled out, because `when: viewItem == x` matches a string and a row
    // whose contextValue drifts from package.json silently loses its icons.
    if (raw.kind === 'class') {
      item.contextValue = raw.shapeAt ? 'classWithShape' : 'class';
    } else if (raw.kind === 'attribute') {
      item.contextValue = raw.shapeAt ? 'attributeWithShape' : 'attribute';
    } else if (raw.kind === 'group' && raw.label === 'Vocabulary classes') {
      item.contextValue = 'vocabularyGroup';
    } else {
      item.contextValue = raw.kind;
    }

    // One icon per kind, the same one the other trees use for it; a warning
    // colours the icon and the tooltip says what is wrong.
    const tone = raw.severity ? 'warning' : '';
    const GROUPS = { 'Entity types': 'symbol-class', 'Vocabulary classes': 'symbol-enum',
      Attributes: 'symbol-field', 'NGSI-LD vocabulary': 'symbol-enum' };
    if (raw.kind === 'group') {
      item.iconPath = icon(GROUPS[raw.label] || 'symbol-namespace', tone);
    } else if (raw.kind === 'units' || raw.kind === 'unit') {
      // qudt:Unit and its units: a vocabulary and its values, as everywhere.
      item.iconPath = icon(raw.kind === 'units' ? 'symbol-enum' : 'symbol-enum-member', tone);
    } else if (raw.kind === 'quantity') {
      item.iconPath = icon('symbol-namespace', tone);
    } else if (raw.kind === 'carrier') {
      item.iconPath = icon(raw.role === 'entityType' ? 'symbol-class' : 'symbol-field', tone);
    } else if (raw.kind === 'attribute') {
      item.iconPath = icon('symbol-field', tone);
    } else if (raw.kind === 'relation') {
      item.iconPath = icon('symbol-property', tone);
    } else if (raw.kind === 'class') {
      item.iconPath = icon(raw.role === 'vocabulary' ? 'symbol-enum' : 'symbol-class', tone);
    } else if (raw.kind === 'individual' || raw.kind === 'term') {
      item.iconPath = icon('symbol-enum-member', tone);
    } else {
      // An instance or a usage: an entity in the data.
      item.iconPath = icon('symbol-object', tone);
    }

    const lines = (raw.messages || []).slice();
    if (raw.iri) {
      lines.push(raw.iri);
    }
    if (raw.shapeName) {
      lines.push(`judged by ${raw.shapeName}`);
    }
    if (lines.length) {
      item.tooltip = lines.join('\n');
    }
    return readonly.mark(search.decorate(item, raw), raw, node.key || raw.iri || raw.label);
  }

  async getChildren(node) {
    if (node) {
      return (node.raw.children || []).filter(readonly.visible).map((child, position) => {
        const key = keyOf(child, node.key, position);
        this.parents.set(key, node);
        return this.wrap(child, key);
      });
    }
    const client = this.clientHolder.client;
    if (!client) {
      this.view.message = 'The language server is not running — run ' +
        '"SemForge: Doctor".';
      return [];
    }
    if (!this.uri) {
      this.view.message = noPackageMessage();
      return [];
    }
    let result;
    try {
      result = await client.sendRequest('semforge/knowledge', search.params({
        uri: this.uri,
        detail: treeDetail()
      }));
    } catch (error) {
      // An empty tree with no explanation is the failure mode this project
      // keeps meeting. Say what went wrong where it is visible.
      this.view.message = `SemForge: ${error.message || error}`;
      return [];
    }
    if (result.error) {
      this.view.message = `SemForge: ${result.error}`;
      return [];
    }
    this.view.message = search.message('knowledge', result);
    this.parents = new Map();
    readonly.seen(result.roots || [], this.uri);
    return (result.roots || []).filter(readonly.visible).map((raw, position) =>
      this.wrap(raw, keyOf(raw, '', position)));
  }
}

/** Open the page `selected` sits in, if any. True when one opened. */
async function openNearestPage(provider, selected) {
  const up = provider.pageAbove(selected);
  if (!up) {
    return false;
  }
  if (up.raw.role === 'entityType') {
    await vscode.commands.executeCommand('semforge.openTypePage', up, { preserveFocus: true });
  } else {
    await vscode.commands.executeCommand('semforge.openVocabularyPage', up,
      { cls: up.raw.iri, preserveFocus: true });
  }
  return true;
}

function register(context, clientHolder, session, onShape, onEntity) {
  const provider = new KnowledgeTreeProvider(clientHolder);
  const view = vscode.window.createTreeView('semforgeKnowledge', {
    treeDataProvider: provider
  });
  // What the view is: the ⓘ in its title bar (sidebar.js). The message is
  // for what is wrong, and for what is going on.
  provider.view = view;
  context.subscriptions.push(view);

  // Selecting a class moves knowledge.ttl to its declaration; selecting an
  // instance moves the .jsonld to the entity. Same rule as the other two views,
  // and as there the row also unfolds rather than toggling shut.
  context.subscriptions.push(
    rowClicks(view, provider, 'semforge.clickKnowledgeRow', async (event) => {
      const selected = event.selection && event.selection[0];
      if (!selected) {
        return;
      }
      // Both kinds of row name an entity: an instance row says this class is
      // instantiated here, a usage row says this term is given as a value
      // there. Opening the file is half of showing it; the other half is the
      // row in the examples tree, where its verdicts and its other attributes
      // are.
      //
      // This happens BEFORE the file is opened, deliberately. Opening a file
      // can refresh a tree, and a refresh makes VS Code drop its element
      // handles, so a reveal afterwards resolves nothing -- it logged "Failed
      // to resolve tree node" and looked like the click doing nothing.
      const names = selected.raw.kind === 'usage' ||
        selected.raw.kind === 'instance';
      if (names && selected.raw.entity && onEntity) {
        // The file comes along: the same id appears in a good case and a bad
        // one, and the row you clicked named one of them.
        await onEntity(selected.raw.entity, selected.raw.file);
      }
      if ((selected.raw.children || []).length) {
        try {
          await view.reveal(selected, { expand: true, select: false, focus: false });
        } catch (error) {
          // Gone after a refresh; nothing to reveal.
        }
      }
      // An entity type and its attributes have a page; vocabulary, relations
      // and the data rows above still open where they are written.
      const raw = selected.raw;
      const page = raw.role === 'entityType' ||
        (raw.kind === 'attribute' && raw.entityType);
      // A vocabulary class and its values open the vocabulary page, the
      // value marked on it.
      const holder = raw.kind === 'individual' ? provider.getParent(selected) : undefined;
      const vocabulary = (raw.kind === 'class' && raw.role === 'vocabulary') ||
        (holder && holder.raw.kind === 'class' && holder.raw.role === 'vocabulary');
      if (raw.kind === 'units' && treeClick() === 'page') {
        // The units have no page: the search is where one is found.
        await vscode.commands.executeCommand('semforge.findUnit',
          { packageUri: selected.packageUri });
      } else if (page && treeClick() === 'page') {
        await vscode.commands.executeCommand('semforge.openTypePage', selected,
          { preserveFocus: true });
      } else if (vocabulary && treeClick() === 'page') {
        await vscode.commands.executeCommand('semforge.openVocabularyPage', selected, {
          cls: holder ? holder.raw.iri : raw.iri,
          focus: holder ? raw.iri : undefined,
          preserveFocus: true
        });
      } else if (treeClick() === 'page' && await openNearestPage(provider, selected)) {
        // A row with no page of its own -- a relation, a plain class -- shows
        // the page it sits in; its .ttl is the context menu's Open source.
      } else if (raw.definedAt) {
        await showLocation(raw.definedAt, false);
      }
    })
  );

  // Which package this view shows is decided ONCE, for all three views, by the
  // session in packages.js -- including following the active editor. Each view
  // used to decide for itself, with a different rule in the knowledge view, so
  // the three could be showing three different packages with nothing on screen
  // naming any of them.
  provider.refresh(session.uri);
  context.subscriptions.push(
    session.onDidChange((uri) => provider.setPackage(uri)),
    vscode.workspace.onDidSaveTextDocument(() => provider.refresh())
  );

  context.subscriptions.push(
    vscode.commands.registerCommand('semforge.refreshKnowledge', () =>
      provider.refresh()
    ),

    vscode.commands.registerCommand('semforge.showShapeForClass', async (node) => {
      const raw = node && node.raw;
      if (!raw) {
        return;
      }
      if (raw.shapeAt) {
        await showLocation(raw.shapeAt, true);
        if (onShape) {
          onShape(raw.shape);
        }
        return;
      }
      // No shape of its own. Saying which ancestor checks it is more useful
      // than an empty jump -- and the detail already says whether anything
      // does.
      vscode.window.showInformationMessage(
        `SemForge: no shape targets ${raw.label} directly. ` +
          (raw.detail && raw.detail.includes('inherited')
            ? 'It is checked by a shape further up the hierarchy.'
            : 'Nothing checks it.')
      );
    })
  );

  return provider;
}

module.exports = { register, KnowledgeTreeProvider };
