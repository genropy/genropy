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
        connect() {},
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

// A grid publishing selectedId to the real datastore, with the updatedSelectedRow subscription that
// created_common registers. events holds what reaches the datastore node: value is what a ^grid.selectedId
// listener sees, attr what a ^grid.selectedId?name listener sees
function createGrid(codes = ['A', 'B', 'C', 'D'], attr = {selectedId: 'grid.selectedId'}) {
    const {gnr, genro} = createContext();
    genro._data = new gnr.GnrBag();
    genro._data.setBackRef();
    genro.nodeById = () => null;
    const events = [];
    genro._data.subscribe('test', {any: kw => {
        if (kw.node.label != 'selectedId') return;
        events.push({id: kw.node._value, value: kw.evt == 'ins' || !!kw.updvalue, attr: !!kw.updattr,
                     changedAttr: kw.changedAttr});
    }});
    const rows = codes.map((code, i) => ({_pkey: code, name: `name_${i}`}));
    let selected = [];
    let lastClicked = -1;
    const grid = {};
    const proto = gnr.widgets.DojoGrid.prototype;
    for (const k in proto) {
        if (k.startsWith('mixin_')) grid[k.slice(6)] = proto[k];
    }
    const subscriptions = {};
    const sourceNode = Object.assign(Object.create(gnr.GnrDomSourceNode.prototype),
        {attr: {nodeId: 'g', gridplugins: false, ...attr}});
    Object.assign(sourceNode, {
        widget: grid,
        publish: topic => subscriptions[topic]?.call(sourceNode),
        subscribe: (topic, handler) => { subscriptions[topic] = handler; },
        registerSubscription() {},
        setRelativeData() {},
        getRelativeData: path => (path ? undefined : new gnr.GnrBag()),
        getValue() {}
    });
    Object.assign(grid, {
        sourceNode,
        domNode: {addEventListener() {}},
        updateRowCount() {},
        model: {getRow: idx => rows[idx], store: {_identifier: '_pkey'}},
        selection: {
            get selectedIndex() { return lastClicked; },
            getSelected: () => selected.slice(),
            getFirstSelected: () => (selected.length ? Math.min(...selected) : -1)
        }
    });
    proto.created_common.call(proto, grid, {}, sourceNode);
    // IncludedView and NewIncludedView: onSelectionChanged publishes the first selected row
    const select = (...idxs) => {
        selected = idxs;
        lastClicked = idxs.at(-1);
        grid._gnrUpdateSelect(grid.selection.getFirstSelected());
    };
    // DojoGrid, VirtualGrid, VirtualStaticGrid: onSelected publishes the row just added
    const clickAdd = idx => {
        selected = [...selected, idx];
        lastClicked = idx;
        grid._gnrUpdateSelect(idx);
    };
    const deselectSilently = idx => {
        selected = selected.filter(i => i != idx);
        lastClicked = selected.at(-1) ?? -1;
    };
    const valueTriggers = () => events.filter(e => e.value).map(e => e.id);
    const attrTriggers = () => events.filter(e => e.attr);
    return {grid, rows, select, clickAdd, deselectSilently, events, valueTriggers, attrTriggers,
            republish: () => sourceNode.publish('updatedSelectedRow'),
            setRowName: (idx, name) => { rows[idx] = {...rows[idx], name}; },
            selectedId: () => genro._data.getItem('grid.selectedId')};
}

test('selecting a row fires selectedId', () => {
    const g = createGrid();
    g.select(0);
    assert.deepEqual(g.valueTriggers(), ['A']);
});

test('adding a row to the selection fires selectedId although the first row does not change', () => {
    const g = createGrid();
    g.select(0);
    g.select(0, 1);
    assert.equal(g.selectedId(), 'A');
    assert.deepEqual(g.valueTriggers(), ['A', 'A']);
});

test('a range extended below the first selected row fires selectedId', () => {
    const g = createGrid();
    g.select(0);
    g.select(0, 1, 2);
    assert.deepEqual(g.valueTriggers(), ['A', 'A']);
});

test('removing a row other than the first from the selection fires selectedId', () => {
    const g = createGrid();
    g.select(0, 1, 2);
    g.select(0, 2);
    assert.deepEqual(g.valueTriggers(), ['A', 'A']);
});

test('a change of the first selected row fires selectedId with the new row', () => {
    const g = createGrid();
    g.select(1);
    g.select(0, 1);
    assert.deepEqual(g.valueTriggers(), ['B', 'A']);
});

test('the same selection published again does not fire', () => {
    const g = createGrid();
    g.select(0, 1);
    g.select(0, 1);
    g.select(1, 0);
    assert.deepEqual(g.events.length, 1);
});

test('the same single row selected again does not fire', () => {
    const g = createGrid();
    g.select(2);
    g.select(2);
    assert.deepEqual(g.events.length, 1);
});

test('a forced trigger leaves the attribute listeners asleep when the row data is unchanged', () => {
    const g = createGrid();
    g.select(0);
    g.select(0, 1);
    assert.deepEqual(g.events.slice(1), [{id: 'A', value: true, attr: false, changedAttr: undefined}]);
});

test('a selection change over changed row data names the attribute and fires the value once', () => {
    const g = createGrid();
    g.select(0);
    g.setRowName(0, 'renamed');
    g.select(0, 1);
    assert.deepEqual(g.events.slice(1), [{id: 'A', value: false, attr: true, changedAttr: 'name'},
                                         {id: 'A', value: true, attr: false, changedAttr: undefined}]);
});

test('pkeys holding a comma do not hide a selection change', () => {
    const g = createGrid(['A', 'B,C', 'B', 'C']);
    g.select(0, 1);
    g.select(0, 2, 3);
    assert.deepEqual(g.valueTriggers(), ['A', 'A']);
});

test('a selected row without identity yet does not force, the selection once loaded does', () => {
    const g = createGrid(['A', undefined, 'C']);
    g.select(0);
    g.select(0, 1);
    assert.deepEqual(g.valueTriggers(), ['A']);
    g.rows[1] = {_pkey: 'B', name: 'name_1'};
    g.select(0, 1);
    assert.deepEqual(g.valueTriggers(), ['A', 'A']);
    g.select(0, 1);
    assert.deepEqual(g.valueTriggers(), ['A', 'A']);
});

for (const [label, build, expected] of [
    ['first selected row', g => { g.select(0); g.select(0, 1); }, 'A'],
    ['last clicked row', g => { g.clickAdd(0); g.clickAdd(1); }, 'B']
]) {
    test(`republishing a multi-selection keeps the ${label} and does not fire`, () => {
        const g = createGrid();
        build(g);
        const before = g.events.length;
        g.republish();
        assert.equal(g.selectedId(), expected);
        assert.equal(g.events.length, before);
    });

    test(`republishing changed row data of the ${label} notifies the attribute listeners only`, () => {
        const g = createGrid();
        build(g);
        const before = g.events.length;
        g.setRowName(g.grid.selection.getSelected().find(i => g.rows[i]._pkey == expected), 'renamed');
        g.republish();
        assert.deepEqual(g.events.slice(before), [{id: expected, value: false, attr: true, changedAttr: 'name'}]);
    });
}

// DojoGrid deselects through onDeselected, which publishes nothing: selectedId still holds the removed row
test('republishing after the published row left the selection unpublished falls back to selectedIndex', () => {
    const g = createGrid();
    g.clickAdd(0);
    g.clickAdd(1);
    g.deselectSilently(1);
    g.republish();
    assert.equal(g.selectedId(), 'A');
});

test('a grid without selectedId republishes nothing', () => {
    const g = createGrid(undefined, {});
    g.select(0, 1);
    g.republish();
    assert.equal(g.events.length, 0);
    assert.equal(g.selectedId(), null);
});
