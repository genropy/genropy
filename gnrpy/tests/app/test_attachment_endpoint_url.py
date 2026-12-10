"""Attachment urls go through sys/ep_table unless the table, the env or the main package turns it off (#2035)."""

import pytest

from core.common import BaseGnrTest
from gnr.app.gnrapp import GnrApp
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
