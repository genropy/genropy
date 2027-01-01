const test = require('node:test');
const assert = require('node:assert/strict');
const {loadClasses} = require('./bag_audit_harness.cjs');

const FILES = ['gnrlang.js', 'genro_bagjs_bundle.js', 'gnrbag_mixin.js', 'gnrdomsource.js', 'genro_rpc.js'];
const plain = value => JSON.parse(JSON.stringify(value));

// The server writes this text: gnr.web.gnrbagtransport.encode_envelope.
const envelopeText = rows => JSON.stringify({rows}) + '::JS';

function load() {
    return loadClasses(FILES);
}

function read(context, rows, clsdict) {
    const envelope = new context.gnr.GnrBag();
    envelope.fromTytxDoc(envelopeText(rows), clsdict);
    return envelope;
}

test('a server envelope gives typed values and DOM source classes', () => {
    const c = load();
    const envelope = read(c, [
        [[], 'result', null, '::X', {__cls: 'domsource', nullable: false}],
        [['result'], 'text', null, 'plain', {}],
        [['result'], 'empty', null, '::X', {}],
        [['result'], 'flag', null, false, {}],
        [['result'], 'none', null, '::NN', {}],
        [['result'], 'when', null, '2026-12-30::D', {}],
        [['result'], 'price', null, '10.50::N', {}],
        [[], 'plainbag', null, '::X', {}]
    ], {domsource: c.gnr.GnrDomSource});
    const result = envelope.getItem('result');
    assert.ok(result instanceof c.gnr.GnrDomSource);
    assert.ok(result.getItem('empty') instanceof c.gnr.GnrDomSource);
    assert.ok(!(envelope.getItem('plainbag') instanceof c.gnr.GnrDomSource));
    assert.equal(result.getItem('text'), 'plain');
    assert.equal(result.getItem('flag'), false);
    assert.equal(result.getItem('none'), null);
    assert.equal(result.getItem('price'), 10.5);
    assert.equal(result.getItem('when').getFullYear(), 2026);
    assert.deepEqual(plain(envelope.getNode('result').attr), {nullable: false});
});

test('a label with a dot stays one label', () => {
    const c = load();
    const envelope = read(c, [
        [[], 'a.b', null, '::X', {}],
        [['a.b'], 'leaf', null, 1, {}]
    ]);
    assert.deepEqual(Array.from(envelope.keys()), ['a.b']);
    assert.equal(envelope.getNode('#0').getValue().getItem('leaf'), 1);
});

test('a relation keeps its loaded value and reloads only on demand', () => {
    const c = load();
    let loads = 0;
    c.genro.getRelationResolver = () => new c.gnr.GnrBagCbResolver({method: () => {
        loads++;
        return new c.gnr.GnrBag({fresh: 1});
    }}, false, 60);
    const target = read(c, [
        [[], 'relation', null, '::X', {_resolver_name: 'relation', _resolvedInfo: {caption: 'Loaded'}}],
        [['relation'], 'item', null, 'cached', {}]
    ]);
    assert.equal(target.getItem('relation.item'), 'cached');
    assert.equal(target.getNode('relation').attr.caption, 'Loaded');
    assert.equal(loads, 0);
    target.getNode('relation').resolver.reset();
    assert.equal(target.getItem('relation.fresh'), 1);
    assert.equal(loads, 1);
});

test('a server resolver becomes a remote resolver of the page', () => {
    const c = load();
    let received;
    c.genro.rpc = {remoteResolver: (method, params, options) => {
        received = {method, params, options};
        return new c.gnr.GnrBagCbResolver({method: () => 'loaded'}, false, options.cacheTime);
    }};
    const target = read(c, [[[], 'remote', null,
        '::RSLV:{"resolver_module":"pkg.mod","resolver_class":"Items","args":[1],"kwargs":{"cache_time":12}}', {}]]);
    assert.equal(received.method, 'resolverRecall');
    assert.deepEqual(plain(received.params.resolverPars), {
        resolvermodule: 'pkg.mod', resolverclass: 'Items', args: [1], kwargs: {cache_time: 12}, cacheTime: 0
    });
    assert.equal(received.options.cacheTime, 12);
    assert.equal(target.getItem('remote'), 'loaded');
});

test('a server resolver with an infinite cache keeps the node identity', () => {
    const c = load();
    let loads = 0;
    c.genro.rpc = {remoteResolver: (method, params, options) => {
        assert.equal(options.cacheTime, -1);
        return new c.gnr.GnrBagCbResolver({method: () => {
            loads++;
            return new c.gnr.GnrBag({entry: 'Invoice rows'});
        }}, false, options.cacheTime);
    }};
    const menu = read(c, [[[], 'root', null,
        '::RSLV:{"resolver_module":"gnr.web.gnrmenu","resolver_class":"MenuResolver","args":[],"kwargs":{"cache_time":false}}', {}]]);
    const store = new c.gnr.GnrBag();
    store.setBackRef();
    store.setItem('gnr.appmenu', menu);
    const entry = store.getItem('gnr.appmenu.root').getNode('entry');
    assert.equal(store.getItem('gnr.appmenu.root').getNode('entry'), entry);
    assert.equal(entry.getFullpath(), 'gnr.appmenu.root.entry');
    assert.equal(loads, 1);
});

test('RPC method names stay opaque text', () => {
    const c = load();
    const target = read(c, [
        [[], 'callback', null, 'app.run::RPC', {}],
        [[], 'caption', null, 'literal::RPC suffix', {}]
    ]);
    assert.equal(target.getItem('callback'), 'app.run::RPC');
    assert.equal(target.getItem('caption'), 'literal::RPC suffix');
});

test('a Bag parameter has only standard rows and never a resolver', () => {
    const c = load();
    let loads = 0;
    const source = new c.gnr.GnrDomSource();
    source.setItem('pane', null, {tag: 'div'});
    const bag = new c.gnr.GnrBag();
    bag.setItem('source', source);
    bag.setItem('lazy', new c.gnr.GnrBagCbResolver({method: () => { loads++; return 'loaded'; }}, false, 60));
    bag.setItem('amount', 7);
    const parameter = bag.toTytxParameter();
    const suffix = '::X::BAGTYTX';
    assert.ok(parameter.endsWith(suffix));
    const {rows} = JSON.parse(parameter.slice(0, -suffix.length).replace(/::JS$/, ''));
    assert.deepEqual(rows, [
        [[], 'source', null, '::X', {}],
        [['source'], 'pane', null, '::NN', {tag: 'div'}],
        [[], 'lazy', null, '::NN', {}],
        [[], 'amount', null, 7, {}]
    ]);
    assert.equal(loads, 0);
});

test('a remote resolver accepts a text answer', () => {
    const c = load();
    const response = 'typed-json-response';
    c.genro.rpc = {resultHandler: body => { assert.equal(body, response); return 42; }};
    assert.equal(c.gnr.GnrRemoteResolver.prototype.resultHandler.call({updateAttr: false}, response, {}), 42);
});
