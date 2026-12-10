const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

function createContext() {
    const connections = [];
    const context = {console, File: function() {}, gnr: {}, genro: {}, setTimeout: callback => callback()};
    context.dojo = {
        Deferred: function() {},
        eval,
        hitch: (object, method) => (typeof method === 'string' ? object[method] : method).bind(object),
        forEach: (items, callback) => Array.prototype.forEach.call(items || [], callback),
        connect(target, event, callback) { connections.push({target, event, callback}); },
        require() {},
        toJson: JSON.stringify,
        isIE: 0,
        declare(name, base, members) {
            function Declared() {}
            // genro_widgets.js extends dijit classes this harness does not load
            Declared.prototype = Object.assign(Object.create(base && base.prototype ? base.prototype : Object.prototype), members);
            const names = name.split('.');
            let namespace = context;
            for (const part of names.slice(0, -1)) namespace = namespace[part] ||= {};
            namespace[names.at(-1)] = Declared;
            return Declared;
        }
    };
    context.dijit = {form: {ValidationTextBox: function() {}}};
    vm.createContext(context);
    const sourceDir = process.env.GNR_JS_SOURCE || path.join(__dirname, '../gnr_d11/js');
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_widgets.js', 'genro_wdg.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    context._T = str => 'T(' + str.replace('!!', '') + ')';
    return {context, connections};
}

// a validating widget built by the real createDojoWidget, so that its
// onFocus handler is the one the application gets
function focusMessages(validations) {
    const {context, connections} = createContext();
    const messages = [];
    const widget = {displayMessage: message => messages.push(message)};
    const sourceNode = Object.create(context.gnr.GnrDomSourceNode.prototype);
    sourceNode.setValidations = function() { this._validations = validations; };
    sourceNode.widget = widget;
    const handler = {_validatingWidget: true, createDojoWidget: () => widget};
    const wdg = Object.create(context.gnr.GnrWdgHandler.prototype);
    Object.assign(wdg, {
        getHandler: () => handler,
        getWidgetFactory: () => function() {},
        setIsValidMethod() {},
        doMixin() {}
    });
    wdg.createDojoWidget('textbox', null, {}, {}, sourceNode);
    connections.find(c => c.target === widget && c.event === 'onFocus').callback();
    return messages;
}

test('a required field shows the resolved message on focus, not the raw code', () => {
    assert.deepEqual(focusMessages({error: 'notnull', warnings: []}), ['T(Required field)']);
    assert.deepEqual(focusMessages({error: 'missing', warnings: []}), ['T(Required field)']);
});

test('a custom error message goes through the translation on focus', () => {
    assert.deepEqual(focusMessages({error: 'Code already used', warnings: []}), ['T(Code already used)']);
});

test('warnings are resolved one by one and joined on focus', () => {
    assert.deepEqual(focusMessages({error: null, warnings: ['too long', 'Check the date']}),
                     ['T(Value too long)<br />T(Check the date)']);
});

test('a valid field shows nothing on focus', () => {
    assert.deepEqual(focusMessages({error: null, warnings: []}), []);
    assert.deepEqual(focusMessages(null), []);
});
