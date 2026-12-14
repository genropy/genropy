const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const root = path.join(__dirname, '../..');
const dojoDir = path.join(root, 'dojo_libs/dojo_11/dojo');
const sourceDir = process.env.GNR_JS_SOURCE || path.join(__dirname, '../gnr_d11/js');
const SEARCH_DELAY = 20;

// the real dijit ComboBoxMixin/FilteringSelect, patched by genropatches.comboBox as genro.js does at startup
function createContext() {
    const context = {console, File: function() {}, gnr: {}, genro: {}, setTimeout, clearTimeout};
    vm.createContext(context);
    const run = (dir, filename) => vm.runInContext(readFileSync(path.join(dir, filename), 'utf8'), context, {filename});
    run(path.join(dojoDir, 'dojo/_base/_loader'), 'bootstrap.js');
    const dojo = context.dojo;
    Object.assign(dojo, {_hasResource: {}, provide: name => dojo.getObject(name, true), require() {},
                         requireLocalization() {}, deprecated() {}, isIE: 0, Deferred: function() {}});
    for (const filename of ['lang.js', 'array.js', 'declare.js', 'connect.js']) run(path.join(dojoDir, 'dojo/_base'), filename);
    run(path.join(dojoDir, 'dojo/data/util'), 'filter.js');
    run(path.join(dojoDir, 'dojo'), 'string.js');
    dojo.keys = {BACKSPACE: 8, TAB: 9, ENTER: 13, ESCAPE: 27, PAGE_UP: 33, PAGE_DOWN: 34, LEFT_ARROW: 37,
                 UP_ARROW: 38, RIGHT_ARROW: 39, DOWN_ARROW: 40, DELETE: 46};
    dojo.stopEvent = evt => evt.preventDefault();
    // dojo 1.1 on a DOM node: the event name loses its 'on' prefix
    const connect = dojo.connect;
    dojo.connect = (obj, name, ...rest) => (obj instanceof EventTarget)
        ? obj.addEventListener(name.replace(/^on/, ''), dojo.hitch(...(rest.length > 1 ? rest : [null, rest[0]])))
        : connect(obj, name, ...rest);
    Object.assign(context.dijit, {form: {}, setWaiState() {}, removeWaiState() {}});
    dojo.declare('dijit._Widget', null, {attributeMap: {}});
    dojo.declare('dijit._Templated', null, {});
    for (const filename of ['_FormWidget.js', 'TextBox.js', 'ValidationTextBox.js', 'ComboBox.js']) {
        run(path.join(dojoDir, 'dijit/form'), filename);
    }
    run(sourceDir, 'genro_patch.js');
    context.genropatches.comboBox();
    run(path.join(dojoDir, 'dijit/form'), 'FilteringSelect.js');
    // genro_widgets.js extends dijit classes this harness does not load
    dojo.declare = function(name, base, members) {
        if (Array.isArray(base)) base = base[0];
        function Declared(...args) {
            if (base) base.apply(this, args);
            if (Object.hasOwn(members, 'constructor')) members.constructor.apply(this, args);
        }
        Declared.prototype = Object.assign(Object.create(base && base.prototype ? base.prototype : Object.prototype), members);
        Declared.prototype.constructor = Declared;
        return dojo.setObject(name, Declared);
    };
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_widgets.js']) {
        run(sourceDir, filename);
    }
    return context;
}

function createCombo({dojoClass = 'FilteringSelect', clipboard} = {}) {
    const context = createContext();
    const {dijit, gnr} = context;
    context.navigator = {clipboard};
    const fetches = [];
    const focusNode = new EventTarget();
    focusNode.value = '';
    const widget = Object.assign(Object.create(dijit.form[dojoClass].prototype), {
        focusNode, textbox: focusNode, query: {}, searchAttr: 'caption', queryExpr: '${0}*',
        searchDelay: SEARCH_DELAY, _popupWidget: {},
        store: {fetch: kw => fetches.push(kw.query.caption)}
    });
    const handler = gnr.widgets.BaseCombo.prototype;
    handler.connectPaste(widget);
    handler.connectInput(widget);
    const settle = () => new Promise(resolve => setTimeout(resolve, SEARCH_DELAY * 5));
    // what the browser sends for one physical key: keydown, then input with the new text
    const press = char => {
        widget._onKeyPress({keyCode: char.toUpperCase().charCodeAt(0), charCode: char.charCodeAt(0), code: 'Key' + char,
                            preventDefault() {}});
        focusNode.value += char;
        focusNode.dispatchEvent(Object.assign(new Event('input'), {isComposing: false}));
    };
    const insert = (text, isComposing = false) => {
        focusNode.value = text;
        focusNode.dispatchEvent(Object.assign(new Event('input'), {isComposing}));
    };
    return {widget, focusNode, fetches, settle, press, insert};
}

for (const dojoClass of ['FilteringSelect', 'ComboBox']) {
    test(`${dojoClass}: text inserted with no key event searches`, async () => {
        const {fetches, settle, insert} = createCombo({dojoClass});
        insert('Violenza dom');
        await settle();
        assert.deepEqual(fetches, ['Violenza dom*']);
    });

    test(`${dojoClass}: typed keys search once per burst, with the last text`, async () => {
        const {fetches, settle, press} = createCombo({dojoClass});
        for (const char of 'vio') press(char);
        await settle();
        assert.deepEqual(fetches, ['vio*']);
    });
}

test('no search while a composition is in progress', async () => {
    const {fetches, settle, insert} = createCombo();
    insert('v', true);
    insert('vi', true);
    await settle();
    assert.deepEqual(fetches, []);
    insert('vì');
    await settle();
    assert.deepEqual(fetches, ['vì*']);
});

test('a new search cancels the pending one', async () => {
    const {widget, fetches, settle} = createCombo();
    widget._startSearch('vi');
    widget._startSearch('vio');
    await settle();
    assert.deepEqual(fetches, ['vio*']);
});

test('paste still searches, once', async () => {
    const clipboard = {read: () => Promise.resolve([])};
    const {focusNode, fetches, settle, insert} = createCombo({clipboard});
    focusNode.dispatchEvent(new Event('paste'));
    insert('Milano');
    await settle();
    assert.deepEqual(fetches, ['Milano*']);
});

test('the mobile template, where input reaches _onKeyPress too, searches once', async () => {
    const {widget, focusNode, fetches, settle} = createCombo();
    focusNode.value = 'Ber';
    const evt = Object.assign(new Event('input'), {isComposing: false, preventDefault() {}});
    widget._onKeyPress(evt);
    focusNode.dispatchEvent(evt);
    await settle();
    assert.deepEqual(fetches, ['Ber*']);
});

test('a combo whose _startSearch is replaced (typing filters a tree) gets one call per burst', async () => {
    const {widget, settle, press} = createCombo();
    const keys = [];
    widget._startSearch = key => keys.push(key);
    for (const char of 'mil') press(char);
    await settle();
    assert.deepEqual(keys, ['mil']);
});
