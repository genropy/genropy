const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// genro.dom.loadJs shares one <script> among the callers of the same URL and runs their
// callbacks in a queue: one that throws (a joditEditor initialized on a detached node)
// left the next callers, the live editor among them, never called.
function createPage() {
    const scripts = [];
    const document = {
        createElement: () => ({}),
        getElementsByTagName: () => [{appendChild: (node) => scripts.push(node)}]
    };
    const logged = [];
    const context = {gnr: {}, dijit: {}, document, window: {},
                     console: {error: (message) => logged.push(message), log() {}}};
    context.dojo = {
        version: {major: 1, minor: 1},
        require: () => {},
        declare(name, base, members) {
            function Declared() {}
            Declared.prototype = Object.assign(Object.create(base ? base.prototype : Object.prototype), members);
            const names = name.split('.');
            let namespace = context;
            for (const part of names.slice(0, -1)) namespace = namespace[part] ||= {};
            namespace[names.at(-1)] = Declared;
            return Declared;
        }
    };
    vm.createContext(context);
    const sourceDir = process.env.GNR_JS_SOURCE || path.join(__dirname, '../gnr_d11/js');
    for (const filename of ['gnrlang.js', 'gnrbag.js', 'genro.js', 'genro_dom.js']) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    context.genro = Object.create(context.gnr.GenroClient.prototype);
    const dom = Object.create(context.gnr.GnrDomHandler.prototype);
    return {dom, scripts, logged};
}

const settle = () => new Promise((resolve) => setImmediate(resolve));

test('a queued callback that throws does not stop the next ones on the same script', async () => {
    const {dom, scripts, logged} = createPage();
    const called = [];
    dom.loadJs('/_rsrc/js_libs/jodit/jodit.min.js', () => { called.push('first'); throw new Error('detached'); });
    dom.loadJs('/_rsrc/js_libs/jodit/jodit.min.js', () => { called.push('second'); });
    assert.equal(scripts.length, 1);
    scripts[0].onload();
    await settle();
    assert.deepEqual(called, ['first', 'second']);
    assert.deepEqual(logged, ['detached']);
    dom.loadJs('/_rsrc/js_libs/jodit/jodit.min.js', () => { called.push('after load'); });
    await settle();
    assert.deepEqual(called, ['first', 'second', 'after load']);
    assert.equal(scripts.length, 1);
});
