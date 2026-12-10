"""An instance root storage scopes home to the workspace and inlinedoc to the instance (#2032).

With no `instance` storage declared the built-in storages keep their
site_static_dir defaults. With one, the undeclared home, mail and inlinedoc
become relative storages over it, laid side by side so that no storage served
by url contains another one. A declaration, siteconfig or sys.service, always wins.
"""

from types import SimpleNamespace

from gnr.core.gnrbag import Bag
from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

STATIC_DIR = '/srv/site'


class _FakeSite:
    rootDomain = '_main_'
    site_static_dir = STATIC_DIR
    gnrapp = SimpleNamespace(packages={})

    def __init__(self, services=None, multidomain=False, currentDomain='_main_'):
        self.config = Bag()
        for service_name, attrs in (services or {}).items():
            self.config.setItem(f'services.{service_name}', None, **attrs)
        self.multidomain = multidomain
        self.currentDomain = currentDomain


class _DbStorageHandler(BaseStorageHandler):
    """Stands for the sys.service rows of the handler's dbstore."""

    db_services = {}

    def _loadStorageParametersFromDb(self):
        for service_name, params in self.db_services.items():
            params = dict(params)
            self._setStorageParams(service_name, parameters=params,
                                   implementation=params.pop('implementation'))


INSTANCE_ROOT = {'instance': dict(service_type='storage', implementation='aws_s3', bucket='acme-bucket')}


def _relative(parent_service, relative_path):
    return {'implementation': 'relative', 'parent_service': parent_service,
            'relative_path': relative_path}


def test_without_an_instance_root_nothing_changes():
    params = BaseStorageHandler(_FakeSite()).storage_params
    assert params['home'] == {'implementation': 'local', 'base_path': STATIC_DIR}
    assert params['site'] == {'implementation': 'local', 'base_path': STATIC_DIR}
    assert params['mail'] == {'implementation': 'local', 'base_path': f'{STATIC_DIR}/mail'}
    assert 'inlinedoc' not in params
    assert 'instance' not in params


def test_single_domain_home_and_inlinedoc_are_siblings_under_the_root():
    params = BaseStorageHandler(_FakeSite(INSTANCE_ROOT)).storage_params
    assert params['instance'] == {'implementation': 'aws_s3', 'bucket': 'acme-bucket'}
    assert params['home'] == _relative('instance', 'home')
    assert params['mail'] == _relative('home', 'mail')
    assert params['inlinedoc'] == _relative('instance', 'inlinedoc')
    assert params['site'] == {'implementation': 'local', 'base_path': STATIC_DIR}


def test_root_domain_of_a_multidomain_site_keeps_the_instance_home():
    site = _FakeSite(INSTANCE_ROOT, multidomain=True)
    assert BaseStorageHandler(site).storage_params['home'] == _relative('instance', 'home')


def test_workspace_home_is_its_own():
    site = _FakeSite(INSTANCE_ROOT, multidomain=True)
    params = BaseStorageHandler(site, domain='acme').storage_params
    assert params['home'] == _relative('instance', '_domains/acme/home')
    assert params['mail'] == _relative('home', 'mail')


def test_workspace_follows_the_current_domain_without_an_explicit_one():
    site = _FakeSite(INSTANCE_ROOT, multidomain=True, currentDomain='beta')
    assert BaseStorageHandler(site).storage_params['home'] == _relative('instance', '_domains/beta/home')


def test_inlinedoc_belongs_to_the_instance_in_every_workspace():
    site = _FakeSite(INSTANCE_ROOT, multidomain=True)
    for domain in ('_main_', 'acme', 'beta'):
        params = BaseStorageHandler(site, domain=domain).storage_params
        assert params['inlinedoc'] == _relative('instance', 'inlinedoc')


def test_siteconfig_declarations_win_over_the_derived_defaults():
    services = dict(INSTANCE_ROOT,
                    home=dict(service_type='storage', implementation='aws_s3', bucket='own-bucket'),
                    inlinedoc=dict(service_type='storage', implementation='local', base_path='/docs'))
    params = BaseStorageHandler(_FakeSite(services)).storage_params
    assert params['home'] == {'implementation': 'aws_s3', 'bucket': 'own-bucket'}
    assert params['inlinedoc'] == {'implementation': 'local', 'base_path': '/docs'}
    assert params['mail'] == _relative('home', 'mail')


def test_a_workspace_sys_service_row_wins_over_the_derived_home():
    handler_class = type('Handler', (_DbStorageHandler,), {
        'db_services': {'home': _relative('instance', 'tenants/acme')}})
    site = _FakeSite(INSTANCE_ROOT, multidomain=True)
    assert handler_class(site, domain='acme').storage_params['home'] == _relative('instance', 'tenants/acme')


def test_an_instance_root_declared_in_sys_service_counts_too():
    handler_class = type('Handler', (_DbStorageHandler,), {
        'db_services': {'instance': {'implementation': 'local', 'base_path': '/data/root'}}})
    params = handler_class(_FakeSite()).storage_params
    assert params['home'] == _relative('instance', 'home')
    assert params['inlinedoc'] == _relative('instance', 'inlinedoc')


def test_the_instance_root_is_never_served_by_url():
    handler = BaseStorageHandler(_FakeSite(INSTANCE_ROOT))
    assert handler.isPrivateStorage('instance')
    assert handler.isPrivateStorage('inlinedoc')
    assert not handler.isPrivateStorage('home')
