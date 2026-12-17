"""Template mails in the recipient's language (#2011).

adm.userobject.data_localized holds one template Bag per language code.
AdmMailService.mailParsFromUserTemplate reads the variant of the language it
is given and falls back to the base template in data when there is none.
A variant localizes the body and the subject only: every other email field
comes from the base template. The language can come from the record through
the base template's email field "language".
"""

import pytest

from gnr.app.gnrapp import GnrApp
from gnr.core.gnrbag import Bag
from gnr.web.gnrdummysite import GnrDummySite

from core.common import BaseGnrTest


TRANSLATED = 'tpl-localized-translated'
UNTRANSLATED = 'tpl-localized-untranslated'
PARTIAL = 'tpl-localized-partial'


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
        partial_base = _template('Welcome', 'Hello $username')
        partial_base['metadata.email_compiled.to_address'] = '$email'
        partial_base['metadata.email_compiled.language'] = '$locale'
        partial_localized = Bag()
        partial_localized['IT'] = Bag(dict(compiled='Ciao $username'))
        partial_localized['de'] = _template('Willkommen', None)
        partial_localized['es'] = _template('Bienvenido', Bag(dict(main='')))
        partial_localized['fr'] = _template('Bienvenue', 'Salut $username')
        partial_localized['fr.metadata.email_compiled.to_address'] = 'elsewhere@example.com'
        partial_localized['fr.metadata.email_compiled.cc_address'] = 'copy@example.com'
        userobject.insert(dict(id=PARTIAL, code='partial', objtype='template',
                               tbl='adm.user', data=partial_base,
                               data_localized=partial_localized))
        user = cls.db.table('adm.user')
        italian = user.newrecord(username='tpl_italian', email='italian@example.com',
                                 status='conf', locale='it_IT')
        user.insert(italian)
        cls.italian_id = italian['id']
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

    def _partial_pars(self, record, **kwargs):
        return self.mail.mailParsFromUserTemplate(record_id=record, template_id=PARTIAL,
                                                  from_address='sender@example.com', **kwargs)

    @pytest.mark.parametrize('language', ['IT', 'it_IT', 'it-it', ' it '])
    def test_language_is_normalized(self, language):
        pars = self._mail_pars(language, template_id=TRANSLATED)
        assert pars['subject'] == 'Benvenuto'

    def test_variant_localizes_only_body_and_subject(self):
        pars = self._partial_pars(Bag(dict(username='ada', email='ada@example.com')),
                                  language='fr')
        assert 'Salut ada' in pars['body']
        assert pars['subject'] == 'Bienvenue'
        assert pars['to_address'] == 'ada@example.com'
        assert not pars['cc_address']

    def test_variant_without_subject_keeps_the_base_one(self):
        pars = self._partial_pars(Bag(dict(username='ada', email='ada@example.com')),
                                  language='it')
        assert 'Ciao ada' in pars['body']
        assert pars['subject'] == 'Welcome'
        assert pars['to_address'] == 'ada@example.com'

    @pytest.mark.parametrize('language', ['de', 'es'])
    def test_variant_without_body_is_ignored(self, language):
        pars = self._partial_pars(Bag(dict(username='ada', email='ada@example.com')),
                                  language=language)
        assert 'Hello ada' in pars['body']
        assert pars['subject'] == 'Welcome'

    def test_language_comes_from_the_record_bag(self):
        pars = self._partial_pars(Bag(dict(username='ada', email='ada@example.com',
                                           locale='it-IT')))
        assert 'Ciao ada' in pars['body']

    def test_language_comes_from_the_stored_record(self):
        pars = self._partial_pars(self.italian_id)
        assert 'Ciao tpl_italian' in pars['body']
        assert pars['to_address'] == 'italian@example.com'

    def test_given_language_wins_over_the_record(self):
        pars = self._partial_pars(self.italian_id, language='en')
        assert 'Hello tpl_italian' in pars['body']

    def test_record_without_language_gets_the_base(self):
        pars = self._partial_pars(Bag(dict(username='ada', email='ada@example.com',
                                           locale=None)))
        assert 'Hello ada' in pars['body']
