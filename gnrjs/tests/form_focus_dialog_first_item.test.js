const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// A form autofocuses its first field on a new record; dijit.Dialog focuses, 50ms after show,
// the first tabbable item it found at show: a footer button (tabindex 32767), maybe hidden
// by the load. dijit then held the field blurred and never wrote what was typed into it.
const FRM_JS = path.join(__dirname, '../gnr_d11/js/genro_frm.js');

function formFocus(context) {
    const source = readFileSync(FRM_JS, 'utf8');
    const start = source.indexOf('\n    focus:function(node){');
    assert.ok(start > 0, 'focus is defined in genro_frm.js');
    const body = source.slice(source.indexOf('function', start), source.indexOf('\n    },', start) + 6);
    vm.createContext(context);
    return vm.runInContext('(' + body + ')', context);
}

function run(dialog) {
    const focused = [];
    const dialogNode = {};
    const node = {
        focus: () => focused.push(node),
        closest: (selector) => (selector === '.dijitDialog' && dialog ? dialogNode : null),
    };
    const fn = formFocus({dijit: {byNode: (n) => (n === dialogNode ? dialog : undefined)}});
    const form = {
        isDisabled: () => false,
        sourceNode: {widget: {domNode: {}}},
        _firstField: {widget: {focusNode: node}},
    };
    fn.call(form);
    return {node, focused};
}

test('in a dialog the autofocused field becomes the item the dialog focuses', () => {
    const dialog = {_firstFocusItem: {hiddenButton: true}};
    const {node, focused} = run(dialog);
    assert.deepEqual(focused, [node]);
    assert.equal(dialog._firstFocusItem, node);
});

test('outside a dialog the field is just focused', () => {
    const {node, focused} = run(null);
    assert.deepEqual(focused, [node]);
});
