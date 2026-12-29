const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

function createContext() {
    const pending = new Set();
    const trackedSetTimeout = (callback, delay, ...args) => {
        const handle = setTimeout(() => {
            pending.delete(handle);
            callback(...args);
        }, delay);
        pending.add(handle);
        return handle;
    };
    const trackedClearTimeout = handle => {
        pending.delete(handle);
        clearTimeout(handle);
    };
    // resolves once the timeouts of the sources have run, including the ones they chain
    const settled = async () => {
        for (let round = 0; pending.size; round++) {
            if (round == 1000) throw new Error(`${pending.size} timeouts still pending`);
            await new Promise(resolve => setTimeout(resolve, 1));
        }
    };
    const context = {console, File: function() {}, gnr: {}, genro: {}, setTimeout: trackedSetTimeout,
                     clearTimeout: trackedClearTimeout, setInterval, clearInterval,
                     navigator: {}, window: {}, document: {}};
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
    return {gnr: context.gnr, genro: context.genro, settled};
}

// A NewIncludedView over a real store; the store bag 'del' triggers reach the grid as its ^storepath does.
// db: a Selection store (th grids, liveUpdate); bag: a ValuesBagRows store edited by a GridEditor (bagGrid).
function createGrid({kind = 'db', codes = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'], selected = 'C',
                     attr = {}, autoSelect, autoInsert, excluded} = {}) {
    const {gnr, genro, settled} = createContext();
    const serverCalls = [];
    Object.assign(genro, {
        compareDict: {'==': (a, b) => a == b},
        dom: {addClass() {}, removeClass() {}, setClass() {}},
        userInfoCb: [],
        serverCall: (method, kw) => serverCalls.push({method, kw}),
        lockScreen() {},
        callAfter() {},
        getFrameNode() {},
        time36Id: (n => () => `id${n++}`)(0)
    });
    const makeRows = list => {
        const rows = new gnr.GnrBag();
        list.forEach((code, i) => {
            if (kind == 'db') {
                rows.setItem(`r_${i}`, null, {_pkey: code});
            } else {
                const value = new gnr.GnrBag();
                value.setItem('name', code);
                rows.setItem(`r_${i}`, value, code ? {_pkey: code} : {});
            }
        });
        return rows;
    };
    const data = new gnr.GnrBag();
    const rows = makeRows(codes);
    data.setItem('grid.store', rows);
    data.setBackRef();
    const storeNode = {
        attr: {nodeId: 'g_store', table: 'test.item'},
        getAttributeFromDatasource() {},
        getRelativeData: p => data.getItem(p),
        setRelativeData: (p, v) => data.setItem(p, v)
    };
    const storeClass = kind == 'db' ? gnr.stores.Selection : gnr.stores.ValuesBagRows;
    const store = Object.assign(Object.create(storeClass.prototype),
        {storeNode, storepath: 'grid.store', identifier: '_pkey', _filtered: null, askToDelete: false});
    const selection = {index: -1};
    const grid = {};
    const proto = gnr.widgets.NewIncludedView.prototype;
    for (const k in proto) {
        if (k.startsWith('mixin_')) grid[k.slice(6)] = proto[k];
    }
    const sourceNode = Object.assign(Object.create(gnr.GnrDomSourceNode.prototype),
        {attr: {nodeId: 'g', storepath: 'grid.store', masterColumn: 'name', ...attr}});
    sourceNode.publish = () => {};
    sourceNode.setRelativeData = () => {};
    Object.assign(grid, {
        gnr: proto,
        _collectionStore: store,
        _identifier: '_pkey',
        datamode: kind == 'db' ? 'attr' : 'bag',
        cellmap: {},
        domNode: {focus() {}},
        scroller: {firstVisibleRow: 0},
        autoSelect,
        autoInsert,
        selection: {
            get selectedIndex() { return selection.index; },
            select(idx) { selection.index = idx; },
            addToSelection(idx) { selection.index = idx; },
            unselectAll() { selection.index = -1; },
            getSelected: () => (selection.index >= 0 ? [selection.index] : [])
        },
        sourceNode,
        updateRowCount() {
            if (this.invalidFilter()) this.createFiltered();
            this.rowCount = store.len(true);
        }
    });
    if (excluded) {
        Object.assign(grid, {excludeListCb: () => excluded, excludeCol: '_pkey', filteringMode: 'exclude'});
        grid.createFiltered();
    }
    if (kind == 'bag') {
        grid.gridEditor = Object.assign(Object.create(gnr.GridEditor.prototype),
            {grid, status: {}, deletedRows: new gnr.GnrBag(), _status_list: []});
    }
    store._linkedGrids = [grid];
    rows.subscribe('grid', {del: kw => grid.setStorepath(null, kw)});
    grid.updateRowCount();
    if (selected !== null) {
        grid.selection.select(grid.indexByRowAttr('_pkey', selected));
    }
    return {
        grid, store, rows, serverCalls, settled, makeRows, genro,
        selected: () => (selection.index >= 0 ? grid.rowIdByIndex(selection.index) : null),
        // a db event: the rows of delKeys are deleted, the rows of leftKeys no longer match the query
        dbEvent: async ({delKeys = [], leftKeys = []}) => {
            store.checkExternalChange(delKeys, leftKeys, {}, {});
            await settled();
        }
    };
}

test('the selected row leaving the query leaves no row selected', async () => {
    const g = createGrid();
    await g.dbEvent({leftKeys: ['C']});
    assert.equal(g.store.len(), 7);
    assert.equal(g.selected(), null);
});

test('the selected row deleted by another page leaves no row selected', async () => {
    const g = createGrid();
    await g.dbEvent({delKeys: ['C']});
    assert.equal(g.store.len(), 7);
    assert.equal(g.selected(), null);
});

test('with autoSelect the row taking the place of the vanished selected row gets selected', async () => {
    const g = createGrid({autoSelect: true});
    await g.dbEvent({leftKeys: ['C']});
    assert.equal(g.selected(), 'D');
});

test('a grid linked to a form selects no neighbour', async () => {
    const g = createGrid({attr: {_linkedFormId: 'f'}});
    await g.dbEvent({leftKeys: ['C']});
    assert.equal(g.selected(), null);
});

for (const autoSelect of [undefined, true]) {
    const label = autoSelect ? ' (autoSelect)' : '';
    test(`a row above the selected one leaving keeps the same row selected${label}`, async () => {
        const g = createGrid({autoSelect});
        await g.dbEvent({leftKeys: ['A']});
        assert.equal(g.selected(), 'C');
        assert.equal(g.grid.selection.selectedIndex, 1);
    });

    test(`two rows above the selected one leaving together keep the same row selected${label}`, async () => {
        const g = createGrid({autoSelect});
        await g.dbEvent({leftKeys: ['A', 'B']});
        assert.equal(g.selected(), 'C');
        assert.equal(g.grid.selection.selectedIndex, 0);
    });

    test(`a row below the selected one leaving keeps the same row selected${label}`, async () => {
        const g = createGrid({autoSelect});
        await g.dbEvent({leftKeys: ['E']});
        assert.equal(g.selected(), 'C');
        assert.equal(g.grid.selection.selectedIndex, 2);
    });
}

// B and E filtered out: the grid shows A C D F G H
test('in a filtered grid a visible row above the selected one leaving keeps the same row selected', async () => {
    const g = createGrid({excluded: ['B', 'E']});
    assert.equal(g.grid.selection.selectedIndex, 1);
    await g.dbEvent({leftKeys: ['A']});
    assert.equal(g.selected(), 'C');
    assert.equal(g.grid.selection.selectedIndex, 0);
});

test('in a filtered grid a hidden row above the selected one leaving keeps the same row selected', async () => {
    const g = createGrid({excluded: ['B', 'E']});
    await g.dbEvent({leftKeys: ['B']});
    assert.equal(g.selected(), 'C');
    assert.equal(g.grid.selection.selectedIndex, 1);
});

for (const [autoSelect, expected] of [[undefined, null], [true, 'D']]) {
    test(`in a filtered grid the selected row leaving selects ${expected || 'nothing'}${autoSelect ? ' (autoSelect)' : ''}`, async () => {
        const g = createGrid({excluded: ['B', 'E'], autoSelect});
        await g.dbEvent({leftKeys: ['C']});
        assert.equal(g.selected(), expected);
    });
}

function reload(g, codes) {
    g.grid.selectionKeeper('save');
    g.store.onLoaded(g.makeRows(codes));
    g.grid.updateRowCount();
    g.grid.restoreSelectedRows();
}

test('a reload still holding the selected row selects it by identity', () => {
    const g = createGrid();
    reload(g, ['C', 'D', 'E']);
    assert.equal(g.selected(), 'C');
    assert.equal(g.grid.selection.selectedIndex, 0);
});

for (const [autoSelect, expected] of [[undefined, null], [true, 'E']]) {
    test(`a reload without the selected row selects ${expected || 'nothing'}${autoSelect ? ' (autoSelect)' : ''}`, () => {
        const g = createGrid({autoSelect});
        reload(g, ['A', 'B', 'E', 'F']);
        assert.equal(g.selected(), expected);
    });
}

test('deleting the selected row from a db grid lands on the next row', async () => {
    const g = createGrid();
    g.grid.deleteSelectedRows();
    assert.equal(g.serverCalls[0].method, 'app.deleteDbRows');
    assert.deepEqual([...g.serverCalls[0].kw.pkeys], ['C']);
    await g.dbEvent({delKeys: ['C']});
    assert.equal(g.selected(), 'D');
});

test('deleting the selected row of a db grid with many rows lands on the next row after the reload', () => {
    const g = createGrid();
    g.grid.deleteSelectedRows();
    reload(g, ['A', 'B', 'D', 'E']);
    assert.equal(g.selected(), 'D');
});

test('deleting the selected row from a bagGrid lands on the next row', async () => {
    const g = createGrid({kind: 'bag'});
    g.grid.deleteSelectedRows();
    await g.settled();
    assert.equal(g.store.len(), 7);
    assert.equal(g.selected(), 'D');
    assert.equal(g.grid.gridEditor.deletedRows.len(), 1);
});

test('deleting the last row from a bagGrid lands on the new last row', async () => {
    const g = createGrid({kind: 'bag', selected: 'H'});
    g.grid.deleteSelectedRows();
    await g.settled();
    assert.equal(g.selected(), 'G');
});

test('a programmatic delete of a row above the selected one keeps the selection', async () => {
    const g = createGrid({kind: 'bag'});
    g.grid.gridEditor.deleteSelectedRows(['A']);
    await g.settled();
    assert.equal(g.store.len(), 7);
    assert.equal(g.selected(), 'C');
});

test('pruning the empty autoInsert row on blur keeps the selection', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', 'C', 'D', ''], selected: 'B', autoInsert: true});
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 4);
    assert.equal(g.selected(), 'B');
});

test('pruning the selected empty autoInsert row on blur selects the row before it', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', 'C', 'D', ''], selected: null, autoInsert: true});
    g.grid.selection.select(4);
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 4);
    assert.equal(g.selected(), 'D');
});

test('an autoInsert blur keeps the last row when it is filled', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', 'C', 'D'], selected: 'B', autoInsert: true});
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 4);
    assert.equal(g.selected(), 'B');
});

test('an autoInsert blur prunes a last row blank in the master column', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', ''], selected: 'A', autoInsert: true});
    g.rows.getNode('#2').getValue().setItem('note', 'only a note');
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

test('with emptyRowColumns an autoInsert blur keeps a last row filled in any of them', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', ''], selected: 'A', autoInsert: true,
                          attr: {emptyRowColumns: 'name,note'}});
    g.rows.getNode('#2').getValue().setItem('note', 'only a note');
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 3);
});

test('with emptyRowColumns an autoInsert blur prunes a last row blank in all of them', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', ''], selected: 'A', autoInsert: true,
                          attr: {emptyRowColumns: 'name,note'}});
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

function trackEditBagRow(g) {
    const calls = [];
    g.grid.editBagRow = r => calls.push(r);
    return calls;
}

test('entering an autoInsert grid with Tab starts editing the first row', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', ''], selected: null, autoInsert: true});
    const calls = trackEditBagRow(g);
    g.genro._lastKeyDown = {code: 'Tab'};
    g.grid.changedFocus(true);
    await g.settled();
    assert.deepEqual(calls, [0]);
});

test('a Tab bouncing the focus out of an autoInsert grid while editing does not restart the editing', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', ''], selected: null, autoInsert: true});
    const calls = trackEditBagRow(g);
    g.genro._lastKeyDown = {code: 'Tab'};
    g.grid.gnrediting = true;
    g.grid.changedFocus(false);
    g.grid.changedFocus(true);
    await g.settled();
    assert.deepEqual(calls, []);
    assert.equal(g.store.len(), 3);
});

test('focusing a plain autoInsert grid with filled rows adds the empty row in advance', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null, autoInsert: true});
    trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    g.genro._lastKeyDown = null;
    g.grid.changedFocus(true);
    await g.settled();
    assert.equal(g.store.len(), 3);
});

test('with plain autoInsert Tab from the last cell adds no row', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null, autoInsert: true});
    g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

test('focusing an autoInsert=tab grid with filled rows adds no row', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null, autoInsert: 'tab'});
    trackEditBagRow(g);
    g.genro._lastKeyDown = null;
    g.grid.changedFocus(true);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

test('focusing an empty autoInsert=tab grid adds the first row and edits it', async () => {
    const g = createGrid({kind: 'bag', codes: [], selected: null, autoInsert: 'tab'});
    const calls = trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    g.genro._lastKeyDown = null;
    g.grid.changedFocus(true);
    await g.settled();
    assert.equal(g.store.len(), 1);
    assert.deepEqual(calls, [0]);
});

test('with autoInsert=tab, Tab from the last cell of a filled last row adds a row and edits it', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null, autoInsert: 'tab'});
    const calls = trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.store.len(), 3);
    assert.deepEqual(calls, [2]);
});

test('with autoInsert=tab, Tab from the last cell of an empty last row adds no row', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', ''], selected: null, autoInsert: 'tab'});
    const calls = trackEditBagRow(g);
    g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.store.len(), 2);
    assert.deepEqual(calls, []);
});

test('with autoInsert=tab, Tab from the last cell of a row that is not the last adds no row', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null, autoInsert: 'tab'});
    g.grid.addRowOnTab(0);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

test('with autoInsert=tab, Tab from the last cell appends the row at the bottom even with another row selected', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', 'C'], selected: 'A', autoInsert: 'tab'});
    const calls = trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    const newNode = g.grid.addRowOnTab(2);
    await g.settled();
    assert.equal(g.store.len(), 4);
    assert.equal(g.rows.index(newNode.label), 3);
    assert.deepEqual(calls, [3]);
});

test('with autoInsert=tab, Tab from the last cell appends the row at the bottom whatever addRowMode says', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null, autoInsert: 'tab', attr: {addRowMode: '<'}});
    const calls = trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    const newNode = g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.rows.index(newNode.label), 2);
    assert.deepEqual(calls, [2]);
});

test('with autoInsert=tab on a filtered grid, Tab from an empty last visible row adds no row', async () => {
    // 'C' is filtered out: the last visible row is the empty one, the last store row is filled
    const g = createGrid({kind: 'bag', codes: ['A', '', 'C'], selected: null, autoInsert: 'tab', excluded: ['C']});
    const calls = trackEditBagRow(g);
    assert.equal(g.grid.rowCount, 2);
    g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.store.len(), 3);
    assert.deepEqual(calls, []);
});

test('with autoInsert=tab on a filtered grid, Tab from the last visible row appends the row and edits it', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B', 'C'], selected: null, autoInsert: 'tab', excluded: ['B']});
    const calls = trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    assert.equal(g.grid.rowCount, 2);
    const newNode = g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.rows.index(newNode.label), 3);
    assert.deepEqual(calls, [g.grid.absIndex(3, true)]);
});

test('without autoInsert Tab from the last cell adds no row', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null});
    g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

// the same empty-row checks on both stores: a bagGrid keeps the row values in a Bag (ValuesBagRows),
// a TableHandler grid in the node attributes, with a null node value (Selection)
function setCol(g, kind, idx, col, value) {
    const node = g.rows.getNode('#' + idx);
    if (kind == 'bag') {
        node.getValue().setItem(col, value);
    } else {
        node.attr[col] = value;
    }
}

// in a db grid the master column is a row attribute, filled for the rows with a code; a row without
// a code is one added and not saved yet (_newrecord). In a db grid (no grid editor in the fixture) new
// rows come from the real newBagRow, which marks them _newrecord; in a bagGrid a new row is a Bag
function createFilledGrid(kind, codes, opts = {}) {
    const g = createGrid({kind, codes, selected: null, ...opts});
    if (kind == 'db') {
        g.rows.getNodes().forEach(n => {
            if (n.attr._pkey) {
                n.attr.name = n.attr._pkey;
            } else {
                n.attr._newrecord = true;
            }
        });
    } else {
        g.grid.newBagRow = () => new g.rows.constructor();
    }
    return g;
}

for (const kind of ['bag', 'db']) {
    const label = kind == 'bag' ? 'bagGrid' : 'th grid';

    test(`${label}: isEmptyRow tells a filled row from an empty one`, () => {
        const g = createFilledGrid(kind, ['A', ''], {autoInsert: 'tab'});
        assert.equal(g.grid.isEmptyRow(g.rows.getNode('#0')), false);
        assert.equal(g.grid.isEmptyRow(g.rows.getNode('#1')), true);
    });

    test(`${label}: a blank string in the master column is empty`, () => {
        const g = createFilledGrid(kind, ['A', ''], {autoInsert: 'tab'});
        setCol(g, kind, 1, 'name', '');
        assert.equal(g.grid.isEmptyRow(g.rows.getNode('#1')), true);
    });

    test(`${label}: an autoInsert=tab blur keeps a filled last row`, async () => {
        const g = createFilledGrid(kind, ['A', 'B', 'C'], {autoInsert: 'tab'});
        g.grid.changedFocus(false);
        await g.settled();
        assert.equal(g.store.len(), 3);
    });

    test(`${label}: an autoInsert=tab blur removes a last row left empty`, async () => {
        const g = createFilledGrid(kind, ['A', 'B', ''], {autoInsert: 'tab'});
        g.grid.changedFocus(false);
        await g.settled();
        assert.equal(g.store.len(), 2);
    });

    test(`${label}: a blur removes a last row filled only outside the master column`, async () => {
        const g = createFilledGrid(kind, ['A', 'B', ''], {autoInsert: 'tab'});
        setCol(g, kind, 2, 'note', 'only a note');
        g.grid.changedFocus(false);
        await g.settled();
        assert.equal(g.store.len(), 2);
    });

    test(`${label}: with emptyRowColumns a blur keeps a last row filled in any of them`, async () => {
        const g = createFilledGrid(kind, ['A', 'B', ''], {autoInsert: 'tab', attr: {emptyRowColumns: 'name,note'}});
        setCol(g, kind, 2, 'note', 'only a note');
        g.grid.changedFocus(false);
        await g.settled();
        assert.equal(g.store.len(), 3);
    });

    test(`${label}: with emptyRowColumns a blur removes a last row blank in all of them`, async () => {
        const g = createFilledGrid(kind, ['A', 'B', ''], {autoInsert: 'tab', attr: {emptyRowColumns: 'name,note'}});
        g.grid.changedFocus(false);
        await g.settled();
        assert.equal(g.store.len(), 2);
    });

    test(`${label}: with plain autoInsert a blur removes the empty last row and keeps the filled ones`, async () => {
        const g = createFilledGrid(kind, ['A', 'B', ''], {autoInsert: true});
        g.grid.changedFocus(false);
        await g.settled();
        assert.equal(g.store.len(), 2);
    });

    test(`${label}: focusing an autoInsert=tab grid with filled rows adds no row`, async () => {
        const g = createFilledGrid(kind, ['A', 'B'], {autoInsert: 'tab'});
        trackEditBagRow(g);
        g.genro._lastKeyDown = null;
        g.grid.changedFocus(true);
        await g.settled();
        assert.equal(g.store.len(), 2);
    });

    test(`${label}: Tab from the last cell of a filled last row adds a row and edits it`, async () => {
        const g = createFilledGrid(kind, ['A', 'B'], {autoInsert: 'tab'});
        const calls = trackEditBagRow(g);
        g.grid.addRowOnTab(1);
        await g.settled();
        assert.equal(g.store.len(), 3);
        assert.deepEqual(calls, [2]);
    });

    test(`${label}: Tab from the last cell of an empty last row adds no row`, async () => {
        const g = createFilledGrid(kind, ['A', ''], {autoInsert: 'tab'});
        const calls = trackEditBagRow(g);
        g.grid.addRowOnTab(1);
        await g.settled();
        assert.equal(g.store.len(), 2);
        assert.deepEqual(calls, []);
    });

    test(`${label}: the row added by Tab and left empty goes away on blur`, async () => {
        const g = createFilledGrid(kind, ['A', 'B'], {autoInsert: 'tab'});
        trackEditBagRow(g);
        g.grid.addRowOnTab(1);
        await g.settled();
        assert.equal(g.store.len(), 3);
        g.grid.changedFocus(false);
        await g.settled();
        assert.equal(g.store.len(), 2);
    });
}

test('bagGrid: a row whose only filled column holds a Bag is not empty', () => {
    const g = createFilledGrid('bag', ['A', ''], {autoInsert: 'tab', attr: {emptyRowColumns: 'name,details'}});
    const details = new g.rows.constructor();
    details.setItem('size', 'XL');
    setCol(g, 'bag', 1, 'details', details);
    assert.equal(g.grid.isEmptyRow(g.rows.getNode('#1')), false);
});

// a grid with no column to check: no masterColumn and no visible editable cell
function withoutMasterColumn(g) {
    g.grid.sourceNode.attr.masterColumn = null;
    g.grid.getColumnInfo = () => new g.rows.constructor();
}

test('bagGrid: with the master column as store identifier an empty last row is removed on blur', async () => {
    const g = createFilledGrid('bag', ['A', 'B', ''], {autoInsert: 'tab'});
    g.store.identifier = 'name';
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

test('bagGrid: with no column to check a filled last row stays on blur', async () => {
    const g = createFilledGrid('bag', ['A', 'B', 'C'], {autoInsert: 'tab'});
    withoutMasterColumn(g);
    assert.equal(g.grid.isEmptyRow(g.rows.getNode('#2')), false);
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 3);
});

test('bagGrid: a path in emptyRowColumns is read through the row Bag', async () => {
    const g = createFilledGrid('bag', ['A', 'B', ''], {autoInsert: 'tab', attr: {emptyRowColumns: 'name,details.size'}});
    const details = new g.rows.constructor();
    details.setItem('size', 'XL');
    setCol(g, 'bag', 2, 'details', details);
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 3);
    g.rows.getNode('#2').getValue().setItem('details.size', null);
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 2);
});

test('th grid: with no column to check a filled new last row stays on blur', async () => {
    const g = createFilledGrid('db', ['A', 'B', ''], {autoInsert: 'tab'});
    withoutMasterColumn(g);
    setCol(g, 'db', 2, 'name', 'C');
    assert.equal(g.grid.isEmptyRow(g.rows.getNode('#2')), false);
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 3);
});

test('th grid: a saved last row with a blank master column stays on blur', async () => {
    const g = createFilledGrid('db', ['A', 'B', 'C'], {autoInsert: 'tab'});
    setCol(g, 'db', 2, 'name', null);
    assert.equal(g.grid.isEmptyRow(g.rows.getNode('#2')), true);
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 3);
});

test('th grid: with autoDelete a blur removes every empty new row and keeps a saved blank one', async () => {
    const g = createFilledGrid('db', ['A', 'B', 'C', '', ''], {autoInsert: true});
    g.grid.autoDelete = true;
    setCol(g, 'db', 1, 'name', null);
    const saved = g.rows.getNodes().slice(0, 3);
    g.grid.changedFocus(false);
    await g.settled();
    assert.deepEqual(g.rows.getNodes(), saved);
});

// a row being edited in a TableHandler grid has a Bag value holding only the grid cells:
// the check reads the attributes, and a saved row keeps its pending change
test('th grid: a saved last row with a blank master column and a pending edit stays on blur, with its edit', async () => {
    const g = createFilledGrid('db', ['A', 'B', 'C'], {autoInsert: 'tab'});
    setCol(g, 'db', 2, 'name', null);
    const node = g.rows.getNode('#2');
    const edited = new g.rows.constructor();
    edited.setItem('note', 'changed', {_loadedValue: 'old'});
    node.setValue(edited, false);
    g.grid.changedFocus(false);
    await g.settled();
    assert.equal(g.store.len(), 3);
    assert.equal(g.rows.getNode('#2'), node);
    assert.equal(node.getValue().getItem('note'), 'changed');
});

test('th grid: a row being edited is read from its attributes, not from the Bag of its grid cells', () => {
    const g = createFilledGrid('db', ['A', 'B'], {autoInsert: 'tab'});
    const edited = new g.rows.constructor();
    edited.setItem('note', 'changed');
    g.rows.getNode('#1').setValue(edited, false);
    assert.equal(g.grid.isEmptyRow(g.rows.getNode('#1')), false);
});

// a bagGrid filtered by its search box: the box is the frame's '<nodeId>_searchbox' node,
// its value is the text shown, its currentValue what its controller filters by
function filterBySearchBox(g, text) {
    const box = {value: text, currentValue: text, triggered: []};
    g.genro.nodeById = id => (id == 'g_searchbox' ? {
        attr: {nodeId: id},
        setRelativeData(p, v, attributes, fired, reason) {
            box[p.slice(1)] = v;
            if (reason !== false) box.triggered.push(p);
        }
    } : null);
    g.grid.filterColumn = 'name';
    g.grid.filterColumnType = () => 'T';
    // the text of a store row, as the cells of the name column give it
    g.grid.getRowText = index => g.rows.getNode('#' + index).getValue().getItem('name') || '';
    // as patch_updateRowCount does: a filter to rebuild is applied again with currentFilterValue
    g.grid.updateRowCount = function() {
        if (this.invalidFilter()) this.applyFilter(true, true);
        this.rowCount = g.store.len(true);
    };
    // a row added reaches the grid as the del of a row does
    g.rows.subscribe('grid', {del: kw => g.grid.setStorepath(null, kw), ins: kw => g.grid.setStorepath(null, kw)});
    g.grid.applyFilter(text, null, 'name');
    return box;
}

test('with autoInsert=tab, Tab from the last row of a grid filtered by its search box clears the search', async () => {
    const g = createGrid({kind: 'bag', codes: ['ACQUA 1', 'BAGNO', 'ACQUA 2'], selected: null, autoInsert: 'tab'});
    trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    const box = filterBySearchBox(g, 'ACQUA');
    assert.equal(g.grid.rowCount, 2);
    g.grid.addRowOnTab(1);
    await g.settled();
    assert.equal(g.grid.rowCount, 4);
    assert.equal(g.grid.currentFilterValue, null);
    assert.equal(box.value, null);
    assert.equal(box.currentValue, null);
    // the controller of currentValue is not run: it would filter again while the new row is edited
    assert.deepEqual(box.triggered, ['.value']);
});

test('the empty row added by Tab going away does not bring the search filter back', async () => {
    const g = createGrid({kind: 'bag', codes: ['ACQUA 1', 'BAGNO', 'ACQUA 2'], selected: null, autoInsert: 'tab'});
    trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    filterBySearchBox(g, 'ACQUA');
    g.grid.addRowOnTab(1);
    await g.settled();
    // the focus leaves the grid: autoInsertHandler removes the empty last row
    Object.assign(g.grid, {isFocused: false, gnrediting: false});
    g.grid.autoInsertHandler();
    g.grid.filterToRebuild(true);
    g.grid.updateRowCount('*');
    await g.settled();
    assert.equal(g.store.len(), 3);
    assert.equal(g.grid.rowCount, 3);
});

test('the + button on a grid filtered by its search box clears the search too', async () => {
    const g = createGrid({kind: 'bag', codes: ['ACQUA 1', 'BAGNO', 'ACQUA 2'], selected: null});
    const box = filterBySearchBox(g, 'ACQUA');
    g.grid.addBagRow('#id', '*', new g.rows.constructor());
    await g.settled();
    assert.equal(g.grid.currentFilterValue, null);
    assert.equal(box.value, null);
});

test('the + button on a grid filtered by its search box adds the row after the selected one', async () => {
    const g = createGrid({kind: 'bag', codes: ['BAGNO', 'ACQUA 1', 'SAPONE', 'ACQUA 2'], selected: null});
    filterBySearchBox(g, 'ACQUA');
    // the first visible row, 'ACQUA 1', is the second of the store
    g.grid.selection.select(0);
    const newNode = g.grid.addBagRow('#id', '*', new g.rows.constructor());
    await g.settled();
    assert.equal(g.rows.index(newNode.label), 2);
});

test('the + button on a grid filtered by its search box with no row selected adds the row at the bottom', async () => {
    const g = createGrid({kind: 'bag', codes: ['BAGNO', 'ACQUA 1', 'SAPONE', 'ACQUA 2'], selected: null});
    filterBySearchBox(g, 'ACQUA');
    const newNode = g.grid.addBagRow('#id', '*', new g.rows.constructor());
    await g.settled();
    assert.equal(g.rows.index(newNode.label), 4);
});

test('a row added to a grid with no search filter leaves the search box alone', async () => {
    const g = createGrid({kind: 'bag', codes: ['A', 'B'], selected: null, autoInsert: 'tab'});
    trackEditBagRow(g);
    g.grid.newBagRow = () => new g.rows.constructor();
    const box = filterBySearchBox(g, '');
    box.triggered = [];
    g.grid.addRowOnTab(1);
    await g.settled();
    assert.deepEqual(box.triggered, []);
    assert.equal(g.store.len(), 3);
});
