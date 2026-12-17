"""The error detail page shows a sys.error record: only _DEV_ or admin may open it."""
import importlib.util
import os
import types

from gnr.app.gnrapp import GnrApp
from gnr.web.gnrwebpage import AUTH_EXPIRED, AUTH_FORBIDDEN, AUTH_NOT_LOGGED, AUTH_OK, GnrWebPage

EP_ERROR_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '..',
                             'projects', 'gnrcore', 'packages', 'sys', 'webpages', 'ep_error.py')


def _load_ep_error():
    spec = importlib.util.spec_from_file_location('ep_error_under_test', os.path.abspath(EP_ERROR_PATH))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Application(object):
    checkResourcePermission = GnrApp.checkResourcePermission


class _Slice(object):
    """The slice of a page _checkAuth reads; the sys package declares no auth_default."""
    defaultAuthTags = ''
    pageAuthTags = GnrWebPage.pageAuthTags
    _checkAuth = GnrWebPage._checkAuth

    def __init__(self, user=None, user_tags=None):
        self.connection = types.SimpleNamespace(loggedUser=user)
        self.application = _Application()
        self.userTags = user_tags


_EpErrorPage = type('_EpErrorPage', (_load_ep_error().GnrCustomWebPage, _Slice), {})


def _check(page, method):
    return GnrWebPage._checkAuth(page, method=method)


def test_anonymous_is_asked_to_log_in():
    assert _check(_EpErrorPage(), 'main') == AUTH_NOT_LOGGED


def test_anonymous_rpc_is_expired():
    assert _check(_EpErrorPage(), 'app.getRecord') == AUTH_EXPIRED


def test_logged_user_without_tags_is_forbidden():
    assert _check(_EpErrorPage(user='someone', user_tags='user'), 'main') == AUTH_FORBIDDEN


def test_developer_and_admin_are_served():
    assert _check(_EpErrorPage(user='someone', user_tags='_DEV_'), 'main') == AUTH_OK
    assert _check(_EpErrorPage(user='someone', user_tags='admin'), 'main') == AUTH_OK
    assert _check(_EpErrorPage(user='someone', user_tags='admin'), 'app.getRecord') == AUTH_OK
