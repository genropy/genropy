"""Attachment urls go through sys/ep_table unless the table, the env or the main package turns it off (#2035)."""

import os
import pytest

from core.common import BaseGnrTest
from gnr.app.gnrapp import GnrApp
from gnr.core.gnrlang import gnrImport
from gnr.web.gnrdummysite import GnrDummySite


class TestAttachmentEndpointUrl(BaseGnrTest):
    @classmethod
    def setup_class(cls):
        super().setup_class()
        bootstrap = GnrApp(cls.test_instance_name)
        bootstrap.db.model.check(applyChanges=True)
        bootstrap.db.commit()
        bootstrap.db.closeConnection()
        cls.site = GnrDummySite(cls.test_instance_name)
        cls.site.config.setAttr('wsgi', external_host='http://localhost')
        cls.db = cls.site.gnrapp.db
        cls.table = cls.db.table('adm.htmltemplate_atc')
        cls.record = {'id': 'atc_endpoint_test', 'filepath': 'home:atc_endpoint_test/receipt.pdf'}

    @classmethod
    def teardown_class(cls):
        cls.db.closeConnection()
        super().teardown_class()

    @pytest.fixture
    def main_package_attributes(self, monkeypatch):
        attributes = dict(self.site.gnrapp.packages[self.site.mainpackage].attributes)
        monkeypatch.setattr(self.site.gnrapp.packages[self.site.mainpackage], 'attributes', attributes)
        return attributes

    def url(self):
        return self.table.filepath_endpoint_url(self.record)

    def test_endpoint_is_the_default(self):
        assert '/sys/ep_table/adm/htmltemplate_atc/atc_endpoint_test/get/filepath' in self.url()

    def test_table_turns_it_off(self, monkeypatch):
        monkeypatch.setitem(self.table.attributes, 'endpoint_url', False)
        assert self.url() == 'http://localhost/home:atc_endpoint_test/receipt.pdf'

    def test_env_turns_it_off(self):
        with self.db.tempEnv(atc_endpoint_url=False):
            assert '/home:' in self.url()

    @pytest.mark.parametrize('value', [False, 'false'])
    def test_main_package_turns_it_off(self, main_package_attributes, value):
        main_package_attributes['atc_endpoint_url'] = value
        assert '/home:' in self.url()

    def test_table_wins_over_the_main_package(self, monkeypatch, main_package_attributes):
        main_package_attributes['atc_endpoint_url'] = False
        monkeypatch.setitem(self.table.attributes, 'endpoint_url', True)
        assert '/sys/ep_table/' in self.url()

    def test_pdf_viewer_keeps_the_endpoint_when_turned_off(self, monkeypatch, main_package_attributes):
        main_package_attributes['atc_endpoint_url'] = False
        get_preference = self.db.application.getPreference
        monkeypatch.setattr(self.db.application, 'getPreference',
                            lambda path, pkg=None, **kwargs: True if path == 'jsPdfViewer'
                            else get_preference(path, pkg=pkg, **kwargs))
        assert '/sys/ep_table/' in self.url()


class PrintingPage:
    """The site's own page, as a user with the plain user tag asking for a print"""
    user = 'printer'
    userTags = 'user'

    def __init__(self, page):
        self._page = page

    def __getattr__(self, name):
        return getattr(self._page, name)


class TestAttachmentEndpointPrint(BaseGnrTest):
    """A print reads an attachment by its sys/ep_table url from storage, as the
    user printing it may read it; the gallery shows it as an image."""

    @classmethod
    def setup_class(cls):
        super().setup_class()
        bootstrap = GnrApp(cls.test_instance_name)
        bootstrap.db.model.check(applyChanges=True)
        bootstrap.db.commit()
        bootstrap.db.closeConnection()
        cls.site = GnrDummySite(cls.test_instance_name)
        cls.site.config.setAttr('wsgi', external_host='http://localhost')
        cls.db = cls.site.gnrapp.db
        cls.table = cls.db.table('adm.htmltemplate_atc')
        with cls.site.storageNode('site:atc_endpoint_print/logo.png').open('wb') as f:
            f.write(b'png bytes')
        template = cls.db.table('adm.htmltemplate').newrecord(name='atc endpoint print')
        cls.db.table('adm.htmltemplate').insert(template)
        attachment = cls.table.newrecord(maintable_id=template['id'], description='logo',
                                         filepath='site:atc_endpoint_print/logo.png')
        cls.table.insert(attachment)
        cls.db.commit()
        cls.template_id = template['id']
        cls.attachment = attachment

    @classmethod
    def teardown_class(cls):
        cls.table.deleteSelection(where='$maintable_id=:t', t=cls.template_id)
        cls.db.table('adm.htmltemplate').deleteSelection(where='$id=:t', t=cls.template_id)
        cls.db.commit()
        cls.site.storageNode('site:atc_endpoint_print').delete()
        cls.db.closeConnection()
        super().teardown_class()

    @pytest.fixture
    def current_page(self):
        previous = self.site.currentPage

        def use(page):
            self.site.currentPage = page
        yield use
        self.site.currentPage = previous

    @pytest.fixture
    def printing_user(self, current_page):
        current_page(PrintingPage(self.site.dummyPage))

    def url(self, pkey=None, tbl='adm/htmltemplate_atc'):
        return f'http://localhost/sys/ep_table/{tbl}/{pkey or self.attachment["id"]}/get/filepath?source_ext=png'

    def test_the_print_reads_the_endpoint_url_from_storage(self, printing_user):
        node = self.site.storageNodeFromUrl(self.url())
        assert node.fullpath == 'site:atc_endpoint_print/logo.png'
        with node.open('rb') as f:
            assert f.read() == b'png bytes'

    def test_a_dbstore_segment_is_skipped(self, printing_user):
        url = self.url().replace('/sys/', '/a_store/sys/')
        assert self.site.storageNodeFromUrl(url).fullpath == 'site:atc_endpoint_print/logo.png'

    def test_no_user_no_file(self, current_page):
        current_page(None)
        assert self.site.storageNodeFromUrl(self.url()) is None

    def test_a_record_the_table_refuses_to_load(self, printing_user, monkeypatch):
        def onLoading(record, newrecord, loadingParameters, recInfo):
            raise self.table.exception('business_logic', msg='reserved')

        monkeypatch.setattr(self.table, 'onLoading', onLoading, raising=False)
        assert self.site.storageNodeFromUrl(self.url()) is None

    def test_an_onloading_handler_refuses_too(self, printing_user, monkeypatch):
        def onLoading_readrule(record, newrecord, loadingParameters, recInfo):
            raise self.table.exception('business_logic', msg='reserved')

        monkeypatch.setattr(self.table, 'onLoading_readrule', onLoading_readrule, raising=False)
        assert self.site.storageNodeFromUrl(self.url()) is None

    def test_onloading_reads_relations_as_in_the_form(self, printing_user, monkeypatch):
        seen = []

        def onLoading(record, newrecord, loadingParameters, recInfo):
            seen.append(record['@maintable_id.name'])

        monkeypatch.setattr(self.table, 'onLoading', onLoading, raising=False)
        assert self.site.storageNodeFromUrl(self.url()).fullpath == 'site:atc_endpoint_print/logo.png'
        assert seen == ['atc endpoint print']

    def test_read_tags_the_user_lacks(self, printing_user, monkeypatch):
        monkeypatch.setitem(self.table.column('filepath').attributes, 'readTags', 'superadmin')
        assert self.site.storageNodeFromUrl(self.url()) is None

    def test_read_tags_false_needs_no_user(self, current_page, monkeypatch):
        current_page(None)
        monkeypatch.setitem(self.table.column('filepath').attributes, 'readTags', False)
        assert self.site.storageNodeFromUrl(self.url()).fullpath == 'site:atc_endpoint_print/logo.png'

    @pytest.mark.parametrize('url', [
        'http://localhost/sys/ep_table/adm/htmltemplate_atc/missing_pkey/get/filepath',
        'http://localhost/sys/ep_table/adm/no_such_table/x/get/filepath',
        'http://localhost/sys/ep_table/no_such_pkg/no_such_table/x/get/filepath',
        'http://localhost/sys/ep_table/adm/user/x/get/filepath',
        'http://localhost/sys/ep_table/adm/htmltemplate_atc/x/get/other_column',
        'http://other.host/sys/ep_table/adm/htmltemplate_atc/x/get/filepath',
    ])
    def test_not_an_attachment_file(self, printing_user, url):
        assert self.site.storageNodeFromUrl(url) is None

    def test_the_gallery_shows_an_endpoint_url_as_an_image(self):
        module = gnrImport(os.path.join(self.test_genro_root, 'resources', 'common', 'gnrcomponents',
                                        'attachmanager', 'attachmanager.py'))
        selection = self.table.query(columns='$fileurl,$description,$filepath',
                                     where='$id=:a', a=self.attachment['id']).selection()
        module.AttachGalleryView.th_applymethod(None, selection)
        cell = selection.data[0]['gallerycell']
        assert '/sys/ep_table/adm/htmltemplate_atc/' in cell
        assert 'data:image/svg+xml' not in cell
