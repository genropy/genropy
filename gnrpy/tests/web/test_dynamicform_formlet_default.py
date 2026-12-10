"""Dynamic form panes are laid out as formlets by default.

``DynamicForm.df_useFormlet`` reads the ``use_formlets_in_dynamicform`` flag of
a real ``GnrApp`` on the ``gnrtest`` instance; an explicit ``df_formlet`` on
the pane still decides for it.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from core.common import BaseGnrTest

from gnr.app.gnrapp import GnrApp
from gnr.core.gnrlang import gnrImport

ROOT = Path(__file__).resolve().parents[3]
dynamicform = gnrImport(str(ROOT / 'resources' / 'common' / 'gnrcomponents' / 'dynamicform' / 'dynamicform.py'),
                        avoidDup=True)


class TestDynamicFormFormletDefault(BaseGnrTest):

    @classmethod
    def setup_class(cls):
        super().setup_class()
        cls.app = GnrApp(cls.test_instance_name)
        cls.page = SimpleNamespace(application=cls.app)

    @pytest.fixture
    def flag(self):
        config = self.app.config
        previous = config.getAttr('experimental.gui')

        def set_flag(value):
            config.setItem('experimental.gui', None,
                           **dict(previous or {}, use_formlets_in_dynamicform=value))

        yield set_flag
        if previous is None:
            config.pop('experimental.gui')
        else:
            config.setItem('experimental.gui', None, **previous)

    def use_formlet(self, df_formlet=None):
        return dynamicform.DynamicForm.df_useFormlet(self.page, df_formlet)

    def test_instance_has_no_tag(self):
        assert self.app.experimentalValue('gui', 'use_formlets_in_dynamicform') is None

    def test_formlet_by_default(self):
        assert self.use_formlet() is True

    def test_instance_switches_back_to_formbuilder(self, flag):
        flag('false')
        assert self.use_formlet() is False

    @pytest.mark.parametrize('df_formlet', [True, False])
    def test_explicit_df_formlet_wins(self, flag, df_formlet):
        flag('false' if df_formlet else 'true')
        assert self.use_formlet(df_formlet) is df_formlet
