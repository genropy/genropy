const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

// The index opens every menu page in an iframe of its own (frameindex.js).
// A browser lets a nested frame go fullscreen only if every ancestor iframe
// delegates it, so the iframe of an external page (a docpage, an external
// site) must carry allow="fullscreen" for the videos inside it.

const frameindex = fs.readFileSync(
    path.resolve(__dirname, '../../projects/gnrcore/packages/adm/resources/frameindex.js'), 'utf8');

function iframeAttributes(kw) {
    const built = {};
    const node = (tag) => ({
        _(childTag, label, attrs) {
            if (childTag === 'iframe') {
                built.iframe = attrs;
            }
            return node(childTag);
        },
        popNode: () => ({attr: {}})
    });
    let manager;
    const context = vm.createContext({
        genro: {isMobile: false, getCounter: () => 1, setData() {}, src: {newRoot: () => node('root')}},
        objectUpdate: Object.assign,
        objectPop(obj, key) {
            const value = obj[key];
            delete obj[key];
            return value;
        },
        dojo: {declare(name, parent, methods) {
            if (name === 'gnr.FramedIndexManager') {
                manager = Object.create(methods);
            }
        }}
    });
    vm.runInContext(frameindex, context);
    manager.createIframePage(Object.assign({label: 'Page', rootPageName: 'page', url: '/page'}, kw));
    return built.iframe;
}

test('the iframe of external content delegates fullscreen', () => {
    assert.equal(iframeAttributes({nonGenroContent: true}).allow, 'fullscreen');
    assert.equal(iframeAttributes({externalSite: 'docs'}).allow, 'fullscreen');
});

test('the iframe of a Genropy page keeps the default permissions', () => {
    assert.equal(iframeAttributes({}).allow, undefined);
    assert.equal(iframeAttributes({subtab: true}).allow, undefined);
});
