"""Browser-side Sentry setup from the ``sentry`` site configuration node.

Two setups are supported:

* ``js``: the Sentry-hosted loader script, which carries client and DSN;
* ``jsclient`` + ``jsdsn``: the client library and the DSN given
  separately, for Sentry-compatible servers (e.g. Bugsink) that do not
  serve a loader script.

Both the struct-based and the Mako header templates are rendered.
"""

import importlib.util
import os
from types import SimpleNamespace

from mako.lookup import TemplateLookup

from gnr.core.gnrbag import Bag
from gnr.web.gnrwebpage import GnrWebPage

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STRUCT_TPL_DIR = os.path.join(REPO_ROOT, 'resources', 'common', 'tpl')
MAKO_TPL_DIR = os.path.join(REPO_ROOT, 'gnrjs', 'gnr_d11', 'tpl')

LOADER_URL = 'https://js.sentry-cdn.com/abcdef.min.js'
CLIENT_URL = 'https://browser.sentry-cdn.com/9.0.0/bundle.min.js'
DSN = 'https://key@bugsink.example.com/3'


def _sentry_arg_dict(**sentry_attrs):
    config = Bag()
    if sentry_attrs:
        config.setItem('sentry', None, **sentry_attrs)
    page = SimpleNamespace(site=SimpleNamespace(config=config))
    return GnrWebPage.getSentryJs(page, {})


def _header_arg_dict(sentry_args):
    arg_dict = dict(
        dojolib='/dojo.js', djConfig='', gnrModulePath='/gnr', pwa=False,
        favicon=None, google_fonts=None, dijitImport=[], genroJsImport=[],
        customHeaders=[], js_requires=[], logo_url=None, css_dojo=[],
        css_genro={}, css_requires=[], css_media_requires={},
        page_id='p1', filename='index', pageMode='wsgi_10',
        baseUrl='/', pageModule='index.py', startArgs='{}',
        sentryjs=None, sentryjs_client=None, sentry_dsn=None)
    arg_dict.update(sentry_args)
    return arg_dict


def _render_struct(arg_dict):
    mod_path = os.path.join(STRUCT_TPL_DIR, 'standard.py')
    spec = importlib.util.spec_from_file_location('test_sentry_standard_tpl', mod_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakePage(object):
        tpldirectories = [STRUCT_TPL_DIR, MAKO_TPL_DIR]

    full = dict(charset='utf-8', bodyclasses='', staging_style='', staging_colour='')
    full.update(arg_dict)
    return mod.PageTemplate(FakePage()).render(full)


def _render_mako(arg_dict):
    lookup = TemplateLookup(directories=[MAKO_TPL_DIR])
    return lookup.get_template('gnr_header.tpl').render(**arg_dict)


def _renderings(sentry_args):
    arg_dict = _header_arg_dict(sentry_args)
    return [_render_struct(arg_dict), _render_mako(arg_dict)]


class TestGetSentryJs:

    def test_disabled_without_config(self):
        assert _sentry_arg_dict() == {}

    def test_loader_only(self):
        result = _sentry_arg_dict(js=LOADER_URL, sample_rate='1.0')
        assert result['sentryjs'] == LOADER_URL
        assert result['sentryjs_client'] is None
        assert result['sentry_dsn'] is None
        assert result['sentry_sample_rate'] == '1.0'
        assert result['sentry_traces_sample_rate'] == '0.0'

    def test_client_and_dsn(self):
        result = _sentry_arg_dict(jsclient=CLIENT_URL, jsdsn=DSN)
        assert result['sentryjs'] is None
        assert result['sentryjs_client'] == CLIENT_URL
        assert result['sentry_dsn'] == '"%s"' % DSN

    def test_client_wins_over_loader(self):
        result = _sentry_arg_dict(js=LOADER_URL, jsclient=CLIENT_URL, jsdsn=DSN)
        assert result['sentryjs'] is None
        assert result['sentryjs_client'] == CLIENT_URL

    def test_dsn_alone_does_not_enable(self):
        assert _sentry_arg_dict(jsdsn=DSN) == {}


class TestHeaderRendering:

    def test_disabled(self):
        for html in _renderings(_sentry_arg_dict()):
            assert 'sentryOnLoad' not in html

    def test_loader(self):
        for html in _renderings(_sentry_arg_dict(js=LOADER_URL)):
            assert 'window.sentryOnLoad = function' in html
            assert 'src="%s"' % LOADER_URL in html
            assert 'dsn:' not in html
            assert 'window.sentryOnLoad();' not in html

    def test_traces_sample_rate_option_name(self):
        for html in _renderings(_sentry_arg_dict(js=LOADER_URL, traces_sample_rate='0.5')):
            assert 'tracesSampleRate: 0.5,' in html
            assert 'traceSampleRate' not in html

    def test_client_and_dsn(self):
        for html in _renderings(_sentry_arg_dict(jsclient=CLIENT_URL, jsdsn=DSN)):
            assert 'dsn: "%s",' % DSN in html
            assert LOADER_URL not in html
            define = html.index('window.sentryOnLoad = function')
            client = html.index('src="%s"' % CLIENT_URL)
            call = html.index('if (window.Sentry) { window.sentryOnLoad(); }')
            assert define < client < call
