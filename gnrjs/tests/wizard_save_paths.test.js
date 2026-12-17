const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const GROUPLET_PY = path.join(__dirname, '../../resources/common/gnrcomponents/grouplet/grouplet.py');

function createContext({components = false} = {}) {
    const context = {console, File: function() {}, gnr: {}, genro: {}, setTimeout, navigator: {}, window: {}, document: {}};
    context.dojo = {
        Deferred: function() {},
        eval,
        hitch: (object, method) => (typeof method === 'string' ? object[method] : method).bind(object),
        forEach: (items, callback) => Array.prototype.forEach.call(items || [], callback),
        some: (items, callback) => Array.prototype.some.call(items || [], callback),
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
    const sources = ['gnrlang.js', 'gnrbag.js', 'gnrdomsource.js', 'genro_frm.js'];
    if (components) sources.push('genro_widgets.js', 'genro_components.js');
    for (const filename of sources) {
        vm.runInContext(readFileSync(path.join(sourceDir, filename), 'utf8'), context, {filename});
    }
    const groupletJs = path.join(__dirname, '../../resources/common/gnrcomponents/grouplet/grouplet.js');
    vm.runInContext(readFileSync(groupletJs, 'utf8'), context, {filename: 'grouplet.js'});
    context._T = str => str;
    context.genro.evaluate = expr => vm.runInContext('(' + expr + ')', context);
    context.genro.published = [];
    context.genro.publish = (topic, kw) => context.genro.published.push({topic, kw});
    return context;
}

function createForm(context, attrs = {}) {
    const watches = [];
    const sourceNode = {
        watch: (name, condition, callback) => watches.push({condition, callback})
    };
    const saved = [];
    const published = [];
    const form = Object.create(context.gnr.GnrFrmHandler.prototype);
    Object.assign(form, {
        sourceNode,
        table_name: 'Invoice',
        gridEditors: {},
        opStatus: null,
        changed: true,
        isValid: () => false,
        isNewRecord: () => false,
        getControllerData: () => null,
        fireControllerData: () => {},
        getCurrentPkey: () => 'PK1',
        publish: (topic, kw) => published.push({topic, kw}),
        do_save: kw => saved.push(kw)
    }, attrs);
    return {form, watches, saved, published};
}

function stubQuickDialog(context) {
    const dialogs = [];
    const node = () => ({_: (tag, name, attrs) => {
        if (typeof name === 'object') [name, attrs] = [undefined, name];
        dialogs.at(-1).children.push({tag, name, attrs});
        return node();
    }});
    context.genro.dlg = {
        quickDialog: () => {
            dialogs.push({children: []});
            return {center: node(), bottom: node(), show_action: () => {}, close_action: () => {}};
        }
    };
    return dialogs;
}

test('the Pending changes dialog offers Save unless the form opts out', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    createForm(context).form.openPendingChangesDlg({});
    createForm(context, {pendingChangesSaveSlot: false}).form.openPendingChangesDlg({});
    const [regular, wizard] = dialogs.map(d => d.children);
    assert.equal(regular.find(c => c.tag === 'slotBar').attrs.slots, 'discard,*,cancel,save');
    assert.ok(regular.some(c => c.name === 'save'));
    assert.equal(wizard.find(c => c.tag === 'slotBar').attrs.slots, 'discard,*,cancel');
    assert.ok(!wizard.some(c => c.name === 'save'));
});

test('Shift on a dismiss does not save a form that opts out of Save', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    const regular = createForm(context, {isValid: () => true});
    regular.form.load_store({destPkey: '*dismiss*', modifiers: 'Shift'});
    assert.equal(regular.saved.length, 1);
    assert.equal(dialogs.length, 0);
    const wizard = createForm(context, {isValid: () => true, pendingChangesSaveSlot: false});
    wizard.form.load_store({destPkey: '*dismiss*', modifiers: 'Shift'});
    assert.equal(wizard.saved.length, 0);
    assert.equal(dialogs.length, 1);
});

test('an explicit saveSlot argument still decides over the form option', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    createForm(context, {pendingChangesSaveSlot: false}).form.openPendingChangesDlg({}, true);
    createForm(context).form.openPendingChangesDlg({}, false);
    assert.equal(dialogs[0].children.find(c => c.tag === 'slotBar').attrs.slots, 'discard,*,cancel,save');
    assert.equal(dialogs[1].children.find(c => c.tag === 'slotBar').attrs.slots, 'discard,*,cancel');
});

test('an autoSave form still saves on a dismiss whatever the option', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    const auto = createForm(context, {isValid: () => true, autoSave: 500, pendingChangesSaveSlot: false});
    auto.form.load_store({destPkey: '*dismiss*'});
    assert.equal(auto.saved.length, 1);
    assert.equal(dialogs.length, 0);
});

function createStepNavigation(context, step) {
    const frameData = {step_index: 1, wizard_steps: new context.gnr.GnrBag()};
    frameData.wizard_steps.setItem('one', null);
    frameData.wizard_steps.setItem('two', null);
    context.genro.getFrameNode = () => ({
        getRelativeData: p => frameData[p.slice(1)],
        setRelativeData: (p, v) => { frameData[p.slice(1)] = v; }
    });
    context.genro.formById = () => step.form;
    return {frameData, grouplet: vm.runInContext('gnr_grouplet', context)};
}

test('Back saves a changed step at once, valid or not, and skips an unchanged one', () => {
    for (const isValid of [true, false]) {
        const context = createContext();
        const step = createForm(context, {allowSaveInvalid: true, isValid: () => isValid});
        const {frameData, grouplet} = createStepNavigation(context, step);
        grouplet.wizardGoTo(null, 0, 'wiz');
        assert.equal(frameData.step_index, 0);
        assert.equal(step.saved.length, 1);
        assert.ok(!step.published.some(p => p.topic === 'message'));
    }
    const context = createContext();
    const untouched = createForm(context, {allowSaveInvalid: true, changed: false});
    const {frameData, grouplet} = createStepNavigation(context, untouched);
    grouplet.wizardGoTo(null, 0, 'wiz');
    assert.equal(frameData.step_index, 0);
    assert.equal(untouched.saved.length, 0);
});

test('Back saves an incomplete step also when a grid editor is still open', () => {
    const context = createContext();
    const step = createForm(context, {allowSaveInvalid: true});
    const grid = {gnrediting: true};
    step.form.gridEditors = {rows: {grid}};
    const {frameData, grouplet} = createStepNavigation(context, step);
    grouplet.wizardGoTo(null, 0, 'wiz');
    assert.equal(frameData.step_index, 0);
    assert.equal(step.saved.length, 0);
    assert.equal(step.watches.length, 1);
    grid.gnrediting = false;
    assert.ok(step.watches[0].condition());
    step.watches[0].callback();
    assert.equal(step.saved.length, 1);
    assert.ok(!step.published.some(p => p.topic === 'message'));
});

function stepHook() {
    const match = readFileSync(GROUPLET_PY, 'utf8').match(/_onRemote="([^"]+)"/);
    assert.ok(match, 'groupletWizard passes an _onRemote hook to the step form');
    return match[1];
}

function buildStepForm(context, hook) {
    const built = [];
    const node = {
        _: (tag, attrs) => { built.push({tag, attrs}); return node; }
    };
    const sourceNode = {
        attr: {},
        gnrwdg: {},
        _registerNodeId() {},
        absDatapath: value => 'outer' + value.replace(/^\^/, ''),
        _: node._
    };
    const widget = new context.gnr.widgets.GroupletForm();
    widget.createContent(sourceNode, {
        formId: 'wiz_step_form', loadOnBuilt: true, value: '^.record', _onRemote: hook
    });
    return built.find(b => b.tag === 'grouplet').attrs._onRemote;
}

test('the step form built by GroupletForm registers itself in its parent form, then loads', () => {
    const context = createContext({components: true});
    context.gnr_grouplet = vm.runInContext('gnr_grouplet', context);
    const onRemote = buildStepForm(context, stepHook());
    const main = createForm(context, {table_name: 'Ticket', childForms: {}});
    const step = createForm(context, {formId: 'wiz_step_form', table_name: 'wiz_step_form',
                                      getParentForm: () => main.form});
    let loaded = 0;
    step.form.load = () => { loaded++; };
    context.funcCreate(onRemote, null, {form: step.form})();
    assert.equal(main.form.childForms.wiz_step_form, step.form);
    assert.equal(step.form.table_name, 'Ticket');
    assert.equal(loaded, 1);
});

test('the step hook runs alongside other remote hooks declaring the same names', () => {
    const context = createContext({components: true});
    context.gnr_grouplet = vm.runInContext('gnr_grouplet', context);
    const sibling = 'const frm = this.form; const parent = frm;';
    const onRemote = buildStepForm(context, sibling + ' ' + stepHook());
    const main = createForm(context, {childForms: {}});
    const step = createForm(context, {formId: 'wiz_step_form', getParentForm: () => main.form});
    step.form.load = () => {};
    context.funcCreate(onRemote, null, {form: step.form})();
    assert.equal(main.form.childForms.wiz_step_form, step.form);
});

test('registering a step without a parent form does nothing', () => {
    const context = createContext();
    const grouplet = vm.runInContext('gnr_grouplet', context);
    const step = createForm(context, {formId: 'wiz_step_form', table_name: 'wiz_step_form',
                                      getParentForm: () => null});
    grouplet.wizardRegisterStep(step.form);
    grouplet.wizardRegisterStep(null);
    assert.equal(step.form.table_name, 'wiz_step_form');
});

test('a rebuilt step replaces the previous one in the parent form', () => {
    const context = createContext();
    const grouplet = vm.runInContext('gnr_grouplet', context);
    const main = createForm(context, {childForms: {}});
    const first = createForm(context, {formId: 'wiz_step_form', getParentForm: () => main.form});
    const rebuilt = createForm(context, {formId: 'wiz_step_form', getParentForm: () => main.form});
    grouplet.wizardRegisterStep(first.form);
    grouplet.wizardRegisterStep(rebuilt.form);
    assert.deepEqual(Object.keys(main.form.childForms), ['wiz_step_form']);
    assert.equal(main.form.childForms.wiz_step_form, rebuilt.form);
});

// every step the wizard builds is a new step form, registered in the parent form
function createStep(context, main, {changed = true} = {}) {
    const step = createForm(context, {formId: 'wiz_step_form', changed,
                                      pendingChangesSaveSlot: false, getParentForm: () => main.form});
    step.form.store = {};
    step.form.doload_store = () => { step.form.changed = false; };
    step.form.publish = (topic, kw) => {
        if (topic === 'pendingChangesAnswer') step.form.pendingChangesAnswer(kw);
    };
    vm.runInContext('gnr_grouplet', context).wizardRegisterStep(step.form);
    return step;
}

function createWizard(context, {stepChanged = true, parent = {}} = {}) {
    const main = createForm(context, Object.assign({changed: false, table_name: 'Ticket', childForms: {}}, parent));
    const loads = [];
    main.form.store = {getDefaultDestPkey: () => null};
    main.form.load_store = kw => loads.push(kw.destPkey);
    const step = createStep(context, main, {changed: stepChanged});
    return {step, main, loads};
}

function answer(dialog, command) {
    dialog.children.find(c => c.tag === 'slotBar').attrs.action.call({attr: {command}});
}

test('dismissing the wizard asks about the changed step, without Save: Cancel stays, Discard closes', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    const {step, main, loads} = createWizard(context);
    main.form.load({destPkey: '*dismiss*'});
    assert.deepEqual(loads, []);
    assert.equal(dialogs[0].children.find(c => c.tag === 'slotBar').attrs.slots, 'discard,*,cancel');
    answer(dialogs[0], 'cancel');
    assert.deepEqual(loads, []);
    assert.equal(step.form.changed, true);
    main.form.load({destPkey: '*dismiss*'});
    answer(dialogs[1], 'discard');
    assert.equal(step.form.changed, false);
    assert.deepEqual(loads, ['*dismiss*']);
    assert.equal(dialogs.length, 2);
});

test('dismissing the wizard with an untouched step closes without asking', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    const {main, loads} = createWizard(context, {stepChanged: false});
    main.form.load({destPkey: '*dismiss*'});
    assert.equal(dialogs.length, 0);
    assert.deepEqual(loads, ['*dismiss*']);
});

test('a wizard whose form avoids Pending changes leaves every step without asking', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    const {step, main, loads} = createWizard(context, {parent: {avoidPendingChangesDialog: true}});
    main.form.load({destPkey: '*dismiss*'});
    assert.equal(dialogs.length, 0);
    assert.equal(step.form.changed, false);
    assert.deepEqual(loads, ['*dismiss*']);
    const next = createStep(context, main);
    main.form.load({destPkey: '*dismiss*'});
    assert.equal(dialogs.length, 0);
    assert.equal(next.form.changed, false);
    assert.deepEqual(loads, ['*dismiss*', '*dismiss*']);
});

test('a wizard whose form avoids Pending changes leaves a changed record and step without asking', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    const {step, main} = createWizard(context, {parent: {changed: true, avoidPendingChangesDialog: true,
                                                          pendingChangesSaveSlot: false}});
    const discarded = [];
    delete main.form.load_store;
    main.form.doload_store = kw => { discarded.push(kw.destPkey); main.form.changed = false; };
    main.form.publish = (topic, kw) => {
        if (topic === 'pendingChangesAnswer') main.form.pendingChangesAnswer(kw);
    };
    main.form.load({destPkey: '*dismiss*'});
    assert.equal(dialogs.length, 0);
    assert.equal(step.form.changed, false);
    assert.deepEqual(discarded, ['*dismiss*']);
    assert.equal(main.saved.length, 0);
});

test('a wizard whose form keeps Pending changes asks on every changed step', () => {
    for (const parent of [{}, {avoidPendingChangesDialog: false}]) {
        const context = createContext();
        const dialogs = stubQuickDialog(context);
        const {step, main, loads} = createWizard(context, {parent});
        main.form.load({destPkey: '*dismiss*'});
        assert.equal(dialogs.length, 1);
        assert.equal(dialogs[0].children.find(c => c.tag === 'slotBar').attrs.slots, 'discard,*,cancel');
        answer(dialogs[0], 'cancel');
        assert.equal(step.form.changed, true);
        assert.deepEqual(loads, []);
        const next = createStep(context, main);
        main.form.load({destPkey: '*dismiss*'});
        assert.equal(dialogs.length, 2);
        answer(dialogs[1], 'discard');
        assert.equal(next.form.changed, false);
        assert.deepEqual(loads, ['*dismiss*']);
    }
});

test('the option of one wizard does not reach the steps of another', () => {
    const context = createContext();
    const dialogs = stubQuickDialog(context);
    const quiet = createWizard(context, {parent: {avoidPendingChangesDialog: true}});
    const asking = createWizard(context);
    asking.main.form.load({destPkey: '*dismiss*'});
    quiet.main.form.load({destPkey: '*dismiss*'});
    assert.equal(dialogs.length, 1);
    assert.deepEqual(asking.loads, []);
    assert.deepEqual(quiet.loads, ['*dismiss*']);
});

function createConfirm(context, attrs, {stepForm = null} = {}) {
    const data = {};
    const recordAttrs = {_draft: true};
    const main = createForm(context, Object.assign({
        isValid: () => true,
        getDataNodeAttributes: () => recordAttrs,
        updateDraftMarker: () => {},
        _buildInvalidMessage: () => 'invalid'
    }, attrs));
    Object.assign(main.form.sourceNode, {
        getRelativeData: p => data[p],
        setRelativeData: (p, v) => { data[p] = v; }
    });
    context.genro.getFrameNode = () => ({form: main.form});
    context.genro.formById = () => stepForm;
    const grouplet = vm.runInContext('gnr_grouplet', context);
    grouplet.wizardConfirm('wiz');
    return {data, recordAttrs, main};
}

test('Confirm leaves the record a draft when the save does not start', () => {
    const notStarted = createConfirm(createContext(), {do_save: () => undefined});
    assert.equal(notStarted.recordAttrs._draft, true);
    assert.equal(notStarted.data['.record.__is_draft'], true);
    assert.equal(notStarted.data['.wizard_confirming'], false);
    const refused = createConfirm(createContext(), {isValid: () => false});
    assert.equal(refused.recordAttrs._draft, true);
    assert.equal(refused.data['.wizard_confirming'], false);
});

test('Confirm marks nothing while the form is busy, and keeps the mark for a save under way', () => {
    const busy = createConfirm(createContext(), {opStatus: 'loading'});
    assert.equal(busy.recordAttrs._draft, true);
    assert.equal(busy.data['.wizard_confirming'], undefined);
    assert.equal(busy.main.saved.length, 0);
    let form;
    const saving = createConfirm(createContext(), {do_save: function() { form = this; this.opStatus = 'saving'; }});
    assert.equal(form, saving.main.form);
    assert.equal(saving.recordAttrs._draft, false);
    assert.equal(saving.data['.wizard_confirming'], true);
});

test('Confirm keeps the record confirmed when the save completes at once', () => {
    const done = createConfirm(createContext(), {do_save: function() {
        // onSaved, as the wizard's formsubscribe_onSaved controller does
        this.sourceNode.setRelativeData('.wizard_confirming', false);
    }});
    assert.equal(done.main.saved.length, 0);
    assert.equal(done.recordAttrs._draft, false);
    assert.equal(done.data['.record.__is_draft'], false);
    assert.equal(done.data['.wizard_confirming'], false);
});

test('Confirm with a deferred save leaves the record a draft, never wrongly confirmed', () => {
    const deferred = createConfirm(createContext(), {gridEditors: {rows: {grid: {gnrediting: true}}}});
    assert.equal(deferred.main.watches.length, 1);
    assert.equal(deferred.recordAttrs._draft, true);
    assert.equal(deferred.data['.wizard_confirming'], false);
});

test('Confirm saves a changed step first and confirms on its reload', () => {
    const context = createContext();
    let stepSave;
    const step = {isValid: () => true, changed: true, save: kw => { stepSave = kw; }};
    const pending = createConfirm(context, {do_save: function() { this.opStatus = 'saving'; }}, {stepForm: step});
    assert.equal(pending.recordAttrs._draft, true);
    assert.equal(typeof stepSave.onReload, 'function');
    stepSave.onReload();
    assert.equal(pending.recordAttrs._draft, false);
    assert.equal(pending.data['.wizard_confirming'], true);
    const blockedContext = createContext();
    const invalid = {isValid: () => false, changed: true, save: () => assert.fail('an invalid step is not saved'),
                     _buildInvalidMessage: () => '<b>Room</b>: notnull', focusFirstInvalidField: () => {}};
    const blocked = createConfirm(blockedContext, {}, {stepForm: invalid});
    assert.equal(blocked.recordAttrs._draft, true);
    assert.equal(blocked.main.saved.length, 0);
    assert.equal(blockedContext.genro.published[0].topic, 'floating_message');
});

function createAdvance(context, {isNew = false, saveOnNext = true, lazySave, opStatus = null} = {}) {
    const events = [];
    const frameData = {step_index: 0, wizard_saved_pkey: 'PK1', wizard_save_on_next: saveOnNext,
                       wizard_steps: new context.gnr.GnrBag()};
    for (const label of ['one', 'two', 'three']) frameData.wizard_steps.setItem(label, null, {code: label});
    const form = {isNewRecord: () => isNew, getFormData: () => new context.gnr.GnrBag(), lazySave,
                  pkey: 'PK1', getCurrentPkey() { return this.pkey; }, opStatus};
    context.genro.getFrameNode = () => ({
        form,
        getRelativeData: p => frameData[p.slice(1)],
        setRelativeData: (p, v) => { frameData[p.slice(1)] = v; events.push('set ' + p.slice(1)); }
    });
    context.genro.publish = topic => events.push('publish ' + topic);
    vm.runInContext('gnr_grouplet', context).wizardStepForward('wiz');
    return {frameData, events, form};
}

test('a saved record enters the next step only when its save is done', () => {
    const context = createContext();
    let savedCb;
    const {frameData, events} = createAdvance(context, {
        lazySave: cb => { savedCb = cb; return new context.dojo.Deferred(); }
    });
    assert.equal(frameData.step_index, 0);
    assert.ok(events.includes('publish wiz_step_complete'));
    savedCb();
    assert.equal(frameData.step_index, 1);
    assert.equal(frameData.wizard_saved_pkey, null);
});

test('a step changed while the save is pending is not overridden', () => {
    const context = createContext();
    let savedCb;
    const {frameData} = createAdvance(context, {
        lazySave: cb => { savedCb = cb; return new context.dojo.Deferred(); }
    });
    frameData.step_index = 2;
    savedCb();
    assert.equal(frameData.step_index, 2);
});

test('another record loaded while the save is pending is not advanced', () => {
    const context = createContext();
    let savedCb;
    const {frameData, form} = createAdvance(context, {
        lazySave: cb => { savedCb = cb; return new context.dojo.Deferred(); }
    });
    form.pkey = 'PK2';
    savedCb();
    assert.equal(frameData.step_index, 0);
});

test('a Next while the form is saving does nothing', () => {
    const context = createContext();
    const {frameData, events} = createAdvance(context, {
        opStatus: 'saving',
        lazySave: () => assert.fail('no second save while one is under way')
    });
    assert.equal(frameData.step_index, 0);
    assert.deepEqual(events, []);
});

test('a saved record whose save fails stays on the step', () => {
    const context = createContext();
    const {frameData} = createAdvance(context, {lazySave: () => new context.dojo.Deferred()});
    assert.equal(frameData.step_index, 0);
    assert.equal(frameData.wizard_pending_index, undefined);
});

test('a saved record with nothing to save enters the next step at once, after step_complete', () => {
    const context = createContext();
    const {frameData, events} = createAdvance(context, {lazySave: cb => { cb(); }});
    assert.equal(frameData.step_index, 1);
    assert.ok(events.indexOf('publish wiz_step_complete') < events.lastIndexOf('set step_index'));
});

test('an insert still waits for its reload to enter the next step', () => {
    const context = createContext();
    let savedCb = 'unset';
    const {frameData} = createAdvance(context, {
        isNew: true, lazySave: cb => { savedCb = cb; return new context.dojo.Deferred(); }
    });
    assert.equal(savedCb, null);
    assert.equal(frameData.step_index, 0);
    assert.equal(frameData.wizard_pending_index, 1);
});

test('a step that does not save enters the next step at once', () => {
    const context = createContext();
    const {frameData} = createAdvance(context, {
        saveOnNext: 'three', lazySave: () => assert.fail('the step does not save')
    });
    assert.equal(frameData.step_index, 1);
});

function fakeElement() {
    const classes = new Set();
    const circle = {textContent: '', set innerHTML(v) { this.textContent = v === '&#10003;' ? '✓' : v; }};
    return {
        classes, circle,
        classList: {
            add: (...names) => names.forEach(n => classes.add(n)),
            remove: (...names) => names.forEach(n => classes.delete(n)),
            toggle: (name, on) => (on ? classes.add(name) : classes.delete(name))
        },
        querySelector: () => circle
    };
}

function createNavigator(context, {stepForm = null, field = null, record = null} = {}) {
    const labels = ['one', 'two', 'three', 'four'];
    const data = {step_index: 0, wizard_reached_index: 0, wizard_steps: new context.gnr.GnrBag()};
    for (const label of labels) data.wizard_steps.setItem(label, null, {code: label, grouplet_caption: label});
    if (field) data.wizard_step_field = field;
    const elements = {};
    labels.forEach((label, i) => {
        elements['wiz_step_' + i] = fakeElement();
        if (i) elements['wiz_conn_' + i] = fakeElement();
    });
    const grouplet = vm.runInContext('gnr_grouplet', context);
    const frameNode = {
        form: record ? {getFormData: () => record, opStatus: null} : null,
        getRelativeData: p => data[p.slice(1)],
        setRelativeData: (p, v) => {
            data[p.slice(1)] = v;
            if (p === '.step_index') grouplet.wizardUpdateStep(frameNode, v, 'Done', 'wiz');
        }
    };
    context.genro.getFrameNode = () => frameNode;
    context.genro.formById = () => stepForm;
    context.genro.nodeById = id => (elements[id] ? {domNode: elements[id]} : null);
    grouplet.wizardUpdateStep(frameNode, 0, 'Done', 'wiz');
    const state = () => labels.map((l, i) => [...elements['wiz_step_' + i].classes][0]);
    const circles = () => labels.map((l, i) => elements['wiz_step_' + i].circle.textContent);
    const connectors = () => labels.slice(1).map((l, i) => elements['wiz_conn_' + (i + 1)].classes.has('completed'));
    return {data, grouplet, state, circles, connectors};
}

test('going back keeps every step reached completed, with its tick', () => {
    const context = createContext();
    const nav = createNavigator(context);
    nav.grouplet.wizardNext(null, 'wiz');
    nav.grouplet.wizardNext(null, 'wiz');
    assert.deepEqual(nav.state(), ['completed', 'completed', 'active', 'pending']);
    nav.grouplet.wizardGoTo(null, 0, 'wiz');
    assert.equal(nav.data.step_index, 0);
    assert.equal(nav.data.wizard_reached_index, 2);
    assert.deepEqual(nav.state(), ['active', 'completed', 'completed', 'pending']);
    assert.deepEqual(nav.circles(), ['1', '✓', '✓', '4']);
    assert.deepEqual(nav.connectors(), [true, true, false]);
});

function storedRecordForm(context, record, attrs = {}) {
    const lazySaves = [];
    const form = Object.assign(context.genro.getFrameNode().form, {
        isNewRecord: () => false, getCurrentPkey: () => 'PK1', saveDisabled: () => false,
        lazySave: cb => { lazySaves.push(record.getItem('wizard_step')); cb(); }
    }, attrs);
    return {form, lazySaves};
}

test('a click on the stepper only goes back, never forward', () => {
    const context = createContext();
    const step = createForm(context, {isValid: () => true, changed: false});
    const nav = createNavigator(context, {stepForm: step.form});
    nav.grouplet.wizardNext(null, 'wiz');
    nav.grouplet.wizardNext(null, 'wiz');
    nav.grouplet.wizardGoTo(null, 0, 'wiz');
    for (const target of [0, 1, 2]) {
        nav.grouplet.wizardGoTo(null, target, 'wiz');
        assert.equal(nav.data.step_index, 0);
    }
    assert.deepEqual(nav.state(), ['active', 'completed', 'completed', 'pending']);
    nav.grouplet.wizardNext(null, 'wiz');
    assert.equal(nav.data.step_index, 1, 'forward is Next, one step at a time');
});

test('the resume field follows every step change when the record is saved, backwards too', () => {
    const context = createContext();
    const record = new context.gnr.GnrBag();
    const nav = createNavigator(context, {field: 'wizard_step', record});
    const {lazySaves} = storedRecordForm(context, record);
    nav.data.wizard_save_on_next = true;
    nav.grouplet.wizardNext(null, 'wiz');
    nav.grouplet.wizardNext(null, 'wiz');
    assert.equal(record.getItem('wizard_step'), 'three');
    nav.grouplet.wizardGoTo(null, 1, 'wiz');
    assert.equal(record.getItem('wizard_step'), 'two');
    assert.equal(nav.data.wizard_step_name, 'two');
    nav.grouplet.wizardGoTo(null, 0, 'wiz');
    assert.equal(record.getItem('wizard_step'), 'one');
    nav.grouplet.wizardNext(null, 'wiz');
    assert.equal(record.getItem('wizard_step'), 'two');
    assert.deepEqual(lazySaves, ['two', 'three', 'two', 'one', 'two']);
});

test('without a save to follow, looking back leaves the record clean', () => {
    for (const [saveOnNext, attrs] of [[null, {}], [true, {saveDisabled: () => true}],
                                       [true, {isNewRecord: () => true}]]) {
        const context = createContext();
        const record = new context.gnr.GnrBag();
        const nav = createNavigator(context, {field: 'wizard_step', record});
        const {lazySaves} = storedRecordForm(context, record, attrs);
        record.setItem('wizard_step', 'three');
        nav.data.wizard_save_on_next = saveOnNext;
        nav.data.step_index = 2;
        nav.data.wizard_reached_index = 2;
        nav.grouplet.wizardGoTo(null, 0, 'wiz');
        assert.equal(nav.data.step_index, 0);
        assert.equal(record.getItem('wizard_step'), 'three');
        assert.deepEqual(lazySaves, []);
    }
    const context = createContext();
    const record = new context.gnr.GnrBag();
    const nav = createNavigator(context, {field: 'wizard_step', record});
    record.setItem('wizard_step', 'three');
    nav.grouplet.wizardGoTo(null, 1, 'wiz');
    nav.grouplet.wizardNext(null, 'wiz');
    assert.equal(record.getItem('wizard_step'), 'three', 'only progress past the stored step is written');
    nav.grouplet.wizardNext(null, 'wiz');
    nav.grouplet.wizardNext(null, 'wiz');
    assert.equal(record.getItem('wizard_step'), 'four');
});

test('Back on a reopened record neither saves it nor writes the resume field', () => {
    const context = createContext();
    const record = new context.gnr.GnrBag();
    const nav = createNavigator(context, {field: 'wizard_step', record});
    const {lazySaves} = storedRecordForm(context, record);
    record.setItem('wizard_step', 'four');
    nav.data.wizard_save_on_next = true;
    nav.data['FORM.wizard_reopened'] = 'PK1';
    nav.data.step_index = 3;
    nav.data.wizard_reached_index = 3;
    nav.grouplet.wizardGoTo(null, 1, 'wiz');
    assert.equal(nav.data.step_index, 1);
    assert.deepEqual(lazySaves, []);
    assert.equal(record.getItem('wizard_step'), 'four');
});

test('Back during a save under way waits for it, then goes back and saves', () => {
    const context = createContext();
    const record = new context.gnr.GnrBag();
    const step = createForm(context, {changed: true, save: () => assert.fail('nothing is written during the save')});
    const nav = createNavigator(context, {stepForm: step.form, field: 'wizard_step', record});
    const watches = {};
    const {form, lazySaves} = storedRecordForm(context, record, {opStatus: 'saving'});
    form.sourceNode = {watch: (name, condition, callback) => { watches[name] = {condition, callback}; }};
    record.setItem('wizard_step', 'three');
    nav.data.wizard_save_on_next = true;
    nav.data.step_index = 2;
    nav.grouplet.wizardGoTo(null, 1, 'wiz');
    nav.grouplet.wizardGoTo(null, 0, 'wiz');
    assert.equal(nav.data.step_index, 2);
    assert.equal(record.getItem('wizard_step'), 'three');
    assert.deepEqual(Object.keys(watches), ['wizard_back'], 'the last Back replaces the pending one');
    assert.ok(!watches.wizard_back.condition());
    form.opStatus = null;
    step.form.changed = false;
    assert.ok(watches.wizard_back.condition());
    watches.wizard_back.callback();
    assert.equal(nav.data.step_index, 0);
    assert.deepEqual(lazySaves, ['one']);
});
test('Back from a step that saves on Next stores the step to resume on a saved record', () => {
    for (const [saveOnNext, isNew, expected] of [[true, false, 1], ['three', false, 1], ['one,two', false, 0],
                                                 [null, false, 0], [true, true, 0]]) {
        const context = createContext();
        const record = new context.gnr.GnrBag();
        let onReload = null;
        const step = createForm(context, {changed: true, save: kw => { onReload = kw && kw.onReload; }});
        const nav = createNavigator(context, {stepForm: step.form, field: 'wizard_step', record});
        const {lazySaves} = storedRecordForm(context, record, {isNewRecord: () => isNew});
        nav.data.wizard_save_on_next = saveOnNext;
        nav.data.step_index = 2;
        nav.data.wizard_saved_pkey = 'PK1';
        nav.grouplet.wizardGoTo(null, 0, 'wiz');
        assert.equal(nav.data.step_index, 0);
        assert.equal(lazySaves.length, 0, 'the main record waits for the step form');
        if (onReload) onReload();
        assert.deepEqual(lazySaves, expected ? ['one'] : []);
        if (expected) assert.equal(nav.data.wizard_saved_pkey, null);
    }
});
