const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// genro.dom.loadResource, loadJs and loadCss share one deduplicated loader: a single
// <script>/<link> per URL whoever asks for it, a failed load released for a retry,
// a unique cache-busted URL whenever noCache/avoidCache is passed.
function createPage() {
    const appended = [];
    const head = {
        appendChild(node) { node.parentNode = head; appended.push(node); },
        removeChild(node) { node.parentNode = null; }
    };
    const document = {
        createElement: (tagName) => ({tagName}),
        getElementsByTagName: () => [head]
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
    context.genro.dom = dom;
    return {dom, appended, logged};
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const BUNDLE = '/_rsrc/js_libs/codemirror6/codemirror6.bundle.js?mtime=12';

test('concurrent and later callers share one <script> per URL', async () => {
    const {dom, appended} = createPage();
    const called = [];
    dom.loadJs(BUNDLE, () => called.push('loadJs'));
    const viaPromise = dom.loadResource(BUNDLE).then(() => called.push('loadResource'));
    assert.equal(appended.length, 1);
    assert.equal(appended[0].tagName, 'script');
    assert.equal(appended[0].src, BUNDLE);
    appended[0].onload();
    await viaPromise;
    await settle();
    assert.deepEqual(called.sort(), ['loadJs', 'loadResource']);
    await dom.loadResource(BUNDLE);
    dom.loadJs(BUNDLE, () => called.push('later'));
    await settle();
    assert.equal(called.at(-1), 'later');
    assert.equal(appended.length, 1);
});

test('a callback runs after the call returns, even when the script is already loaded', async () => {
    const {dom, appended} = createPage();
    const called = [];
    dom.loadJs(BUNDLE);
    appended[0].onload();
    await settle();
    dom.loadJs(BUNDLE, () => called.push('cb'));
    called.push('after call');
    await settle();
    assert.deepEqual(called, ['after call', 'cb']);
});

test('a failed load rejects its callers and the next call appends a fresh <script>', async () => {
    const {dom, appended, logged} = createPage();
    const called = [];
    dom.loadJs(BUNDLE, () => called.push('never'));
    const failing = dom.loadResource(BUNDLE);
    appended[0].onerror();
    await assert.rejects(failing, /Failed to load resource/);
    await settle();
    assert.deepEqual(called, []);
    assert.equal(logged.length, 1);
    assert.equal(appended[0].parentNode, null);
    dom.loadJs(BUNDLE, () => called.push('retry'));
    assert.equal(appended.length, 2);
    appended[1].onload();
    await settle();
    assert.deepEqual(called, ['retry']);
});

test('noCache and avoidCache bypass the deduplication', () => {
    const {dom, appended} = createPage();
    dom.loadResource('/_gnr/11/js/gnr_tracebackviewer.js', true);
    dom.loadResource('/_gnr/11/js/gnr_tracebackviewer.js', true);
    dom.loadJs(BUNDLE, null, true);
    assert.equal(appended.length, 3);
    assert.notEqual(appended[0].src, '/_gnr/11/js/gnr_tracebackviewer.js');
    assert.ok(appended[2].src.startsWith(BUNDLE + '&nocache='));
    dom.loadResource('/_gnr/11/js/gnr_tracebackviewer.js');
    assert.equal(appended.length, 4);
});

test('stylesheets are deduplicated too and resolve every caller', async () => {
    const {dom, appended} = createPage();
    const called = [];
    dom.loadCss('/_rsrc/js_libs/croppie/croppie.css', 'croppie', () => called.push('first'));
    appended[0].onload();
    await settle();
    dom.loadCss('/_rsrc/js_libs/croppie/croppie.css', 'croppie', () => called.push('second'));
    await dom.loadResource('/_rsrc/js_libs/croppie/croppie.css');
    await settle();
    assert.equal(appended.length, 1);
    assert.equal(appended[0].tagName, 'link');
    assert.deepEqual(called, ['first', 'second']);
});

test('loadCss keeps media=screen, loadResource leaves the stylesheet for every medium', () => {
    const {dom, appended} = createPage();
    dom.loadCss('/_rsrc/js_libs/croppie/croppie.css');
    dom.loadResource('/_rsrc/common/js_plugins/chat/chat.css');
    assert.equal(appended[0].media, 'screen');
    assert.equal(appended[1].media, undefined);
});

test('the resource type is read from the path, ignoring the query string', async () => {
    const {dom, appended} = createPage();
    dom.loadResource('/_rsrc/js_libs/jodit/jodit.min.css?mtime=3');
    assert.equal(appended[0].tagName, 'link');
    await assert.rejects(dom.loadResource('/_rsrc/js_libs/readme.txt'), /Unsupported file type/);
});
