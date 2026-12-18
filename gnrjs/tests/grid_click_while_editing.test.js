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
        stopEvent(e) { e.stopped = true; },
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

// a grid editing a cell of row 1; doclick is the patched dojox click handler, which runs
// on mouseup. The blur of the editor ends the editing in a timeout (cbBlur → endEdit),
// so a quick click on another row comes while the grid is still editing
function createGrid() {
    const {gnr} = createContext();
    const clicks = [];
    const sourceNode = Object.assign(Object.create(gnr.GnrDomSourceNode.prototype), {attr: {nodeId: 'g'}});
    const grid = {
        gnrediting: true,
        currentEditedRow: 1,
        sourceNode,
        treeStore: () => null,
        onCellClick: e => clicks.push(e.rowIndex),
        onRowClick: e => clicks.push(e.rowIndex)
    };
    grid.doclick = gnr.widgets.NewIncludedView.prototype.patch_doclick;
    const click = rowIndex => {
        const e = {rowIndex, cellNode: {}, target: {classList: {contains: () => false}}};
        grid.doclick(e);
        return e;
    };
    const endEdit = () => { grid.gnrediting = false; grid.currentEditedRow = null; };
    return {grid, clicks, click, endEdit};
}

test('a click on another row while the cell editor is closing is handled once the editing is over', async () => {
    const g = createGrid();
    const e = g.click(0);
    assert.equal(e.stopped, true);
    assert.deepEqual(g.clicks, []);
    setTimeout(g.endEdit, 1);
    await wait(80);
    assert.deepEqual(g.clicks, [0]);
});

test('a click inside the row being edited is still left to the editor', async () => {
    const g = createGrid();
    const e = g.click(1);
    assert.equal(e.stopped, true);
    setTimeout(g.endEdit, 1);
    await wait(80);
    assert.deepEqual(g.clicks, []);
});

test('a click whose editing does not end soon is dropped, not replayed later', async () => {
    const g = createGrid();
    g.click(0);
    await wait(1200);
    g.endEdit();
    await wait(80);
    assert.deepEqual(g.clicks, []);
});

test('a click when the grid is not editing is handled at once', () => {
    const g = createGrid();
    g.endEdit();
    const e = g.click(2);
    assert.equal(e.stopped, undefined);
    assert.deepEqual(g.clicks, [2]);
});
