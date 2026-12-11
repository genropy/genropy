const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// joditEditor, MDEditor & co. are external widgets: no dojo widget, the editor is
// attached to the node later by setExternalWidget, once its library is loaded.

function createContext() {
    const context = {console, File: function() {}, gnr: {}, genro: {}, setTimeout, navigator: {}, window: {}, document: {}};
    context.dojo = {
        Deferred: function() {},
        eval,
        hitch: (object, method) => (typeof method === 'string' ? object[method] : method).bind(object),
        forEach: (items, callback) => Array.prototype.forEach.call(items || [], callback),
        some: (items, callback) => Array.prototype.some.call(items || [], callback),
        connect() {},
        toJson: JSON.stringify,
        isIE: 0,
        require() {},
        provide() {},
        declare(name, bases, members) {
            const base = Array.isArray(bases) ? bases[0] : bases;
            function Declared(...args) {
                if (base) base.apply(this, args);
                if (Object.hasOwn(members, 'constructor')) members.constructor.apply(this, args);
            }
            Declared.prototype = Object.assign(Object.create(base && base.prototype ? base.prototype : Object.prototype), members);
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
    context.dijit = {form: {ValidationTextBox: function() {}}, hideTooltip() {}};
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_frm.js', 'genro_widgets.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    context._T = str => str.replace(/^!!/, '');
    return context;
}

function fakeDomNode() {
    return {
        classes: new Set(),
        attrs: {},
        setAttribute(k, v) { this.attrs[k] = v; },
        removeAttribute(k) { delete this.attrs[k]; },
        addEventListener() {}
    };
}

function createForm(validations, html) {
    const context = createContext();
    const Bag = context.gnr.GnrBag;
    const data = new Bag();
    data.setItem('outer.record', new Bag({body: html === undefined ? null : html}), {_pkey: 'LOM'});
    data.setItem('outer.controller', new Bag());
    data.setItem('outer.pkey', 'LOM');
    data.setBackRef();
    context.genro._data = data;
    context.genro.getDataNode = p => data.getNode(p);
    context.genro.getData = p => data.getItem(p);
    context.genro.dom = {
        setClass: (node, cls, on) => node && node.classes && (on ? node.classes.add(cls) : node.classes.delete(cls)),
        addClass: (node, cls) => node && node.classes && node.classes.add(cls),
        removeClass: (node, cls) => node && node.classes && node.classes.delete(cls)
    };
    context.genro.wdg = {getHandler: () => null};
    const main = new context.gnr.GnrDomSource();
    context.genro.src = {_main: main, _index: {}, _started: true, formsToUpdate: {}, nodeBySourceNodeId: id => main.findNodeById(id)};
    context.genro.vld = new context.gnr.GnrValidator(context.genro);
    const formNode = Object.create(context.gnr.GnrDomSourceNode.prototype);
    formNode.absDatapath = value => value[0] === '.' ? 'outer' + value : value;
    formNode.getParentNode = () => ({});
    const form = Object.create(context.gnr.GnrFrmHandler.prototype);
    Object.assign(form, {
        sourceNode: formNode,
        formDatapath: 'outer.record',
        controllerPath: 'outer.controller',
        pkeyPath: 'outer.pkey',
        gridEditors: {},
        _register: {},
        autoRegisterTags: {},
        checkLastSavedTags: {},
        _status_list: [],
        allowSaveInvalid: false,
        isDisabled: () => false,
        disabledStatus: () => null,
        isProtectWrite: () => false,
        isNewRecord: () => false,
        registeredGridsStatus: () => null,
        publish: () => {},
        applyDisabledStatus: () => {}
    });
    form.resetInvalidFields();
    form.resetChanges();
    main._('div', 'body', {tag: 'div'});
    main.getNode('body').getValue()._('fakeEditor', 'body', Object.assign({tag: 'fakeEditor', value: '^.body'}, validations));
    main.setBackRef();
    const field = main.getNode('body.body');
    field.form = form;
    field.getFormHandler = () => form;
    field.getElementLabel = () => 'Body';
    field.absDatapath = p => {
        p = (p || '').replace(/^[\^=]/, '');
        return p[0] === '.' ? 'outer.record' + p : p;
    };
    field.isLostNode = () => false;
    field.domNode = fakeDomNode();
    const handler = new context.gnr.widgets.baseExternalWidget();
    // what the real dojo.declare gives: the base class method of the same name
    handler.inherited = () => ({});
    const created = handler._creating(Object.assign({value: '^.body'}, validations), field);
    const setData = v => data.setItem('outer.record.body', v);
    // a write on the bound path reaches the node through trigger_data: the editor
    // writes with the node itself as reason, any other writer with another one
    const triggerValue = (v, reason) => {
        setData(v);
        field.trigger_data('value', {evt: 'upd', value: v, reason, pathlist: ['', 'outer', 'record', 'body']});
    };
    const editorWrites = v => triggerValue(v, field);
    const datasourceWrites = v => triggerValue(v, null);
    const attachEditor = () => handler.setExternalWidget(field, {gnr_value() {}});
    return {context, form, field, handler, created, setData, editorWrites, datasourceWrites, attachEditor};
}

test('validate_* leave the dom attributes and register the node validations', () => {
    const context = createContext();
    const attributes = {value: '^.body', validate_notnull: true, validate_notnull_error: 'Write something', height: '100px'};
    const sourceNode = {setValidations() { this.validationsSet = true; }};
    const handler = new context.gnr.widgets.baseExternalWidget();
    handler.inherited = () => ({});
    handler._creating(attributes, sourceNode);
    assert.equal('validate_notnull' in attributes, false);
    assert.equal('validate_notnull_error' in attributes, false);
    assert.equal(attributes.height, '100px');
    assert.equal(sourceNode.validationsSet, true);
});

test('without validate_* an external widget gets no validations', () => {
    const s = createForm({});
    assert.equal(s.field.hasValidations(), undefined);
    s.attachEditor();
    s.editorWrites(null);
    assert.equal(s.form.isValid(), true);
    assert.equal(s.field.domNode.classes.size, 0);
});

test('an editor emptied by the user makes the field and the form invalid', () => {
    const s = createForm({validate_notnull: true}, '<p>Hello</p>');
    s.attachEditor();
    assert.equal(s.form.isValid(), true);
    s.editorWrites(null);
    assert.equal(s.field.hasValidationError(), true);
    assert.equal(s.form.isValid(), false);
    assert.equal(s.field.domNode.classes.has('dijitError'), true);
    assert.equal(s.field.domNode.attrs['data-error'], 'Required field');
});

test('writing content clears the error and unblocks the form', () => {
    const s = createForm({validate_notnull: true});
    s.attachEditor();
    assert.equal(s.form.isValid(), false);
    s.editorWrites('<p>Hello</p>');
    assert.ok(!s.field.hasValidationError());
    assert.equal(s.form.isValid(), true);
    assert.equal(s.field.domNode.classes.has('dijitError'), false);
    assert.equal('data-error' in s.field.domNode.attrs, false);
});

test('a value written on the datapath by someone else is validated too', () => {
    const s = createForm({validate_notnull: true}, '<p>Hello</p>');
    s.attachEditor();
    s.datasourceWrites(null);
    assert.equal(s.form.isValid(), false);
    s.datasourceWrites('<p>Back</p>');
    assert.equal(s.form.isValid(), true);
});

test('an empty record loaded before the editor existed is invalid once the editor is attached', () => {
    const s = createForm({validate_notnull: true});
    assert.equal(s.field.externalWidget, undefined);
    s.attachEditor();
    assert.equal(s.field.hasValidationError(), true);
    assert.equal(s.form.isValid(), false);
    assert.equal(s.field.domNode.classes.has('gnrrequired'), true);
});

test('a filled record loaded before the editor existed stays valid', () => {
    const s = createForm({validate_notnull: true}, '<p>Hello</p>');
    s.attachEditor();
    assert.ok(!s.field.hasValidationError());
    assert.equal(s.form.isValid(), true);
});

test('an editor whose value path is not in the data skips the load check', () => {
    const s = createForm({validate_notnull: true});
    s.field.attr.value = '^.missing';
    assert.doesNotThrow(() => s.attachEditor());
    assert.equal(s.form.isValid(), true);
});
