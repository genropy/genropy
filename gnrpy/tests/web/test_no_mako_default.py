"""``no_mako`` is on by default: the root page renders from the struct template.

A real ``GnrDummySite`` on the ``gnrtest`` instance renders its dummy page
through ``GnrWebPage.rootPage``: the headless page overrides it with a bare
Bag. Mako's ``TemplateLookup`` is wrapped, not replaced, to record whether
the Mako path ran.
"""

import pytest
from mako.lookup import TemplateLookup

from core.common import BaseGnrTest

from gnr.app.gnrapp import GnrApp
from gnr.web import gnrwebpage
from gnr.web.gnrdummysite import GnrDummySite
from gnr.web.gnrwebpage import GnrWebPage


class TestNoMakoDefault(BaseGnrTest):

    @classmethod
    def setup_class(cls):
        super().setup_class()
        app = GnrApp(cls.test_instance_name)
        app.db.model.check(applyChanges=True)
        app.db.commit()
        cls.site = GnrDummySite(cls.test_instance_name, site_name=cls.test_instance_name)

    @pytest.fixture
    def mako_lookups(self, monkeypatch):
        created = []

        class RecordingLookup(TemplateLookup):
            def __init__(self, *args, **kwargs):
                created.append(kwargs.get('directories'))
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(gnrwebpage, 'TemplateLookup', RecordingLookup)
        return created

    @pytest.fixture
    def no_mako_off(self):
        config = self.site.gnrapp.config
        previous = config.getAttr('experimental.page')
        config.setItem('experimental.page', None, **dict(previous or {}, no_mako='False'))
        yield
        if previous is None:
            config.pop('experimental.page')
        else:
            config.setItem('experimental.page', None, **previous)

    def test_instance_has_no_tag(self):
        assert self.site.gnrapp.experimentalValue('page', 'no_mako') is None

    def render(self):
        return GnrWebPage.rootPage(self.site.dummyPage)

    def test_struct_template_by_default(self, mako_lookups):
        rendered = self.render()
        assert '<html' in rendered
        assert mako_lookups == []

    def test_explicit_false_goes_back_to_mako(self, mako_lookups, no_mako_off):
        rendered = self.render()
        assert '<html' in rendered
        assert len(mako_lookups) == 1
