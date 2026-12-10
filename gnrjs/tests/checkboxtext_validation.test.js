const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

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
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_frm.js', 'genro_widgets.js', 'genro_components.js']) {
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

// the inner nodes createContent asks for, by tag
function contentOf(kw) {
    const context = createContext();
    context.genro.getCounter = () => 1;
    const built = {};
    const chain = () => ({_: (tag, attrs) => { built[tag] = attrs; return chain(); }, getParentNode: () => ({attr: {}})});
    const sourceNode = Object.assign(chain(), {
        attr: {},
        gnrwdg: {setValues() {}},
        evaluateOnNode: kw => Object.assign({}, kw),
        setValidations() { this.validationsSet = true; }
    });
    context.gnr.widgets.CheckBoxText.prototype.createContent(sourceNode, Object.assign({value: '^.colors', values: 'R:Red,G:Green'}, kw));
    return {sourceNode, built};
}

function createForm(validations) {
    const context = createContext();
    const Bag = context.gnr.GnrBag;
    const data = new Bag();
    data.setItem('outer.record', new Bag({colors: null, flag: false}), {_pkey: 'LOM'});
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
    main.getNode('body').getValue()._('checkboxtext', 'colors', Object.assign({tag: 'checkboxtext', value: '^.colors'}, validations));
    main.setBackRef();
    const field = main.getNode('body.colors');
    field.form = form;
    field.getFormHandler = () => form;
    field.getElementLabel = () => 'Colors';
    field.absDatapath = p => {
        p = (p || '').replace(/^[\^=]/, '');
        return p[0] === '.' ? 'outer.record' + p : p;
    };
    field.isLostNode = () => false;
    field._value = new Bag();
    field.setValidations();
    // the gnrwdg object _beforeCreation attaches to the node
    const proto = context.gnr.widgets.CheckBoxText.prototype;
    const gnrwdg = {gnr: proto, sourceNode: field, separator: ',', valuesDict: {R: 'Red', G: 'Green'}};
    for (const k in proto) {
        if (k.startsWith('gnrwdg_')) gnrwdg[k.slice(7)] = proto[k];
    }
    const table = fakeDomNode();
    gnrwdg.tblNode = {domNode: table};
    field.gnrwdg = gnrwdg;
    const setData = (p, v) => data.setItem('outer.record.' + p, v);
    return {context, form, field, gnrwdg, table, setData};
}

test('without popup validate_* leave the table and stay on the node, which validates', () => {
    const {sourceNode, built} = contentOf({validate_notnull: true, validate_notnull_error: 'Pick one'});
    assert.equal('validate_notnull' in built.table, false);
    assert.equal('validate_notnull_error' in built.table, false);
    assert.equal(sourceNode.attr.validate_notnull, true);
    assert.equal(sourceNode.attr.validate_notnull_error, 'Pick one');
    assert.equal(sourceNode.validationsSet, true);
});

test('with popup validate_* still go to the placing textbox', () => {
    const {sourceNode, built} = contentOf({validate_notnull: true, popup: true});
    assert.equal(built.textbox.validate_notnull, true);
    assert.equal('validate_notnull' in sourceNode.attr, false);
    assert.equal(sourceNode.validationsSet, undefined);
});

test('without validate_* the node gets no validations', () => {
    const {sourceNode} = contentOf({});
    assert.equal(sourceNode.validationsSet, undefined);
});

test('an empty value with validate_notnull makes the field and the form invalid', () => {
    const s = createForm({validate_notnull: true});
    s.gnrwdg.validate(true);
    assert.equal(s.field.hasValidationError(), true);
    assert.equal(s.form.isValid(), false);
    assert.equal(s.table.classes.has('dijitError'), true);
    assert.equal(s.table.attrs['data-error'], 'Required field');
});

test('a value set from the datasource clears the error and unblocks the form', () => {
    const s = createForm({validate_notnull: true});
    s.gnrwdg.validate(true);
    assert.equal(s.form.isValid(), false);
    s.setData('colors', 'R');
    s.gnrwdg.setValue('R', {}, 'node');
    assert.ok(!s.field.hasValidationError());
    assert.equal(s.form.isValid(), true);
    assert.equal(s.table.classes.has('dijitError'), false);
    assert.equal('data-error' in s.table.attrs, false);
});

test('a bound validate_notnull is applied when its value changes', () => {
    const s = createForm({validate_notnull: '^.flag'});
    s.gnrwdg.validate(true);
    assert.equal(s.form.isValid(), true);
    s.setData('flag', true);
    s.gnrwdg.catch_validate(true, {}, 'node');
    assert.equal(s.field.hasValidationError(), true);
    assert.equal(s.form.isValid(), false);
    s.setData('flag', false);
    s.gnrwdg.catch_validate(false, {}, 'node');
    assert.equal(s.form.isValid(), true);
});

test('a gnrwdg without validations ignores validation calls', () => {
    const s = createForm({});
    delete s.field._validations;
    s.gnrwdg.validate(true);
    s.gnrwdg.catch_validate(true, {}, 'node');
    assert.equal(s.form.isValid(), true);
    assert.equal(s.table.classes.size, 0);
});

test('a dojo widget keeps its own validation dom nodes', () => {
    const s = createForm({});
    const focusNode = fakeDomNode();
    const domNode = fakeDomNode();
    s.field.widget = {focusNode, domNode};
    assert.equal(s.field._validationDomNode(true), focusNode);
    assert.equal(s.field._validationDomNode(), domNode);
    const cellNode = fakeDomNode();
    s.field.widget.cellNode = cellNode;
    assert.equal(s.field._validationDomNode(true), cellNode);
});

test('a validator that modifies the value writes it to the datapath of a gnrwdg on a datasource change', () => {
    const s = createForm({validate_case: 'upper'});
    s.setData('colors', 'r');
    assert.doesNotThrow(() => s.gnrwdg.setValue('r', {}, 'node'));
    assert.equal(s.context.genro.getData('outer.record.colors'), 'R');
    assert.ok(!s.field.hasValidationError());
});

test('a validator that modifies the value writes it to the datapath of a gnrwdg on a user check', () => {
    const s = createForm({validate_case: 'upper'});
    s.setData('colors', 'r');
    s.gnrwdg.validate(true);
    assert.equal(s.context.genro.getData('outer.record.colors'), 'R');
});

test('a dojo widget still gets the modified value through its own setValue', () => {
    const s = createForm({});
    const written = [];
    s.field.widget = {setValue: (v) => written.push(v)};
    s.field.setValidatedValue('R');
    assert.deepEqual(written, ['R']);
});
