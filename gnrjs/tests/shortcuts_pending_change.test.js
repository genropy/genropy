const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// A widget with shortcuts re-set the expanded text on itself while its change was being
// written. That setValue fires a nested change, which writes the node first and lets the form
// mark it changed (_loadedValue); the outer write, made with the attributes read before, then
// replaced them and the pending change was never saved.
function createContext() {
    const context = {console, File: function() {}, gnr: {}, genro: {}};
    context.dojo = {
        Deferred: function() {},
        eval,
        hitch: (object, method) => (typeof method === 'string' ? object[method] : method).bind(object),
        forEach: (items, callback) => Array.prototype.forEach.call(items || [], callback),
        some: (items, callback) => Array.prototype.some.call(items || [], callback),
        toJson: JSON.stringify,
        isIE: 0,
        declare(name, base, members) {
            function Declared(...args) {
                if (base) base.apply(this, args);
                if (Object.hasOwn(members, 'constructor')) members.constructor.apply(this, args);
            }
            // genro_widgets.js extends dijit classes this harness does not load
            Declared.prototype = Object.assign(Object.create(base && base.prototype ? base.prototype : Object.prototype), members);
            Declared.prototype.constructor = Declared;
            const names = name.split('.');
            let namespace = context;
            for (const part of names.slice(0, -1)) namespace = namespace[part] ||= {};
            namespace[names.at(-1)] = Declared;
            return Declared;
        }
    };
    context.dijit = {form: {ValidationTextBox: function() {}, CheckBox: function() {}}};
    vm.createContext(context);
    const sourceDir = process.env.GNR_JS_SOURCE || path.join(__dirname, '../gnr_d11/js');
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_widgets.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    const data = new context.gnr.GnrBag();
    data.setBackRef();
    context.genro._data = data;
    context.genro.getDataNode = (p, autocreate) => data.getNode(p, false, autocreate);
    context.genro.getData = p => data.getItem(p);
    context.genro.setInStorage = () => {};
    const main = new context.gnr.GnrDomSource();
    context.genro.src = {_main: main, _index: {}, _started: true, formsToUpdate: {}};
    context.genro.wdg = {getHandler: () => null};
    return {context, data, main};
}

// the textarea writes from its own dom onchange, so dijit still holds the previous value and
// any setValue from inside the change fires onChange again, synchronously
function typeInTextarea(typed) {
    const s = createContext();
    s.data.setItem('record.notes', 'Original notes');
    // the form's change tracking: the first real change keeps the loaded value on the node
    s.data.subscribe('form', {upd: kw => {
        if (kw.oldvalue !== kw.value && !('_loadedValue' in kw.node.attr)) {
            kw.node.attr._loadedValue = kw.oldvalue;
        }
    }});
    s.main._('SimpleTextarea', 'notes', {tag: 'SimpleTextarea', value: '^record.notes'});
    const sourceNode = s.main.getNode('notes');
    sourceNode.publish = () => {};
    sourceNode._shortcutsDict = {hw: 'hello world'};
    const handler = new s.context.gnr.widgets.SimpleTextarea();
    const widget = {
        domNode: {},
        sourceNode,
        lastReported: 'Original notes',
        setValues: [],
        setValue(value) {
            this.setValues.push(value);
            if (value !== this.lastReported) {
                this.lastReported = value;
                handler.onChanged(this);
            }
        },
        getValue() { return this.value; }
    };
    sourceNode.widget = widget;
    widget.value = typed;
    handler.onChanged(widget);
    return {node: s.data.getNode('record.notes'), widget};
}

test('plain text typed in a field with shortcuts stays a pending change', () => {
    const {node, widget} = typeInTextarea('Original notes plain edit');
    assert.equal(node.getValue(), 'Original notes plain edit');
    assert.equal(node.attr._loadedValue, 'Original notes');
    assert.deepEqual(widget.setValues, []);
});

test('an expanded shortcut stays a pending change and reaches the widget', () => {
    const {node, widget} = typeInTextarea('Original notes hw');
    assert.equal(node.getValue(), 'Original notes hello world');
    assert.equal(node.attr._loadedValue, 'Original notes');
    assert.deepEqual(widget.setValues, ['Original notes hello world']);
});
