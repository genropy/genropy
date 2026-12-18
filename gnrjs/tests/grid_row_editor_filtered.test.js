const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

function loadRowEditor() {
    const context = {console, gnr: {}, genro: {}, setTimeout, navigator: {}, window: {}, document: {}};
    context.dojo = {
        require() {},
        provide() {},
        declare(name, bases, members) {
            function Declared() {}
            Declared.prototype = Object.assign({}, members);
            const names = name.split('.');
            let namespace = context;
            for (const part of names.slice(0, -1)) namespace = namespace[part] ||= {};
            namespace[names.at(-1)] = Declared;
            return Declared;
        }
    };
    vm.createContext(context);
    const sourceDir = process.env.GNR_JS_SOURCE || path.join(__dirname, '../gnr_d11/js');
    vm.runInContext(readFileSync(path.join(sourceDir, 'genro_wdg.js'), 'utf8'), context, {filename: 'genro_wdg.js'});
    return context.gnr.RowEditor;
}

// rows r_0, r_1, r_2 in the store; filtered lists the visible ones (null: no filter).
// A cell with an editDisabled reading #ROW records the row it is read on, as cellCurrentDatapath
// gets it: the visible row at currRenderedRowIndex, which must exist (genro.assert 'missing storenode')
function rowEditorOn(rowLabel, filtered) {
    const RowEditor = loadRowEditor();
    const labels = ['r_0', 'r_1', 'r_2'];
    const readOn = [];
    const grid = {
        storebag: () => ({index: label => labels.indexOf(label)}),
        absIndex: (idx, reverse) => (!filtered ? idx : reverse ? filtered.indexOf(idx) : filtered[idx]),
        cellmap: {descrizione: {editDisabled: '=#ROW.tipo_vendita_id?=!#v'}},
        sourceNode: {
            currentFromDatasource() {
                const storeIdx = grid.absIndex(grid.currRenderedRowIndex);
                if (storeIdx === undefined || storeIdx < 0) throw new Error('missing storenode');
                readOn.push(labels[storeIdx]);
                return true;
            }
        }
    };
    const editor = Object.assign(Object.create(RowEditor.prototype), {
        grid, rowLabel, data: {}, gridEditor: {updateStatus() {}}
    });
    return {editor, readOn};
}

test('ending the edit of a row of a filtered grid reads its #ROW values on that row', () => {
    // r_1 is filtered out: r_2 is the second visible row
    const {editor, readOn} = rowEditorOn('r_2', [0, 2]);
    editor.endEditCell({});
    assert.deepEqual(readOn, ['r_2']);
});

test('the not null check of a row of a filtered grid reads its #ROW values on that row', () => {
    // r_0 is filtered out: r_1 is the first visible row, the store index 1 would be r_2
    const {editor, readOn} = rowEditorOn('r_1', [1, 2]);
    editor.checkNotNull();
    assert.deepEqual(readOn, ['r_1']);
});

test('without a filter the #ROW values are read on the row being edited', () => {
    const {editor, readOn} = rowEditorOn('r_2', null);
    editor.endEditCell({});
    assert.deepEqual(readOn, ['r_2']);
});
