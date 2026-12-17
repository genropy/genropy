"""GenroApp device login: registration, signed login, connection tags and the admin policy.

The keys are real P-256 keys made with ``cryptography``, as the Secure Enclave makes them.
The login component is loaded by path as in ``test_login_checked_avatar.py``; the
``adm`` users and devices live on a ``test_invoice`` sqlite database.
"""
import base64
import hashlib
import os
import types
from datetime import date

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from gnr.core.gnrbag import Bag
from gnr.web import gnrgenroapp

from test_login_checked_avatar import _AppPage, _Application, _bind, _login
from test_login_checked_avatar import setup_module, teardown_module  # noqa: F401

ORIGIN = 'https://app.test'

LOGIN_METHODS = ('login_checkAvatar', 'login_setChecked', 'login_isChecked', 'login_doLogin',
                 'login_setSelectedRootenv', 'login_completeRootEnv', 'login_selectableGroups',
                 'login_require2fa', 'login_canSetWorkdate', 'login_deviceChecked', 'login_ticketChecked', 'login_setTicket', 'login_ticketLogin', 'login_deviceRegistration',
                 'login_deviceOrigin', 'login_setDevice', 'login_popChallenge', 'login_deviceChallenge',
                 'login_deviceLogin', 'login_deviceRegister', 'login_newWindow', 'login_enforceWorkdate',
                 'login_genroappDevice', 'login_checkGenroappDevice', 'login_externalChecked', 'login_setExternal')


class _Key(object):
    def __init__(self):
        self.private = ec.generate_private_key(ec.SECP256R1())
        der = self.private.public_key().public_bytes(serialization.Encoding.DER,
                                                     serialization.PublicFormat.SubjectPublicKeyInfo)
        self.public_key = base64.b64encode(der).decode()
        self.key_id = base64.urlsafe_b64encode(hashlib.sha256(der).digest()).rstrip(b'=').decode()

    def sign(self, user, challenge, origin=ORIGIN):
        data = '\n'.join(('genroapp-device-v1', origin, user, challenge)).encode()
        return base64.b64encode(self.private.sign(data, ec.ECDSA(hashes.SHA256()))).decode()

    def confirm(self, user, challenge, text, origin=ORIGIN):
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b'=').decode()
        data = '\n'.join(('genroapp-confirm-v1', origin, user, challenge, digest)).encode()
        return base64.b64encode(self.private.sign(data, ec.ECDSA(hashes.SHA256()))).decode()


class _DevicePage(_AppPage):
    """A page whose login goes through: the onAuthenticating hook of ``hook_tags``
    rewrites user_local_tags, as a package hook may do."""
    request = types.SimpleNamespace(host_url=ORIGIN + '/')
    workdate = date.today()
    language = 'en'
    hook_tags = None

    def setInClientData(self, *args, **kwargs):
        pass

    def callPackageHooks(self, method, *args, **kwargs):
        if method == 'onAuthenticating' and self.hook_tags is not None:
            kwargs['rootenv']['user_local_tags'] = self.hook_tags
        return {}

    def doLogin(self, login=None, rootenv=None, **kwargs):
        self.do_login_kwargs = kwargs
        self.avatar = self.application.getAvatar(login['user'], authenticate=False)
        self.callPackageHooks('onAuthenticating', self.avatar, rootenv=rootenv)
        login['error'] = None


def _page(application):
    return _bind(_DevicePage(application), *LOGIN_METHODS)


@pytest.fixture(scope='module')
def application(tmp_path_factory):
    app = _Application('test_invoice', db_attrs=dict(
        implementation='sqlite',
        dbname=os.path.join(tmp_path_factory.mktemp('login_device'), 'testing'),
    ))
    db = app.db
    db.model.check(applyChanges=True)
    db.table('adm.group').insert(dict(code='DVMAIN', description='Main'))
    for username in ('dv_alice', 'dv_bob', 'dv_admin'):
        db.table('adm.user').insert(dict(username=username, md5pwd='secret', status='conf',
                                         email=f'{username}@test.local', group_code='DVMAIN',
                                         avatar_secret_2fa=None))
    db.commit()
    app.config.setItem('experimental.login', None, genroapp_device='true')
    return app


@pytest.fixture
def switch_off(application):
    application.config.setAttr('experimental.login', genroapp_device=None)
    yield
    application.config.setAttr('experimental.login', genroapp_device='true')


@pytest.fixture
def genroapp(application):
    """Set the adm GenroApp preferences; they are cleared after the test."""
    preference = application.db.table('adm.preference')

    def setter(**values):
        preference.setPreference('general.genroapp', Bag(values), pkg='adm')
    yield setter
    preference.setPreference('general.genroapp', Bag(), pkg='adm')


def _register(application, user, verification='biometry'):
    """A password login on a new page, then the registration of a new key."""
    page = _page(application)
    page.login_checkAvatar(user=user, password='secret')
    key = _Key()
    challenge = page.login_deviceChallenge()
    assert page.login_deviceRegister(key_id=key.key_id, public_key=key.public_key, alg='ES256',
                                      device_name='Mac di prova', platform='macos',
                                      verification=verification, signature=key.sign(user, challenge)) is True
    return key


def _device_login(application, key, user, origin=ORIGIN):
    page = _page(application)
    challenge = page.login_deviceChallenge()
    return page, page.login_deviceLogin(key_id=key.key_id, user=user, signature=key.sign(user, challenge, origin))


def _tags(page):
    """The connection tags the login stored for the connection and for the page."""
    connection_tags = page.connectionStore().getItem('defaultRootenv.user_local_tags')
    assert page.pageStore().getItem('rootenv.user_local_tags') == connection_tags
    return connection_tags


def test_registration_stores_the_key(application):
    key = _register(application, 'dv_alice', 'user_presence')
    row = application.db.table('adm.user_device').query(
        columns='$alg,$verification,$device_name,@user_id.username AS username',
        where='$key_id=:k', k=key.key_id).fetch()[0]
    assert (row['alg'], row['verification'], row['device_name'], row['username']) == \
        ('ES256', 'user_presence', 'Mac di prova', 'dv_alice')


def test_registration_needs_a_checked_login(application):
    page = _page(application)
    key = _Key()
    challenge = page.login_deviceChallenge()
    assert page.login_deviceRegister(key_id=key.key_id, public_key=key.public_key, alg='ES256',
                                     verification='biometry', signature=key.sign('dv_alice', challenge)) is None


@pytest.mark.parametrize('field,value', [('alg', 'RS256'), ('verification', 'face'), ('key_id', 'forged')])
def test_registration_refuses_what_the_contract_does_not_allow(application, field, value):
    page = _page(application)
    page.login_checkAvatar(user='dv_alice', password='secret')
    key = _Key()
    challenge = page.login_deviceChallenge()
    kwargs = dict(key_id=key.key_id, public_key=key.public_key, alg='ES256', verification='biometry',
                  signature=key.sign('dv_alice', challenge))
    kwargs[field] = value
    assert page.login_deviceRegister(**kwargs) is None


@pytest.mark.parametrize('verification', ['biometry', 'user_presence'])
def test_a_signed_login_proves_only_the_key_possession(application, genroapp, verification):
    """The client declares the verification: a key declared biometry gets _DEVICE_, never _BIOMETRIC_."""
    key = _register(application, 'dv_alice', verification)
    page, result = _device_login(application, key, 'dv_alice')
    assert result['user'] == 'dv_alice' and result['mode'] == 'password'
    page.login_checkAvatar(user='dv_alice', password='secret')
    page.login_doLogin(rootenv=Bag(), login=_login('dv_alice', 'DVMAIN'))
    assert _tags(page) == '_DEVICE_'
    assert page.do_login_kwargs.get('authenticate') is None


def test_the_biometric_tag_never_comes_from_a_hook(application, genroapp):
    key = _register(application, 'dv_alice', 'biometry')
    page, result = _device_login(application, key, 'dv_alice')
    page.hook_tags = 'SEDE_A,_BIOMETRIC_'
    page.login_checkAvatar(user='dv_alice', password='secret')
    page.login_doLogin(rootenv=Bag(), login=_login('dv_alice', 'DVMAIN'))
    assert _tags(page) == 'SEDE_A,_DEVICE_'


def test_password_login_has_no_device_tag(application, genroapp):
    page = _page(application)
    page.login_checkAvatar(user='dv_bob', password='secret')
    page.login_doLogin(rootenv=Bag(dict(user_local_tags='_DEVICE_')), login=_login('dv_bob', 'DVMAIN'))
    assert not _tags(page)


def test_password_login_drops_the_server_tags_of_a_hook(application, genroapp):
    """A hook writes both server tags on a password login: the connection and the page keep its other tags only."""
    page = _page(application)
    page.hook_tags = 'SEDE_A,_DEVICE_,_BIOMETRIC_'
    page.login_checkAvatar(user='dv_bob', password='secret')
    page.login_doLogin(rootenv=Bag(), login=_login('dv_bob', 'DVMAIN'))
    assert _tags(page) == 'SEDE_A'


def test_signature_mode_logs_in_without_password(application, genroapp):
    genroapp(login_mode='signature')
    key = _register(application, 'dv_alice')
    page, result = _device_login(application, key, 'dv_alice')
    assert result['mode'] == 'signature'
    assert page.login_checkAvatar(user='dv_alice', password='')['avatar.user'] == 'dv_alice'
    page.login_doLogin(rootenv=Bag(), login=_login('dv_alice', 'DVMAIN'))
    assert page.do_login_kwargs['authenticate'] is False


def test_password_mode_still_asks_the_password(application, genroapp):
    key = _register(application, 'dv_alice')
    page, result = _device_login(application, key, 'dv_alice')
    assert not page.login_checkAvatar(user='dv_alice', password='')['avatar']


def test_the_signature_names_only_its_user(application, genroapp):
    genroapp(login_mode='signature')
    key = _register(application, 'dv_alice')
    page, result = _device_login(application, key, 'dv_alice')
    assert not page.login_checkAvatar(user='dv_bob', password='')['avatar']


@pytest.mark.parametrize('case', ['other_user', 'other_origin', 'revoked'])
def test_device_login_refused(application, case):
    key = _register(application, 'dv_alice')
    user, origin = 'dv_alice', ORIGIN
    if case == 'other_user':
        user = 'dv_bob'
    elif case == 'other_origin':
        origin = 'https://evil.test'
    else:
        tbl = application.db.table('adm.user_device')
        row = tbl.query(columns='$id,$user_id', where='$key_id=:k', k=key.key_id).fetch()[0]
        with application.db.tempEnv(user_id=row['user_id']):
            tbl.revokeDevice(pkey=row['id'])
        application.db.commit()
    page, result = _device_login(application, key, user, origin)
    assert result is None
    assert page.login_deviceChecked(user) is None


def test_challenge_is_single_use(application):
    key = _register(application, 'dv_alice')
    page = _page(application)
    challenge = page.login_deviceChallenge()
    signature = key.sign('dv_alice', challenge)
    assert page.login_deviceLogin(key_id=key.key_id, user='dv_alice', signature=signature)
    assert page.login_deviceLogin(key_id=key.key_id, user='dv_alice', signature=signature) is None


def test_expired_challenge_is_refused(application):
    key = _register(application, 'dv_alice')
    page = _page(application)
    challenge = page.login_deviceChallenge()
    with page.pageStore() as ps:
        ps.setItem('login_device_challenge.expires', 0)
    assert page.login_deviceLogin(key_id=key.key_id, user='dv_alice',
                                  signature=key.sign('dv_alice', challenge)) is None


def test_revoke_of_another_user_device_is_refused(application):
    key = _register(application, 'dv_alice')
    db = application.db
    alice_device = db.table('adm.user_device').query(columns='$id', where='$key_id=:k', k=key.key_id).fetch()[0]
    bob_id = db.table('adm.user').readColumns(columns='$id', where='$username=:u', u='dv_bob')
    with pytest.raises(Exception, match='another user'):
        with db.tempEnv(user_id=bob_id):
            db.table('adm.user_device').revokeDevice(pkey=alice_device['id'])


def test_policy_requires_registration_for_a_user_without_devices(application, genroapp):
    genroapp(required='all')
    page = _page(application)
    result = page.login_checkAvatar(user='dv_bob', password='secret')
    assert result['avatar.device_registration'] == 'required'
    assert page.login_doLogin(rootenv=Bag(), login=_login('dv_bob', 'DVMAIN')) == \
        {'error': '!![en]This user must log in with GenroApp'}


def test_policy_registration_then_login_goes_through(application, genroapp):
    genroapp(required='all')
    page = _page(application)
    page.login_checkAvatar(user='dv_admin', password='secret')
    key = _Key()
    challenge = page.login_deviceChallenge()
    assert page.login_deviceRegister(key_id=key.key_id, public_key=key.public_key, alg='ES256',
                                     verification='biometry', signature=key.sign('dv_admin', challenge))
    page.login_doLogin(rootenv=Bag(), login=_login('dv_admin', 'DVMAIN'))
    assert _tags(page) == '_DEVICE_'


def test_policy_refuses_password_to_a_user_with_a_device(application, genroapp):
    _register(application, 'dv_alice')
    genroapp(required='all')
    result = _page(application).login_checkAvatar(user='dv_alice', password='secret')
    assert result['login_error_msg'] == '!![en]Log in with GenroApp from your registered computer'


def test_policy_without_required_tags_offers_registration(application, genroapp):
    genroapp(required='tags', required_tags='nobody_has_this')
    result = _page(application).login_checkAvatar(user='dv_bob', password='secret')
    assert result['avatar.device_registration'] == 'offer'


def _new_window(application, connection_tags, sent_tags, hook_tags=None):
    page = _page(application)
    page.hook_tags = hook_tags
    page.avatar = types.SimpleNamespace(as_dict=lambda: {}, user_tags='')
    page.connectionStore().setItem('defaultRootenv', Bag(dict(user_local_tags=connection_tags)))
    page.login_newWindow(rootenv=Bag(dict(user_local_tags=sent_tags, workdate=None)))
    return page.pageStore().getItem('rootenv.user_local_tags')


def test_new_window_ignores_the_tags_sent_by_the_client(application):
    assert _new_window(application, '_DEVICE_', '_DEVICE_,_BIOMETRIC_,admin') == '_DEVICE_'


def test_new_window_keeps_the_hook_tags_and_the_device_tags(application):
    assert _new_window(application, 'SEDE_A,_DEVICE_,_BIOMETRIC_', '_BIOMETRIC_',
                       hook_tags='SEDE_B,_BIOMETRIC_') == 'SEDE_B,_DEVICE_'


def test_device_tags_survive_a_hook_that_rewrites_the_tags(application, genroapp):
    key = _register(application, 'dv_alice', 'biometry')
    page, result = _device_login(application, key, 'dv_alice')
    page.hook_tags = 'SEDE_A'
    page.login_checkAvatar(user='dv_alice', password='secret')
    page.login_doLogin(rootenv=Bag(), login=_login('dv_alice', 'DVMAIN'))
    assert _tags(page) == 'SEDE_A,_DEVICE_'


def test_switch_off_leaves_the_login_unchanged(application, genroapp, switch_off):
    genroapp(required='all')
    page = _page(application)
    result = page.login_checkAvatar(user='dv_bob', password='secret')
    assert result['avatar.user'] == 'dv_bob'
    assert result['avatar.device_registration'] is None
    page.login_doLogin(rootenv=Bag(), login=_login('dv_bob', 'DVMAIN'))
    assert page.do_login_kwargs.get('authenticate') is None
    with pytest.raises(Exception, match='not enabled'):
        page.login_deviceChallenge()
    assert _new_window(application, '_DEVICE_', 'admin') == 'admin'


def test_device_list_shows_only_the_devices_of_the_logged_user(application):
    key = _register(application, 'dv_admin')
    db = application.db
    users = db.table('adm.user')
    admin_id = users.readColumns(columns='$id', where='$username=:u', u='dv_admin')
    bob_id = users.readColumns(columns='$id', where='$username=:u', u='dv_bob')
    tbl = db.table('adm.user_device')
    with db.tempEnv(user_id=admin_id):
        assert key.key_id in [tbl.readColumns(columns='$key_id', pkey=pkey) for pkey in tbl.userDevices().keys()]
    with db.tempEnv(user_id=bob_id):
        assert not tbl.userDevices()


@pytest.fixture
def xml_user(application):
    """``dv_xml``, a user of ``xml_auth``: its ``user_id`` is its username, with no row in ``adm.user``."""
    application.config.setItem('authentication.xml_auth', None, defaultTags='user,xml')
    application.config.setItem('authentication.xml_auth.dv_xml', None, pwd='secret', tags='admin,user')
    yield 'dv_xml'
    application.config.popNode('authentication.xml_auth')


def test_an_xml_user_is_not_a_site_user(application, xml_user):
    assert not gnrgenroapp.site_user(application.db, xml_user)
    assert not gnrgenroapp.site_user(application.db, None)
    user_id = application.db.table('adm.user').readColumns(columns='$id', where='$username=:u', u='dv_alice')
    assert gnrgenroapp.site_user(application.db, user_id)


def test_an_xml_user_logs_in_with_the_password_even_when_genroapp_is_required(application, genroapp, xml_user):
    genroapp(required='all')
    page = _page(application)
    result = page.login_checkAvatar(user=xml_user, password='secret')
    assert not result['login_error_msg']
    assert result['avatar.device_registration'] is None
    assert page.login_doLogin(rootenv=Bag(), login=_login(xml_user, None)) != \
        {'error': '!![en]This user must log in with GenroApp'}


def test_an_xml_user_cannot_register_a_computer(application, xml_user):
    page = _page(application)
    page.login_checkAvatar(user=xml_user, password='secret')
    key = _Key()
    challenge = page.login_deviceChallenge()
    assert page.login_deviceRegister(key_id=key.key_id, public_key=key.public_key, alg='ES256',
                                     verification='biometry', signature=key.sign(xml_user, challenge)) is None
    assert not application.db.table('adm.user_device').query(where='$key_id=:k', k=key.key_id).count()


TEXT = 'Approve payment 1234'


def _confirm(application, key, user, text=TEXT, signed_text=None, signer=None):
    """A page of the logged ``user`` asks to confirm ``text``; ``key`` signs ``signed_text``."""
    _page(application)
    tbl = application.db.table('adm.user_device')
    with application.db.tempEnv(user=user):
        challenge = tbl.confirmChallenge(text=text)
        signature = key.confirm(signer or user, challenge, signed_text or text)
        return tbl.confirmSigned(key_id=key.key_id, signature=signature)


def test_a_confirmation_is_verified_and_answers_once(application):
    key = _register(application, 'dv_alice')
    tbl = application.db.table('adm.user_device')
    assert _confirm(application, key, 'dv_alice') is True
    with application.db.tempEnv(user='dv_alice'):
        assert tbl.popConfirmed(TEXT) is True
        assert tbl.popConfirmed(TEXT) is False


def test_a_confirmation_is_only_for_its_text_and_its_user(application):
    key = _register(application, 'dv_alice')
    tbl = application.db.table('adm.user_device')
    assert _confirm(application, key, 'dv_alice') is True
    with application.db.tempEnv(user='dv_alice'):
        assert tbl.popConfirmed('Approve payment 9999') is False
        assert tbl.popConfirmed(TEXT) is False
    assert _confirm(application, key, 'dv_alice') is True
    with application.db.tempEnv(user='dv_bob'):
        assert tbl.popConfirmed(TEXT) is False


def test_a_confirmation_of_another_text_is_refused(application):
    key = _register(application, 'dv_alice')
    assert _confirm(application, key, 'dv_alice', signed_text='Approve payment 9999') is False
    with application.db.tempEnv(user='dv_alice'):
        assert application.db.table('adm.user_device').popConfirmed(TEXT) is False


def test_the_key_of_another_user_does_not_confirm(application):
    key = _register(application, 'dv_bob')
    assert _confirm(application, key, 'dv_alice') is False
    assert _confirm(application, key, 'dv_alice', signer='dv_bob') is False


def test_a_login_signature_does_not_confirm_and_a_confirmation_does_not_log_in(application, genroapp):
    key = _register(application, 'dv_alice')
    _page(application)
    tbl = application.db.table('adm.user_device')
    with application.db.tempEnv(user='dv_alice'):
        challenge = tbl.confirmChallenge(text=TEXT)
        assert tbl.confirmSigned(key_id=key.key_id, signature=key.sign('dv_alice', challenge)) is False
    page = _page(application)
    challenge = page.login_deviceChallenge()
    assert page.login_deviceLogin(key_id=key.key_id, user='dv_alice',
                                  signature=key.confirm('dv_alice', challenge, TEXT)) is None


def test_a_confirmation_challenge_is_single_use_and_expires(application):
    key = _register(application, 'dv_alice')
    page = _page(application)
    tbl = application.db.table('adm.user_device')
    with application.db.tempEnv(user='dv_alice'):
        challenge = tbl.confirmChallenge(text=TEXT)
        signature = key.confirm('dv_alice', challenge, TEXT)
        assert tbl.confirmSigned(key_id=key.key_id, signature=signature) is True
        assert tbl.confirmSigned(key_id=key.key_id, signature=signature) is False
        assert tbl.popConfirmed(TEXT) is False
        challenge = tbl.confirmChallenge(text=TEXT)
        with page.pageStore() as ps:
            ps.setItem('genroapp_confirm_challenge.expires', 0)
        assert tbl.confirmSigned(key_id=key.key_id, signature=key.confirm('dv_alice', challenge, TEXT)) is False


def test_a_confirmation_expires(application):
    key = _register(application, 'dv_alice')
    assert _confirm(application, key, 'dv_alice') is True
    page = application.site.currentPage
    with page.pageStore() as ps:
        ps.setItem('genroapp_confirmed.expires', 0)
    with application.db.tempEnv(user='dv_alice'):
        assert application.db.table('adm.user_device').popConfirmed(TEXT) is False


def test_a_revoked_key_does_not_confirm(application):
    key = _register(application, 'dv_alice')
    tbl = application.db.table('adm.user_device')
    with tbl.recordToUpdate(key_id=key.key_id) as record:
        record['revoked'] = True
    application.db.commit()
    assert _confirm(application, key, 'dv_alice') is False


@pytest.mark.parametrize('text', [None, '', ' Approve', 'Approve ', 'Approve\nall', 'a' * 121,
                                  'Approve \u202e4321', 'Approve\u2028all', 'Approve\u2029all', 'Appro\u200bve'])
def test_a_text_genroapp_refuses_gets_no_challenge(application, text):
    _page(application)
    with application.db.tempEnv(user='dv_alice'):
        assert application.db.table('adm.user_device').confirmChallenge(text=text) is None


def test_switch_off_stops_the_confirmations_too(application, switch_off):
    """A challenge asked before the switch off is not verified after it."""
    application.config.setAttr('experimental.login', genroapp_device='true')
    key = _register(application, 'dv_alice')
    _page(application)
    tbl = application.db.table('adm.user_device')
    with application.db.tempEnv(user='dv_alice'):
        challenge = tbl.confirmChallenge(text=TEXT)
        application.config.setAttr('experimental.login', genroapp_device=None)
        assert tbl.confirmSigned(key_id=key.key_id, signature=key.confirm('dv_alice', challenge, TEXT)) is False
        assert tbl.confirmChallenge(text=TEXT) is None
        assert tbl.popConfirmed(TEXT) is False

