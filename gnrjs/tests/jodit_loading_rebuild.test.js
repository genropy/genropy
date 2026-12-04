const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// A joditEditor whose bound attributes change while jodit.min.js is loading (the template
// editor palette, built by remote()) was rebuilt: the first widget was then initialized
// detached, Jodit threw on its missing iframe document and the live one stayed empty.
function createContext(joditMake) {
    const context = {console, File: function() {}, gnr: {}, Jodit: {make: joditMake, defaultOptions: {iframeStyle: ''}}};
    context.genro = {locale: () => 'it-IT', getFromStorage: () => ({}), _pageLocals: {},
                     dev: {isConnectionLost: () => true}, dom: {isStyleAttr: () => false}};
    context.document = {createElement: () => ({})};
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
    context.dijit = {form: {ValidationTextBox: function() {}, CheckBox: function() {}},
                     getEnclosingWidget: () => null};
    vm.createContext(context);
    const sourceDir = process.env.GNR_JS_SOURCE || path.join(__dirname, '../gnr_d11/js');
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_widgets.js', 'genro_editors.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    const data = new context.gnr.GnrBag();
    data.setBackRef();
    context.genro._data = data;
    context.genro.getDataNode = (p, autocreate) => data.getNode(p, false, autocreate);
    context.genro.getData = p => data.getItem(p);
    const main = new context.gnr.GnrDomSource();
    context.genro.src = {_main: main, _index: {}, _started: true, formsToUpdate: {}};
    context.genro.wdg = {getHandler: () => null};
    return {context, data, main, handler: new context.gnr.widgets.joditEditor()};
}

function joditNode(s) {
    s.main._('joditEditor', 'editor', {tag: 'joditEditor', value: '^tpl.content', mode: '^tpl.mode',
                                       readOnly: '^tpl.locked', contentStyles: '^tpl.css',
                                       bodyStyle: '^tpl.body'});
    const sourceNode = s.main.getNode('editor');
    // setAttr on a built node queues its rebuild (genro.src._trigger_upd)
    sourceNode.rebuilt = 0;
    sourceNode.rebuild = () => { sourceNode.rebuilt += 1; };
    sourceNode.setAttr = () => { sourceNode.rebuilt += 1; };
    return sourceNode;
}

function makeWidget(handler) {
    const widget = {classList: {add() {}}, appendChild() {}};
    widget.gnr = handler;
    return widget;
}

test('a bound attribute changing while Jodit loads leaves the node in place', () => {
    const s = createContext(() => assert.fail('Jodit is not loaded yet'));
    const sourceNode = joditNode(s);
    sourceNode.domNode = makeWidget(s.handler);
    const changes = {'tpl.body': 'height:250mm', 'tpl.css': '.a{color:red}', 'tpl.mode': 'source', 'tpl.locked': true};
    const attrs = {'tpl.body': 'bodyStyle', 'tpl.css': 'contentStyles', 'tpl.mode': 'mode', 'tpl.locked': 'readOnly'};
    for (const [datapath, value] of Object.entries(changes)) {
        s.data.setItem(datapath, value);
        sourceNode.doUpdateAttrBuiltObj(attrs[datapath], {evt: 'upd', node: s.data.getNode(datapath), value}, 'node');
    }
    assert.equal(sourceNode.rebuilt, 0);
    assert.equal(sourceNode.externalWidget, undefined);
});

test('Jodit is made on the live node only, with the values its attributes have when it loads', () => {
    const made = [];
    const styles = {};
    const s = createContext((textarea, options) => {
        const editor = {
            container: {},
            e: {on() { return this; }},
            waitForReady: () => ({then: (callback) => callback()})
        };
        made.push({textarea, options, editor});
        return editor;
    });
    const sourceNode = joditNode(s);
    s.data.setItem('tpl.content', '<p>$protocol</p>');
    const queue = [];
    s.handler.loadJodit = (callback) => queue.push(callback);
    for (const name of ['setupFieldDrop', 'releaseChangeLimit', 'setupCharCounter']) s.handler[name] = () => {};
    s.handler.setContentStyle = (editor, id, css) => { styles[id] = css; };
    const attributes = s.handler.creating(sourceNode.currentAttributes(), sourceNode);
    const detached = makeWidget(s.handler);
    s.handler.created(detached, attributes, sourceNode);
    // the rebuilt node is a new widget, created before jodit.min.js answers
    const live = makeWidget(s.handler);
    sourceNode.domNode = live;
    s.handler.created(live, s.handler.creating(sourceNode.currentAttributes(), sourceNode), sourceNode);
    s.data.setItem('tpl.body', 'width:170mm');
    s.data.setItem('tpl.css', '.a{color:red}');
    s.data.setItem('tpl.mode', 'source');
    s.data.setItem('tpl.locked', true);
    queue.forEach((callback) => callback());
    assert.equal(made.length, 1);
    assert.equal(made[0].textarea.value, '<p>$protocol</p>');
    assert.equal(made[0].options.defaultMode, s.handler.modeCode('source'));
    assert.equal(made[0].options.readonly, true);
    assert.equal(sourceNode.externalWidget, made[0].editor);
    assert.deepEqual(styles, {gnr_contentStyles: '.a{color:red}', gnr_bodyStyle: 'body{width:170mm}'});
});
