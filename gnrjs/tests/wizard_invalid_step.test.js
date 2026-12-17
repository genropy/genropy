const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

function createForm() {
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
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_src.js', 'genro_frm.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    const groupletJs = path.join(__dirname, '../../resources/common/gnrcomponents/grouplet/grouplet.js');
    vm.runInContext(readFileSync(groupletJs, 'utf8'), context, {filename: 'grouplet.js'});
    context._T = str => str.replace(/^!!/, '');
    const Bag = context.gnr.GnrBag;
    const data = new Bag();
    const record = new Bag({sigla: null});
    data.setItem('outer.record', record, {_pkey: 'LOM'});
    data.setItem('outer.controller', new Bag());
    data.setBackRef();
    context.genro._data = data;
    context.genro.getDataNode = p => data.getNode(p);
    const src = Object.create(context.gnr.GnrSrcHandler.prototype);
    src._main = new context.gnr.GnrDomSource();
    context.genro.src = src;
    context.genro.wdg = {getHandler: () => null};
    const formNode = Object.create(context.gnr.GnrDomSourceNode.prototype);
    formNode.absDatapath = value => value[0] === '.' ? 'outer' + value : value;
    const form = Object.create(context.gnr.GnrFrmHandler.prototype);
    Object.assign(form, {
        sourceNode: formNode,
        formDatapath: 'outer.record',
        controllerPath: 'outer.controller',
        pkeyPath: 'outer.pkey',
        gridEditors: {},
        _register: {},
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
    src._main._('div', 'body', {tag: 'div'});
    const body = src._main.getNode('body').getValue();
    body._('dbselect', 'sigla', {tag: 'dbselect', value: '^.record.sigla'});
    const focused = [];
    const scrolled = [];
    const addField = (name, label, visible, widgetAttrs = {}) => {
        body._('textbox', name, {tag: 'textbox', value: '^.record.' + name});
        const field = body.getNode(name);
        const domNode = {offsetParent: visible ? {} : null, scrollIntoView: () => scrolled.push(name)};
        Object.assign(field, {
            form,
            absDatapath: () => 'outer.record.' + name,
            getElementLabel: () => label,
            isLostNode: () => false,
            widget: Object.assign({domNode, focus: () => focused.push(name)}, widgetAttrs)
        });
        field._validations = {error: 'notnull'};
        return field;
    };
    const markInvalid = field => form.getInvalidFields().setItem(field.label, {[field.getStringId()]: field._id});
    return {context, src, form, body, Bag, addField, markInvalid, focused, scrolled};
}

test('the first invalid field shown on screen gets the focus, a hidden one is skipped', () => {
    const s = createForm();
    s.markInvalid(s.addField('ambulatorio', 'Ambulatorio', false));
    s.markInvalid(s.addField('medico', 'Medico', true));
    s.form.focusFirstInvalidField();
    assert.deepEqual(s.focused, ['medico']);
    assert.deepEqual(s.scrolled, ['medico']);
});

test('a form with only a dojo-invalid field focuses it, a form with none does nothing', () => {
    const s = createForm();
    s.form.focusFirstInvalidField();
    assert.deepEqual(s.focused, []);
    const field = s.addField('sigla', 'Sigla', true);
    s.form.dojoValidation({sourceNode: field}, false);
    s.form.focusFirstInvalidField();
    assert.deepEqual(s.focused, ['sigla']);
});

test('Next on an invalid wizard step names the missing fields and focuses the first one', () => {
    const s = createForm();
    s.markInvalid(s.addField('ambulatorio', 'Ambulatorio', false));
    s.markInvalid(s.addField('medico', 'Medico', true));
    s.form.getFormErrors = () => [];
    const published = [];
    s.context.genro.publish = (topic, kw) => published.push({topic, kw});
    s.context.genro.formById = () => s.form;
    s.context.gnr_grouplet = vm.runInContext('gnr_grouplet', s.context);
    s.context.gnr_grouplet.wizardNext(null, 'wiz');
    assert.equal(published.length, 1);
    assert.equal(published[0].topic, 'floating_message');
    assert.equal(published[0].kw.message,
        'Please complete required fields<br><b>Ambulatorio</b>: Required field<br><b>Medico</b>: Required field');
    assert.deepEqual(s.focused, ['medico']);
});

test('a disabled or read-only invalid field is skipped for the next one the user can fill', () => {
    const s = createForm();
    s.markInvalid(s.addField('ambulatorio', 'Ambulatorio', true, {disabled: true}));
    s.markInvalid(s.addField('sede', 'Sede', true, {readOnly: true}));
    s.markInvalid(s.addField('medico', 'Medico', true));
    s.form.focusFirstInvalidField();
    assert.deepEqual(s.focused, ['medico']);
});

test('an invalid field without a dijit widget is focused through its validation node', () => {
    const s = createForm();
    const field = s.addField('note', 'Note', true);
    const domNode = field.widget.domNode;
    domNode.focus = () => s.focused.push('note-dom');
    delete field.widget;
    field.externalWidget = {};
    field.domNode = domNode;
    s.markInvalid(field);
    s.form.focusFirstInvalidField();
    assert.deepEqual(s.focused, ['note-dom']);
});
