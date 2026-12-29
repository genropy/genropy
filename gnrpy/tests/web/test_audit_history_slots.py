"""An explicitly configured history slot builds the audit history only for the history tags.

A toolbar listing ``tableAudit`` or ``form_audit`` reaches the slot handlers
of th_view/th_form directly, outside the default slots filtered by tag: the
check has to live in the palettes they build, or the event list of
``audit.event`` is loaded for any user. What the palettes then read follows
the record: its content goes only to who may read it.

Built for real on a GnrDummySite over a postgres instance with the audit
package and table audit_test.audited_item (audit='external') of the
test_invoice project; postgres because the audit package is postgres only.
"""

import inspect
import os

import pytest

from core.common import BaseGnrTest
from sql.common import get_pg_config

from gnr.app.gnrapp import GnrApp
from gnr.core.gnrbag import Bag
from gnr.dev.makers.instance import InstanceMaker
from gnr.web.gnrdummysite import GnrDummySite
from gnr.web.gnrwebpage import GnrUserNotAllowed
from gnr.web.gnrwebstruct import GnrDomSrc_dojo_11
from gnr.sql.gnrsqlmigration import SqlMigrator
from gnr.sql.gnrsqltable import GnrSqlBusinessLogicException

INSTANCE = 'audit_history_slots'
PACKAGES = ('gnrcore:sys', 'gnrcore:adm', 'gnrcore:audit', 'test_invoice:audit_test')
SLOTS = 'tableAudit,form_audit'
EVENT_KINDS_BASE = ('!![en]Inserted', '!![en]Modified', '!![en]Deleted', '!![en]Initial state')


def struct_nodes(struct):
    for node in struct.nodes:
        yield node
        if isinstance(node.value, Bag):
            yield from struct_nodes(node.value)


class TestAuditHistorySlots(BaseGnrTest):

    @classmethod
    def setup_class(cls):
        super().setup_class()
        cls.pg_instance = None
        cls.app = None
        try:
            cls._build_site()
        except BaseException:
            cls.teardown_class()
            raise

    @classmethod
    def _build_site(cls):
        pg_conf, cls.pg_instance = get_pg_config()
        pg_conf.pop('database', None)
        cls.dbname = '%s_%s' % (INSTANCE, os.getpid())
        base_path = os.path.join(cls.tmp_conf_dir, INSTANCE, 'instances')
        InstanceMaker(INSTANCE, base_path=base_path).do()
        config_path = os.path.join(base_path, INSTANCE, 'config', 'instanceconfig.xml')
        config = Bag(config_path)
        config.setItem('db', None, implementation='postgres', dbname=cls.dbname, **pg_conf)
        config.setItem('packages', None)
        for pkg in PACKAGES:
            config.setItem('packages.%s' % pkg.replace(':', '_'), None, pkgcode=pkg)
        config.toXml(config_path, typevalue=False, pretty=True)
        cls.app = GnrApp(INSTANCE)
        migrator = SqlMigrator(cls.app.db)
        migrator.prepareMigrationCommands()
        migrator.applyChanges()
        cls.app.db.commit()
        cls.site = GnrDummySite(INSTANCE, site_name=INSTANCE)

    @classmethod
    def teardown_class(cls):
        try:
            if getattr(cls, 'app', None) is not None:
                site = getattr(cls, 'site', None)
                if site is not None:
                    site.db.closeConnection()
                cls.app.db.closeConnection()
                cls.app.db.dropDb(cls.dbname)
        finally:
            if getattr(cls, 'pg_instance', None) is not None:
                cls.pg_instance.stop()
            super().teardown_class()

    def build_slots(self, tags):
        page = self.site.dummyPage
        page.avatar = self.site.gnrapp.makeAvatar(user='slot_tester', user_id='slot_tester',
                                                  tags=tags, group_code=None)
        page.mixinComponent('th/th:TableHandler')
        root = GnrDomSrc_dojo_11.makeRoot(page)
        page._root = root
        previous_page = self.site.currentPage
        # the grid struct reads the saved views of the user asking for it
        self.site.currentPage = page
        try:
            frame = root.framePane(frameCode='items', table='audit_test.audited_item', th_root='items')
            frame.top.slotToolbar(SLOTS)
        finally:
            self.site.currentPage = previous_page
        return page, list(struct_nodes(root))

    def test_component_under_test(self):
        page, nodes = self.build_slots('user,auditHistory')
        component_file = inspect.getsourcefile(page.audit_tableHistoryPalette)
        assert component_file == os.path.join(self.test_genro_root, 'projects', 'gnrcore', 'packages',
                                              'audit', 'resources', 'audit_components.py')

    def test_the_history_tags_build_the_palettes(self):
        page, nodes = self.build_slots('user,auditHistory')
        palettes = [node.attr['paletteCode'] for node in nodes if node.attr.get('tag') == 'PalettePane']
        assert 'items_tableHistory' in palettes
        assert 'items_recordHistory' in palettes
        event_grids = [node.attr['nodeId'] for node in nodes
                       if node.attr.get('tag') == 'NewIncludedView' and node.attr.get('table') == 'audit.event']
        assert 'V_items_tableHistory_th_grid' in event_grids
        stores = [node.attr['nodeId'] for node in nodes
                  if node.attr.get('tag') == 'SelectionStore' and node.attr.get('table') == 'audit.event']
        assert 'V_items_tableHistory_th_grid_store' in stores
        record_grids = [node.attr.get('nodeId') for node in nodes
                        if node.attr.get('frameCode') == 'items_recordHistory_events'
                        and str(node.attr.get('tag')).lower() == 'newincludedview']
        assert record_grids == ['items_recordHistory_events_grid']

    def test_without_the_history_tags_nothing_is_built(self):
        page, nodes = self.build_slots('user,admin,superadmin')
        assert [(node.label, node.attr.get('tag')) for node in nodes] == [
            ('FramePane_0', 'FramePane'), ('top', 'autoslot'), ('bar', 'slotBar'),
            ('tableAudit', 'slot'), ('form_audit', 'slot')]

    @pytest.fixture
    def page(self):
        page, nodes = self.build_slots('user,auditHistory')
        self.site.currentPage = page
        yield page
        self.site.currentPage = None

    @pytest.fixture
    def pkey(self, page):
        tbl = page.db.table('audit_test.audited_item')
        record = dict(code='W1', description='first')
        tbl.insert(record)
        page.db.commit()
        with tbl.recordToUpdate(record['id']) as rec:
            rec['description'] = 'second'
        page.db.commit()
        return record['id']

    @pytest.fixture
    def closed(self, page, monkeypatch):
        tbl = page.db.table('audit_test.audited_item')

        def onLoading_rule(record, newrecord, loadingParameters, recInfo):
            raise tbl.exception('business_logic', msg='closed')
        monkeypatch.setattr(tbl, 'onLoading_rule', onLoading_rule, raising=False)

    def event_list(self, page, pkey, resource='ViewTableHistory'):
        page.mixinComponent('tables/event/th_event:%s' % resource, pkg='audit')
        # a call may ask for the content: the list never gives it
        selection = page.th_selectmethod(tblobj=page.db.table('audit.event'), table='audit.event',
                                         columns='$event_id,$data', condition='$record_pkey=:p', p=pkey,
                                         order_by='$event_id')
        return selection.output('dictlist')

    def first_event(self, page, pkey):
        with page.application.packages['audit'].historyOpened():
            return page.db.table('audit.event').query(columns='*', where='$record_pkey=:p', p=pkey).fetch()[0]

    def test_the_record_history_shows_before_and_after(self, page, pkey):
        rows = list(page.audit_recordHistory('audit_test.audited_item', pkey).values())
        assert [row['op'] for row in rows] == ['A', 'U']
        assert rows[1]['changes'] == 'Description' and not rows[1]['reserved']
        assert '>first<' in rows[1]['changes_html'] and '>second<' in rows[1]['changes_html']
        detail = page.audit_eventDetail(rows[1]['event_id'])
        assert detail['changes_html'] == rows[1]['changes_html']

    def test_a_closed_record_shows_who_and_when_only(self, page, pkey, closed):
        rows = list(page.audit_recordHistory('audit_test.audited_item', pkey).values())
        for row in rows + [page.audit_eventDetail(rows[1]['event_id'])]:
            assert row['reserved'] and row['ts']
            assert not (row['changes'] or row['changes_html'] or row['state_html'])

    @pytest.mark.parametrize('resource', ['View', 'ViewTableHistory'])
    def test_the_lists_never_send_the_data(self, page, pkey, resource):
        rows = self.event_list(page, pkey, resource)
        assert [(row['caption'], row['changes'], row['data']) for row in rows] == [
            ('W1', '', None), ('W1', 'Description', None)]

    def test_the_table_list_hides_a_closed_record(self, page, pkey, closed):
        assert [(row['caption'], row['changes'], row['data']) for row in self.event_list(page, pkey)] == [
            ('(reserved)', '', None)] * 2

    def test_the_event_record_is_loaded_only_by_who_reads_its_record(self, page, pkey, monkeypatch):
        eventtbl = page.db.table('audit.event')
        event = self.first_event(page, pkey)
        assert eventtbl.recordIsLoadable(event)
        monkeypatch.setattr(eventtbl.db.table('audit_test.audited_item'), 'historyReadablePkeys',
                            lambda pkeys: set())
        assert not eventtbl.recordIsLoadable(event)

    def test_without_the_history_tags_nothing_is_read(self, page, pkey):
        eventtbl = page.db.table('audit.event')
        event = self.first_event(page, pkey)
        reader, nodes = self.build_slots('user,admin,superadmin')
        self.site.currentPage = reader
        reader.mixinComponent('audit_components:AuditHistory')
        with pytest.raises(GnrUserNotAllowed):
            reader.audit_recordHistory('audit_test.audited_item', pkey)
        with pytest.raises(GnrUserNotAllowed):
            reader.audit_eventDetail(event['event_id'])
        with pytest.raises(GnrUserNotAllowed):
            self.event_list(reader, pkey)
        with pytest.raises(GnrSqlBusinessLogicException):
            eventtbl.onLoading(event, False, {}, {})

    def test_the_kind_of_event_reads_in_italian(self, page, pkey):
        localizer = self.app.localizer
        assert [localizer.translate(text, language='it') for text in EVENT_KINDS_BASE] == [
            'Inserito', 'Modificato', 'Cancellato', 'Stato iniziale']

    @pytest.mark.parametrize('table', ['audit.queue', 'audit.record_state'])
    def test_a_page_never_loads_the_internal_tables(self, page, table):
        with pytest.raises(GnrSqlBusinessLogicException):
            page.db.table(table).onLoading(Bag(), False, {}, {})

    @pytest.mark.parametrize('table', ['audit.event', 'audit.queue', 'audit.record_state'])
    def test_a_page_selects_nothing_whatever_its_call_asks(self, page, pkey, table):
        tbl = page.db.table(table)
        with page.db.tempEnv(**{'env_%s_condition_any' % table.replace('.', '_'): 'TRUE'}):
            assert tbl.query().count() == 0
            assert tbl.query(ignorePartition=True, subtable='*').count() == 0
        self.site.currentPage = None
        assert table == 'audit.queue' or tbl.query().count() > 0
