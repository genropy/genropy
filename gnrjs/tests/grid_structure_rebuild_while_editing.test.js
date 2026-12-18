const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

function createContext() {
    const context = {console, File: function() {}, gnr: {}, genro: {}, setTimeout, clearTimeout,
                     setInterval, clearInterval, navigator: {}, window: {}, document: {}};
    context.dojo = {
        Deferred: function() {},
        eval,
        isIE: 0,
        require() {},
        provide() {},
        hitch: (object, method) => (typeof method === 'string' ? object[method] : method).bind(object),
        forEach: (items, callback) => Array.prototype.forEach.call(items || [], callback),
        indexOf: (items, value) => Array.prototype.indexOf.call(items || [], value),
        toJson: JSON.stringify,
        declare(name, bases, members) {
            const base = Array.isArray(bases) ? bases[0] : bases;
            function Declared(...args) {
                if (base) base.apply(this, args);
                if (Object.hasOwn(members, 'constructor')) members.constructor.apply(this, args);
            }
            Declared.prototype = Object.assign(Object.create(base ? base.prototype : Object.prototype), members);
            Declared.prototype.constructor = Declared;
            const names = name.split('.');
            let namespace = context;
            for (const part of names.slice(0, -1)) namespace = namespace[part] ||= {};
            namespace[names.at(-1)] = Declared;
            return Declared;
        }
    };
    vm.createContext(context);
    const sourceDir = process.env.GNR_JS_SOURCE || path.join(__dirname, '../gnr_d11/js');
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_widgets.js',
                            'genro_components.js', 'genro_grid.js', 'genro_wdg.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    context._T = str => str;
    return context;
}

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

// a grid with a column hidden by a form value (hidden='^#FORM.record.$show_unit?=!#v'): a change
// of that value rebuilds the structure, and the rebuild destroys the cell editor of the grid
function createChangeManager({gnrediting = false} = {}) {
    const {gnr} = createContext();
    const rebuilds = [];
    const sourceNode = Object.assign(Object.create(gnr.GnrDomSourceNode.prototype), {attr: {nodeId: 'g'}});
    sourceNode.subscribe = () => {};
    sourceNode.registerSubscription = () => {};
    sourceNode.unregisterSubscription = () => {};
    sourceNode.absDatapath = p => p;
    sourceNode.getTriggerReason = (p, kw) => (p == kw.path ? 'node' : null);
    const grid = {sourceNode, gnrediting, setStructpath: () => rebuilds.push(grid.gnrediting)};
    const manager = new gnr.GridChangeManager(grid);
    manager.addDynamicCellPar({field: 'unit'}, 'hidden', 'record.$show_unit?=!#v');
    const change = () => manager.onDataChange({evt: 'upd', path: 'record.$show_unit?=!#v'});
    return {grid, rebuilds, change};
}

test('a change of a value that hides a column rebuilds the structure', async () => {
    const m = createChangeManager();
    m.change();
    await wait(30);
    assert.deepEqual(m.rebuilds, [false]);
});

test('while a cell is edited the rebuild waits for the editing to end', async () => {
    const m = createChangeManager({gnrediting: true});
    m.change();
    await wait(150);
    assert.deepEqual(m.rebuilds, []);
    m.grid.gnrediting = false;
    await wait(150);
    assert.deepEqual(m.rebuilds, [false]);
});

test('changes that come while a cell is edited rebuild the structure once', async () => {
    const m = createChangeManager({gnrediting: true});
    m.change();
    m.change();
    await wait(80);
    m.change();
    m.grid.gnrediting = false;
    await wait(150);
    assert.deepEqual(m.rebuilds, [false]);
});
