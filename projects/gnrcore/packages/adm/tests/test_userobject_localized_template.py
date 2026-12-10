"""Template mails in the recipient's language (#2011).

adm.userobject.data_localized holds one template Bag per language code.
AdmMailService.mailParsFromUserTemplate reads the variant of the language it
is given and falls back to the base template in data when there is none.
"""

import pytest

from gnr.app.gnrapp import GnrApp
from gnr.core.gnrbag import Bag
from gnr.web.gnrdummysite import GnrDummySite

from core.common import BaseGnrTest


TRANSLATED = 'tpl-localized-translated'
UNTRANSLATED = 'tpl-localized-untranslated'


def _template(subject, body):
    tpl = Bag()
    tpl['compiled'] = body
    tpl['metadata.email_compiled.subject'] = subject
    return tpl


class TestLocalizedTemplateMail(BaseGnrTest):

    @classmethod
    def setup_class(cls):
        super().setup_class()
        bootstrap_app = GnrApp(cls.test_instance_name)
        bootstrap_app.db.model.check(applyChanges=True)
        bootstrap_app.db.commit()
        bootstrap_app.db.closeConnection()
        cls.site = GnrDummySite(cls.test_instance_name,
                                site_name=cls.test_instance_name)
        cls.db = cls.site.db
        cls.mail = cls.site.getService('mail')
        data_localized = Bag()
        data_localized['it'] = _template('Benvenuto', 'Ciao $username')
        data_localized['fr'] = Bag()
        userobject = cls.db.table('adm.userobject')
        userobject.insert(dict(id=TRANSLATED, code='translated', objtype='template',
                               tbl='adm.user',
                               data=_template('Welcome', 'Hello $username'),
                               data_localized=data_localized))
        userobject.insert(dict(id=UNTRANSLATED, code='untranslated', objtype='template',
                               tbl='adm.user',
                               data=_template('Welcome', 'Hello $username')))
        cls.db.commit()

    @classmethod
    def teardown_class(cls):
        if getattr(cls, 'db', None):
            cls.db.closeConnection()
        super().teardown_class()

    def _mail_pars(self, language, **kwargs):
        return self.mail.mailParsFromUserTemplate(record_id=Bag(dict(username='ada')),
                                                  to_address='ada@example.com',
                                                  from_address='sender@example.com',
                                                  language=language, **kwargs)

    @pytest.mark.parametrize('template_id,language,subject,body', [
        (TRANSLATED, 'it', 'Benvenuto', 'Ciao ada'),
        (TRANSLATED, 'en', 'Welcome', 'Hello ada'),
        (TRANSLATED, 'fr', 'Welcome', 'Hello ada'),
        (TRANSLATED, None, 'Welcome', 'Hello ada'),
        (UNTRANSLATED, 'it', 'Welcome', 'Hello ada'),
    ])
    def test_template_id_follows_the_language(self, template_id, language, subject, body):
        pars = self._mail_pars(language, template_id=template_id)
        assert pars['subject'] == subject
        assert body in pars['body']

    def test_template_code_follows_the_language(self):
        pars = self._mail_pars('it', template_code='translated', table='adm.user')
        assert pars['subject'] == 'Benvenuto'
        assert 'Ciao ada' in pars['body']

    def test_base_template_is_untouched(self):
        data = self.db.table('adm.userobject').readColumns(pkey=TRANSLATED, columns='$data',
                                                           bagFields=True)
        assert Bag(data)['metadata.email_compiled.subject'] == 'Welcome'
