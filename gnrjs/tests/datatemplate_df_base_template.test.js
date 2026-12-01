// dataTemplate renders a dynamic-fields Bag through its summary template, and an empty
// summary template (the default 'base' of every type) leaves the generic formatting (issue #14).
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

function createContext() {
    const context = {console: {log() {}, warn() {}, error() {}}, gnr: {}, File: function() {},
                     setTimeout, clearTimeout, dojox: {grid: {}}, dijit: {}};
    context.dojo = {
        eval, toJson: JSON.stringify, version: {major: 1, minor: 6},
        require() {}, provide() {}, Deferred: function() {}, connect() {}, subscribe() {},
        mixin: Object.assign, isString: s => typeof s === 'string',
        hitch: (object, method) => (typeof method === 'string' ? object[method] : method).bind(object),
        forEach: (items, callback) => Array.prototype.forEach.call(items || [], callback),
        some: (items, callback) => Array.prototype.some.call(items || [], callback),
        declare(name, base, members) {
            const bases = [].concat(base || []);
            function Declared(...args) {
                for (const b of bases) b.apply(this, args);
                if (Object.hasOwn(members, 'constructor')) members.constructor.apply(this, args);
            }
            Declared.prototype = Object.assign(Object.create(bases.length ? bases[0].prototype : Object.prototype),
                                               ...bases.slice(1).map(b => b.prototype), members);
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
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'genro_widgets.js', 'gnrdomsource.js', 'genro_grid.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    context.genro = {safeHtmlContent: s => s, format: v => v, getData: () => undefined};
    return context;
}

const TEMPLATE_PATH = 'type.df_custom_templates.base.tpl';

function record(context, base) {
    const data = new context.gnr.GnrBag();
    data.setItem('details', new context.gnr.GnrBag({color: 'red'}));
    data.setItem(TEMPLATE_PATH, base);
    return data;
}

function render(context, data) {
    return context.dataTemplate('<p>$details</p>', data, null, null, {df_templates: {details: TEMPLATE_PATH}});
}

test('a filled summary template renders the dynamic fields', () => {
    const context = createContext();
    assert.equal(render(context, record(context, 'Color: $color')), '<p>Color: red</p>');
});

test('an empty summary template keeps the generic formatting', () => {
    const context = createContext();
    const data = record(context, '');
    const generic = `<p>${data.getItem('details').getFormattedValue()}</p>`;
    assert.notEqual(generic, '<p></p>');
    assert.equal(render(context, data), generic);
});
