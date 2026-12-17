const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// A deleted iframe is emptied to stop its page. The browser turns src = null into the
// relative url "null", so a rebuilt iframe requested <page dir>/null and could show
// "Page .../null not found" before disappearing.

function createContext() {
    const connections = [];
    const context = {console, File: function() {}, gnr: {}, genro: {}, setTimeout, navigator: {}, window: {}, document: {}};
    context.dojo = {
        Deferred: function() {},
        eval,
        hitch: (object, method) => (typeof method === 'string' ? object[method] : method).bind(object),
        forEach: (items, callback) => Array.prototype.forEach.call(items || [], callback),
        some: (items, callback) => Array.prototype.some.call(items || [], callback),
        connect(target, event, callback) { connections.push({target, event, callback}); },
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
    context.genro.mainGenroWindow = {genro: context.genro};
    context.genro.dom = {addClass() {}, removeClass() {}};
    return {context, connections};
}

test('a deleted iframe is emptied with about:blank, never with null', () => {
    const {context, connections} = createContext();
    const widget = new context.gnr.widgets.iframe();
    widget.setSrc = () => {};
    const assigned = [];
    const iframe = {};
    Object.defineProperty(iframe, 'src', {set(value) { assigned.push(value); }});
    const sourceNode = {attr: {}, subscribe() {}};

    widget.created(iframe, {}, sourceNode);
    const onDeleting = connections.find(c => c.target === sourceNode && c.event === '_onDeleting');
    assert.ok(onDeleting, 'the iframe empties itself when its node is deleted');
    onDeleting.callback();

    assert.deepEqual(assigned, ['about:blank']);
});
