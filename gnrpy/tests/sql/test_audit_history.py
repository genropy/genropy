"""audit='external': the helpers of audit.event used by the history palettes.

The events are written at the commit of each ORM write.

The writes run on table audit_test.audited_item of the test_invoice_audit
instance (caption field code, Bag column details); PostgreSQL only.
"""

import pytest

from gnr.app.gnrapp import AuthTagStruct
from gnr.core.gnrbag import Bag
from gnr.sql.gnrsqlmigration import SqlMigrator

from .conftest import _db_pg


@pytest.fixture(scope='module')
def db(request):
    for db in _db_pg(request, 'postgres', instance='test_invoice_audit'):
        migrator = SqlMigrator(db)
        migrator.prepareMigrationCommands()
        migrator.applyChanges()
        yield db


def details(city):
    bag = Bag()
    bag.setItem('address.city', city)
    bag.setItem('note', 'first')
    return bag


def insert(db, code, city='Milano'):
    record = dict(code=code, description='first', details=details(city))
    db.table('audit_test.audited_item').insert(record)
    db.commit()
    return record['id']


def update_events(db, pkey):
    return db.table('audit.event').query(columns='$data', where="$record_pkey = :pkey AND $op = 'U'",
                                         pkey=pkey, order_by='$event_id').fetch()


def test_hidden_columns_are_system_fields_and_pkey(db):
    hidden = db.table('audit.event').displayHiddenColumns('audit_test.audited_item')
    assert {'id', '__ins_ts', '__version'} <= hidden
    assert 'code' not in hidden and 'details' not in hidden


def test_changed_paths_of_an_update(db):
    tbl = db.table('audit_test.audited_item')
    pkey = insert(db, 'P1')
    with tbl.recordToUpdate(pkey) as rec:
        rec['description'] = 'second'
    db.commit()
    with tbl.recordToUpdate(pkey) as rec:
        rec['details'] = details('Roma')
    db.commit()
    eventtbl = db.table('audit.event')
    changes = [eventtbl.changedPaths('audit_test.audited_item', row['data']) for row in update_events(db, pkey)]
    assert changes == [['description'], ['details.address.city']]


def test_captions_from_the_table_and_from_the_last_state(db):
    tbl = db.table('audit_test.audited_item')
    alive = insert(db, 'C1')
    deleted = insert(db, 'C2')
    with tbl.recordToUpdate(deleted) as rec:
        rec['code'] = 'C2b'
    db.commit()
    tbl.delete(tbl.record(deleted, mode='dict'))
    db.commit()
    captions = db.table('audit.event').recordCaptions('audit_test.audited_item', [alive, deleted, 'nohistory'])
    assert captions == {alive: 'C1', deleted: 'C2b'}


def test_the_package_declares_the_default_history_tag(db):
    package = db.application.packages['audit']
    assert package.attributes['history_tags'] == 'auditHistory'
    root = AuthTagStruct.makeRoot()
    package.packageTags(root.branch('audit'))
    codes = [node.attr.get('code') for path, node in root.getIndex() if node.attr.get('tag') == 'authTag']
    assert codes == ['auditHistory']


def test_the_history_needs_the_history_tags(db):
    package = db.application.packages['audit']
    assert package.historyAllowed('user,auditHistory')
    assert not package.historyAllowed('user,admin,superadmin')
    assert not package.historyAllowed(None)


def test_an_instance_sets_its_own_history_tags(db, monkeypatch):
    package = db.application.packages['audit']
    monkeypatch.setitem(package.attributes, 'history_tags', 'auditor,superadmin')
    assert package.historyAllowed('user,superadmin')
    assert not package.historyAllowed('user,auditHistory')


TBL = 'audit_test.audited_item'


def history(db, pkey):
    eventtbl = db.table('audit.event')
    events = eventtbl.recordHistory(TBL, pkey)
    return dict((event['op'], row) for event, row in zip(events, eventtbl.displayEvents(TBL, events)))


def test_an_update_shows_labels_and_values_before_and_after(db):
    tbl = db.table(TBL)
    pkey = insert(db, 'D1')
    with tbl.recordToUpdate(pkey) as rec:
        rec['description'] = 'second'
        rec['details'] = details('Roma')
    db.commit()
    rows = history(db, pkey)
    assert sorted(rows['U']['changes']) == [('Description', 'first', 'second'),
                                            ('Details: address.city', 'Milano', 'Roma')]
    assert dict(rows['A']['state'])['Description'] == 'first'
    assert dict(rows['U']['state'])['Description'] == 'second'
    assert not {'id', '__ins_ts'} & set(dict(rows['U']['state']))


def test_a_cleared_field_and_a_removed_node_have_an_empty_after(db):
    tbl = db.table(TBL)
    pkey = insert(db, 'D2')
    with tbl.recordToUpdate(pkey) as rec:
        rec['description'] = None
        rec['details'] = Bag(dict(note='first'))
    db.commit()
    changes = dict((label, (before, after)) for label, before, after in history(db, pkey)['U']['changes'])
    assert changes == {'Description': ('first', ''), 'Details: address': ('city: Milano', '')}


def test_a_delete_shows_the_record_before_it(db):
    tbl = db.table(TBL)
    pkey = insert(db, 'D3')
    tbl.delete(tbl.record(pkey, mode='dict'))
    db.commit()
    deleted = history(db, pkey)['D']
    assert deleted['changes'] == [] and dict(deleted['state'])['Code'] == 'D3'


def test_codes_booleans_and_foreign_keys_read_as_in_their_fields(db, monkeypatch):
    eventtbl = db.table('audit.event')
    description = db.table(TBL).column('description')
    monkeypatch.setitem(description.attributes, 'values', 'a:[!![en]Open],b:Closed')
    state = Bag(dict(description='a,b', code='X1'))
    assert eventtbl.displayValue(TBL, 'description', state, {}) == 'Open, Closed'
    assert eventtbl.displayValue(TBL, 'description', Bag(dict(description='z')), {}) == 'z'
    assert eventtbl.displayValue(TBL, 'amount', Bag(dict(amount=True)), {}) == 'Yes'
    assert eventtbl.displayValue(TBL, 'code', state, dict(code=dict(X1='The caption'))) == 'The caption'
    assert eventtbl.displayValue(TBL, 'code', state, dict(code={})) == '(not available)'


def test_related_captions_come_from_the_related_table(db):
    customer = db.table('invc.customer').query(columns='$id,$account_name', limit=1).fetch()[0]
    captions = db.table('audit.event').relatedCaptions('invc.invoice',
                                                       [Bag(dict(customer_id=customer['id'])), Bag()])
    assert captions == dict(customer_id={customer['id']: customer['account_name']})


def test_without_a_read_rule_every_record_is_readable(db):
    assert db.table('audit.event').readablePkeys(TBL, ['one', 'deleted']) == {'one', 'deleted'}


def test_a_loading_hook_closes_its_records_and_the_deleted_ones(db, monkeypatch):
    tbl = db.table(TBL)
    opened, closed, deleted = insert(db, 'R1'), insert(db, 'R2'), insert(db, 'R3')
    tbl.delete(tbl.record(deleted, mode='dict'))
    db.commit()

    def onLoading_rule(record, newrecord, loadingParameters, recInfo):
        if record['code'] == 'R2':
            raise tbl.exception('business_logic', msg='closed')
    monkeypatch.setattr(tbl, 'onLoading_rule', onLoading_rule, raising=False)
    assert tbl.historyReadablePkeys([opened, closed, deleted]) == {opened}


def test_an_env_condition_closes_the_records_it_hides(db):
    tbl = db.table(TBL)
    opened, closed = insert(db, 'E1'), insert(db, 'E2')
    with db.tempEnv(env_audit_test_audited_item_condition_rule="$code='E1'"):
        assert tbl.historyReadablePkeys([opened, closed]) == {opened}


def test_a_partition_closes_the_records_of_the_others(db, monkeypatch):
    tbl = db.table(TBL)
    opened, closed = insert(db, 'P01'), insert(db, 'P02')
    monkeypatch.setitem(tbl.attributes, 'partition_code', 'code')
    with db.tempEnv(current_code='P01'):
        assert tbl.historyReadablePkeys([opened, closed]) == {opened}


def test_a_logically_deleted_record_is_still_asked(db, monkeypatch):
    tbl = db.table(TBL)
    pkey = insert(db, 'L1')
    with tbl.recordToUpdate(pkey) as rec:
        rec['__del_ts'] = rec['__ins_ts']
    db.commit()
    monkeypatch.setattr(tbl, 'onLoading_rule', lambda *args: None, raising=False)
    assert tbl.historyReadablePkeys([pkey]) == {pkey}
