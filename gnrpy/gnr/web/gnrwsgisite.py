import os
import base64
import random
import re
import io
import shutil
import subprocess
import urllib.request, urllib.parse, urllib.error
from urllib.parse import urlsplit
import mimetypes
import functools
from time import time
from collections import defaultdict
from threading import RLock, Thread
import warnings

import requests
from werkzeug.wrappers import Request, Response
from werkzeug.utils import redirect
from werkzeug.exceptions import (HTTPException, InternalServerError,
                                  NotFound, Forbidden, PreconditionFailed,
                                  BadRequest, Unauthorized)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.wsgi import ClosingIterator
from gnr.web.compression import GzipMiddleware

from gnr.core.gnrbag import Bag
from gnr.core import gnrstring
from gnr.core.gnrlang import GnrException, GnrDebugException
from gnr.core.gnrlang import getUuid, ThreadedDict
from gnr.core.gnrdecorator import deprecated
from gnr.core.gnrconfig import getGnrConfig,getEnvironmentItem
from gnr.core.gnrsys import expandpath
from gnr.core.gnrstring import boolean
from gnr.core.gnrdecorator import extract_kwargs,metadata
from gnr.core.gnrcrypto import AuthTokenGenerator
from gnr.lib.services import ServiceHandler
from gnr.lib.services.antivirus import AntivirusUnavailable
from gnr.app.pathresolver import PathResolver
from gnr.sql.gnrsql_exceptions import GnrSqlMissingTable
from gnr.app.gnrapp import GnrPackage
from gnr.web import logger
from gnr.web.gnrmanual import ManualCache
from gnr.web.gnrshutdown import SHUTDOWN_KEY, shutdown_notice
from gnr.web.gnrwebapp import GnrWsgiWebApp
from gnr.web.gnrbagtransport import PARAMETER_SUFFIX, decode_parameter, transport_format
from gnr.web.gnrwebpage import GnrUnsupportedBrowserException
from gnr.web.gnrwebreqresp import GnrWebRequest
from gnr.web.gnrwsgisite_proxy.gnrresourceloader import ResourceLoader
from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import GenroStorageHandler, LegacyStorageHandler
from gnr.web.gnrwsgisite_proxy.gnrstatichandler import StaticHandlerManager
from gnr.web.gnrwsgisite_proxy.gnrpwahandler import PWAHandler
from gnr.web.daemon.siteregister_client import SiteRegisterClient
from gnr.web.daemon.siteregister import DEFAULT_PAGE_MAX_AGE
from gnr.web.gnrwsgisite_proxy.gnrwebsockethandler import WsgiWebSocketHandler, websocketHandlerClass
from gnr.web.gnrwsgisite_proxy.datacollector import DataCollector

try:
    from werkzeug import EnvironBuilder
except ImportError:
    from werkzeug.test import EnvironBuilder

mimetypes.init()

IS_MOBILE = re.compile(r'iPhone|iPad|Android')

GENROAPP_DOWNLOADS = {
    'mac': 'https://genroapp-downloads.fsn1.your-objectstorage.com/GenroApp.dmg',
    'windows': 'https://genroapp-downloads.fsn1.your-objectstorage.com/GenroApp-setup.exe',
}
GENROAPP_MODULES = 'site:genroapp/modules'

STORAGE_TYPES = ['_storage']
STATIC_HANDLER_TYPES = ['_site','_dojo','_gnr','_conn',
                        '_rsrc','_pkg','_user','_vol',
                        '_pages','_page','_cordova_asset','_xvol']

warnings.simplefilter("default")
global GNRSITE


def currentSite():
    global GNRSITE
    return GNRSITE #JBE Why does this generate an error on Saving the doc == Undefined Name 'GNRSITE' ==?

class GnrSiteException(GnrException):
    """Standard Genro Site Exception

    * **code**: GNRSITE-001
    * **description**: Genro Site Exception
    """
    code = 'GNRSITE-001'
    description = '!!Genro Site exception'
    caption = "!! Site Error : %(message)s"

class GnrUploadException(GnrException):
    code = 'GNRSITE-002'
    description = '!!Upload failed'
    caption = '!!Upload of %(filename)s failed: %(reason)s'

class GnrWebServerError(Exception):
    pass

class PrintHandlerError(Exception):
    pass


class _RequestClosingIterator(ClosingIterator):
    def __init__(self, iterable, request):
        self._request = request
        try:
            super().__init__(iterable)
        except BaseException:
            request.close()
            raise

    def close(self):
        try:
            super().close()
        finally:
            self._request.close()


class UrlInfo(object):
    def __init__(self, site, url_list=None, request_kwargs=None):
        self.site = site
        self.url_list = url_list
        self.request_args = None
        self.request_kwargs = request_kwargs or dict()
        self.relpath = None
        self.basepath = ''
        self.plugin = None
        path_list = list(url_list)
        if path_list[0]=='webpages':
            self.pkg = self.site.mainpackage
            self.basepath =  self.site.site_static_dir
        else:
            pkg_obj = self.site.gnrapp.packages[path_list[0]]
            if pkg_obj:
                path_list.pop(0)
            else:
                pkg_obj = self.site.gnrapp.packages[self.site.mainpackage]
            if path_list and path_list[0]=='_plugin':
                path_list.pop(0)
                self.plugin = path_list.pop(0)
                self.basepath= pkg_obj.plugins[self.plugin].webpages_path
            else:
                if isinstance(pkg_obj, GnrPackage):
                    self.basepath =  os.path.join(pkg_obj.packageFolder,'webpages')
                else:
                    self.request_args = []
                    return 
            self.pkg = pkg_obj.id
        mobilepath = None
        if self.request_kwargs.pop('_mobile',False):
            basepath= self.basepath.replace('webpages','webpages_mobile')
            if os.path.exists(basepath):
                mobilepath = basepath
        pathfile_cache = self.site.pathfile_cache
        for basepath in (mobilepath, self.basepath):
            if not basepath:
                continue
            path_list_copy = list(path_list)
            currpath = []
            while path_list_copy:
                currpath.append(path_list_copy.pop(0))
                searchpath = os.path.splitext(os.path.join(basepath,*currpath))[0]
                cached_path = pathfile_cache.get(searchpath)
                if cached_path is None:
                    cached_path = '%s.py' %searchpath
                    if not os.path.isfile(cached_path):
                        cached_path = False
                    pathfile_cache[searchpath] = cached_path
                if cached_path:
                    self.relpath = cached_path
                    self.request_args = path_list_copy
                    self.basepath = basepath
                    return
            last_path = os.path.join(basepath,*path_list)
            last_index_path = os.path.join(last_path,'index.py')
            if os.path.isfile(last_index_path):
                pathfile_cache[last_index_path.replace('.py','')] = last_index_path
                self.relpath = last_index_path
                self.request_args = []
                self.basepath = basepath
                return
        self.basepath = mobilepath or self.basepath
        self.request_args = path_list



class GnrDomainProxy(object):
    """Proxy for a single domain with its own isolated register, services and storage.

    Each domain has its own GnrDomainProxy instance that manages the
    SiteRegister, ServiceHandler and StorageHandler for that specific domain.

    In single-domain mode, only the rootDomain (_main_) proxy exists.
    In multidomain mode, each workspace has its own proxy.
    """
    def __init__(self, parent, domain=None, **kwargs):
        self.parent = parent
        self.domain = domain
        self._register = None
        self._services_handler = None
        self._storage_handler = None
        self.attributes = kwargs

    @property
    def register(self):
        if self._register is None:
            # the client picks its register, and the recovery its store, from
            # the domain of the thread: main_register is reached from requests
            # of any workspace
            site = self.parent.site
            thread_domain = site._currentDomains.get()
            site.currentDomain = self.domain
            try:
                self._register = SiteRegisterClient(site)
                site.checkPendingConnection()
            finally:
                site.currentDomain = thread_domain
        return self._register

    @property
    def services_handler(self):
        if self._services_handler is None:
            try:
                self._services_handler = ServiceHandler(self.parent.site, domain=self.domain)
            except Exception as e:
                logger.error(f"Failed to initialize ServiceHandler for domain {self.domain}: {e}")
                raise
        return self._services_handler

    @property
    def storage_handler(self):
        if self._storage_handler is None:
            site = self.parent.site
            # The main instance, not site.gnrapp: that one follows the thread's
            # current aux instance, and this handler is built once and cached.
            if site._main_gnrapp.experimentalFlag('storage', 'use_genro_storage'):
                self._storage_handler = GenroStorageHandler(site, domain=self.domain)
            else:
                self._storage_handler = LegacyStorageHandler(site, domain=self.domain)
        return self._storage_handler


class GnrDomainHandler(object):
    """Central handler for managing domains.

    Manages a collection of GnrDomainProxy instances.
    In single-domain mode, contains only the rootDomain (_main_).
    In multidomain mode, domains are auto-discovered from dbstores when accessed.
    """
    def __init__(self, site):
        self.site = site
        self.domains = {}
        self._not_found_domains = set()  # Cache for domains not found in dbstores
        self._lock = RLock()

    def __contains__(self, name):
        with self._lock:
            result = name in self.domains
            if result:
                return result
            self._discover_from_dbstores(name)
            return name in self.domains

    def __getitem__(self, name):
        with self._lock:
            if name not in self.domains:
                self._discover_from_dbstores(name)
            return self.domains.get(name)

    def add(self, domain):
        """Register a new domain if not already present.

        Thread-safe: uses lock to prevent race conditions when multiple
        threads try to register the same domain concurrently.
        """
        with self._lock:
            if domain not in self.domains:
                self.domains[domain] = GnrDomainProxy(self, domain)
                self._not_found_domains.discard(domain)

    def remove(self, domain):
        """Remove a domain from the handler."""
        with self._lock:
            if domain in self.domains:
                del self.domains[domain]

    def _discover_from_dbstores(self, domain):
        """Auto-register domain if it exists in dbstores.

        Caches domains not found to avoid repeated database lookups.
        """
        if domain in self._not_found_domains:
            return
        if domain in self.site.db.dbstores:
            self.add(domain)
        else:
            self._not_found_domains.add(domain)


class DbStoreRouter(object):
    """Handles dbstore routing from URL path for both standard and multidomain modes.

    This class is responsible for:
    - Extracting dbstore and aux_instance from the URL path
    - Setting currentDomain in multidomain mode (where domain = dbstore)
    - Updating request_kwargs with base_dbstore and temp_dbstore
    - Registering aux instance database stores when needed

    Usage in dispatcher:
        router = DbStoreRouter(site, path_list, request_kwargs)
        if not router.route():
            return NotFound()
        router.register_aux_instance_stores()
        path_list = router.path_list
    """
    def __init__(self, site, path_list, request_kwargs, request_path=None):
        """Initialize the DbStoreRouter.

        :param site: The GnrWsgiSite instance
        :param path_list: List of URL path segments
        :param request_kwargs: Dictionary of request parameters to update
        :param request_path: Original request path for redirect detection
        """
        self.site = site
        self.path_list = list(path_list) if path_list else []
        self.request_kwargs = request_kwargs
        self.request_path = request_path or ''
        self.redirect_to = None

    def route(self):
        """Parse the URL path and extract routing information.

        Analyzes the first segment of the path to determine:
        - If it's an @aux_instance reference
        - If it's a dbstore name (workspace in multidomain)
        - If it's the rootDomain (_main_) for accessing the main database

        In multidomain mode:
        - URL must start with a domain (_main_ or workspace)
        - Empty path or unknown first segment = 404

        currentDomain is initialized to rootDomain in dispatcher.
        This method changes it in multidomain mode based on URL.

        :returns: True if routing succeeded, False if a 404 should be returned
        """
        if not self.path_list:
            # Empty path: OK in single-domain, 404 in multidomain
            return not self.site.multidomain

        first_segment = self.path_list[0]

        # Static/storage resources don't need domain routing
        if self.site.storageType(self.path_list):
            return True

        # @aux_instance syntax: e.g., /@myinstance/page
        if first_segment.startswith('@'):
            instance_name = first_segment[1:]
            self.path_list.pop(0)
            config_node = self.site.gnrapp.config.getNode(f'aux_instances.{instance_name}')
            if not config_node:
                logger.warning(f"Unknown aux_instance: {instance_name}")
                return False  # Return 404
            self.request_kwargs['base_dbstore'] = f'instance_{instance_name}'
            return True

        # Check if first segment is rootDomain (_main_)
        if first_segment == self.site.rootDomain:
            # Redirect if missing trailing slash: /app/_main_ -> /app/_main_/
            if len(self.path_list) == 1 and not self.request_path.endswith('/'):
                self.redirect_to = f'{self.request_path}/'
            self.path_list.pop(0)
            # currentDomain already set to rootDomain in dispatcher
            return True

        # Check if first segment is a dbstore (workspace)
        if first_segment in self.site.db.dbstores:
            # Redirect if missing trailing slash: /app/client1 -> /app/client1/
            if len(self.path_list) == 1 and not self.request_path.endswith('/'):
                self.redirect_to = f'{self.request_path}/'
            self.path_list.pop(0)
            self.request_kwargs['base_dbstore'] = first_segment
            if self.site.multidomain:
                self.site.currentDomain = first_segment
                self.site.domains.add(first_segment)
            return True

        # In multidomain, first segment must be a valid domain
        if self.site.multidomain:
            return False

        # Single-domain mode: check other store types via get_store_parameters
        if self.site.db.get_store_parameters(first_segment):
            self.request_kwargs['base_dbstore'] = self.path_list.pop(0)

        # Handle temp_dbstore with @ prefix in query params
        temp_dbstore = self.request_kwargs.get('temp_dbstore', '')
        if temp_dbstore and temp_dbstore.startswith('@'):
            self.request_kwargs['temp_dbstore'] = f'instance_{temp_dbstore[1:]}'

        return True

    def register_aux_instance_stores(self):
        """Register aux instance database stores if needed.

        Checks base_dbstore and temp_dbstore in request_kwargs.
        If either starts with 'instance_', registers the corresponding
        aux instance's database configuration as a store.
        """
        for key in ('temp_dbstore', 'base_dbstore'):
            storename = self.request_kwargs.get(key)
            if storename and storename.startswith('instance_'):
                self._register_aux_instance_store(storename)

    def _register_aux_instance_store(self, storename):
        """Register a single aux instance database store.

        Creates a database store configuration from an aux instance's
        database settings, including handling of remote database connections.

        :param storename: Store name in format 'instance_<name>'
        """
        instance_name = storename.replace('instance_', '')
        auxapp = self.site.gnrapp.getAuxInstance(instance_name)
        if not auxapp:
            raise Exception(f'Aux instance not found: {instance_name}')

        # Skip if already registered
        if self.site.db.get_store_parameters(storename):
            return

        dbattr = auxapp.config.getAttr('db')
        if auxapp.remote_db:
            remote_db_attr = auxapp.config.getAttr(f'remote_db.{auxapp.remote_db}')
            if remote_db_attr:
                remote_db_attr = dict(remote_db_attr)
                ssh_host = remote_db_attr.pop('ssh_host', None)
                if ssh_host:
                    host = ssh_host.split('@')[1] if '@' in ssh_host else ssh_host
                    port = remote_db_attr.get('port')
                    dbattr['remote_host'] = host
                    dbattr['remote_port'] = port
                dbattr.update(remote_db_attr)

        self.site.db.stores_handler.add_auxstore(storename, dbattr=dbattr)


class GnrWsgiSite(object):
    """TODO"""

    SHUTDOWN_CACHE_SECONDS = 5
    _shutdown_entry = (None, 0)

    def __init__(self, script_path, site_name=None, _config=None,
                 _gnrconfig=None,
                 options=None, websockets=None,
                 debugpy=False):

        global GNRSITE
        GNRSITE = self
        self.storageTypes = STORAGE_TYPES + STATIC_HANDLER_TYPES
        self.pathfile_cache = {}
        self.doc_listings = {}
        self.manual_cache = ManualCache()
        self._currentAuxInstanceNames = ThreadedDict()
        self._currentPages = ThreadedDict()
        self._currentRequests = ThreadedDict()
        self._currentDomains = ThreadedDict()
        self._connectionLogEnabled = {}
        self.domains = GnrDomainHandler(self)
        self.rootDomain = '_main_'
        self.domains.add(self.rootDomain)
        self.currentDomain = self.rootDomain
        abs_script_path = os.path.abspath(script_path)
        self.remote_db = ''
        if site_name and ':' in site_name:
            _,self.remote_db = site_name.split(':',1)
        
        if os.path.isfile(abs_script_path):
            self.site_name = os.path.basename(os.path.dirname(abs_script_path))
        else:
            site_name = site_name or script_path
            if site_name and ':' in site_name:
                site_name,self.remote_db = site_name.split(':',1)
            self.site_name = site_name
            
        self.site_path = PathResolver().site_name_to_path(self.site_name)
        site_parent=(os.path.dirname(self.site_path))

        if site_parent.endswith('sites'):
            self.project_name = os.path.basename(os.path.dirname(site_parent))
        else:
            self.project_name = None
            
        if _gnrconfig:
            self.gnr_config = _gnrconfig
        else:
            self.gnr_config = getGnrConfig(set_environment=True)

        self.config = self.load_site_config()
        self.cache_max_age = int(self.config['wsgi?cache_max_age'] or 5356800)
        self.default_uri = self.config['wsgi?home_uri'] or '/'

        # FIXME: ???
        if boolean(self.config['wsgi?static_import_psycopg']):
            try:
                import psycopg2 # noqa: F401
            except Exception:
                pass
            
        if self.default_uri[-1] != '/':
            self.default_uri += '/'
       

        self.default_page = self.config['wsgi?default_page'] or 'sys/default'
        self.root_static = self.config['wsgi?root_static']
        self.websocket_handler_class = websocketHandlerClass()
        self.websockets= boolean(self.config['wsgi?websockets']) or websockets
        if not self.websockets and self.websocket_handler_class is not WsgiWebSocketHandler:
            # The selected provider terminates the socket in the server that
            # serves the site: there is no daemon to reach and no config word to
            # write, so the site has WebSockets because the provider says so.
            self.websockets = True
        self.homepage = self.config['wsgi?homepage'] or self.default_uri + 'index'
        self.indexpage = self.config['wsgi?homepage'] or '/index'
        self._guest_counter = 0
        self._initExtraFeatures()
        if not self.homepage.startswith('/'):
            self.homepage = '%s%s' % (self.default_uri, self.homepage)
        self.secret = self.config['wsgi?secret'] or 'supersecret'
        self.config['secret'] = self.secret
        self.setDebugAttribute(options)
        self.statics = StaticHandlerManager(self)
        self.statics.addAllStatics()
        self.compressedJsPath = None
        self.pages_dir = os.path.join(self.site_path, 'webpages')
        self.site_static_dir = self.config['resources?site'] or '.'
        if self.site_static_dir and not os.path.isabs(self.site_static_dir):
            self.site_static_dir = os.path.normpath(os.path.join(self.site_path, self.site_static_dir))
        self.find_gnrjs_and_dojo()
        self._remote_edit = options.remote_edit if options else None
        self._main_gnrapp = self.build_gnrapp(options=options)
        self.server_locale = self.gnrapp.locale
        self.wsgiapp = self.build_wsgiapp(options=options)
        self.debugpy = debugpy
        logger.debug("Debugpy active: %s", self.debugpy)
        self.dbstores = self.db.dbstores
        self.resource_loader = ResourceLoader(self)
        self.pwa_handler = PWAHandler(self)
        self.auth_token_generator = AuthTokenGenerator(self.external_secret)
        self.page_factory_lock = RLock()
        self.webtools = self.resource_loader.find_webtools()
        self.webtools_static_routes = {}
        for tool_name, tool_impl in self.webtools.items():
            alias_url = getattr(tool_impl.__call__, "alias_url", None)
            if alias_url:
                self.webtools_static_routes[alias_url] = tool_name

        # this is needed, don't remove - if removed, the register
        # is not initialized, since self.register is a property
        # and it initialze the register itself.
        self.register
        
        self.datacollector = DataCollector(self.register)
        
        self.onInited()

        if options and options.source_instance:
            self.gnrapp.importFromSourceInstance(options.source_instance)
            self.db.commit()
            logger.info('End of import')

        cleanup = self.custom_config.getAttr('cleanup') or dict()
        self.cleanup_threshold = float(cleanup.get('threshold') or 5)
        self.cleanup_interval_minutes = int(cleanup.get('interval_minutes') or 240)
        self.page_max_age = int(cleanup.get('page_max_age') or DEFAULT_PAGE_MAX_AGE)
        self.connection_max_age = int(cleanup.get('connection_max_age') or 7200)
        logger.info(
            "Cleanup config: threshold=%s%%, interval=%dmin, "
            "page_max_age=%ds, connection_max_age=%ds",
            self.cleanup_threshold, self.cleanup_interval_minutes,
            self.page_max_age, self.connection_max_age)

        self.db.closeConnection()


    @property
    def guest_counter(self):
        """TODO"""
        # this construct seems to be unused
        self._guest_counter += 1
        return self._guest_counter

    def log_print(self, msg, code=None):
        """
        Internal logging invocation 
        :param msg: The log message
        :param code: The method which invoked the log
        """
        if not code:
            code = "OTHER"
        logger.debug('%s: %s', code, msg)

    def setDebugAttribute(self, options):
        if options:
            self.debug = boolean(options.debug)
        else:
            if boolean(self.config['wsgi?debug']) is not True and (self.config['wsgi?debug'] or '').lower()=='force':
                self.debug = True
            else:
                self.debug = boolean(self.config['wsgi?debug'])


    def __call__(self, environ, start_response):
        return self.wsgiapp(environ, start_response)

    @property
    def db(self):
        return self.gnrapp.db

    @property
    def multidomain(self):
        """Returns True if multidomain mode is enabled."""
        return self.db.multidomain

    @property
    def gnrapp(self):
        if self.currentAuxInstanceName:
            return self._main_gnrapp.getAuxInstance(self.currentAuxInstanceName)
        return self._main_gnrapp

    @property
    def services_handler(self):
        """Returns the services handler for the current domain.

        Always uses the GnrDomainProxy for the current domain (rootDomain in single-domain mode).
        """
        domain_proxy = self.domains[self.currentDomain]
        if domain_proxy:
            return domain_proxy.services_handler
        return None

    @property
    def storage_handler(self):
        """Returns the storage handler for the current domain.

        Always uses the GnrDomainProxy for the current domain (rootDomain in single-domain mode).
        """
        domain_proxy = self.domains[self.currentDomain]
        if domain_proxy:
            return domain_proxy.storage_handler
        return None

    @property
    def mainpackage(self):
        return self.config['wsgi?mainpackage'] or self.gnrapp.config['packages?main'] or self.gnrapp.packages.keys()[-1]
    
    def getAuxInstance(self,name):
        return self._main_gnrapp.getAuxInstance(name)

    def siteConfigPath(self):
        siteConfigPath = os.path.join(self.site_path,'siteconfig.xml')
        if os.path.exists(siteConfigPath):
            return siteConfigPath
        siteConfigPath = os.path.join(self.getInstanceFolder(),'config','siteconfig.xml')
        if os.path.exists(siteConfigPath):
            return siteConfigPath

    def getInstanceFolder(self):
        return PathResolver().instance_name_to_path(self.site_name)

    @property
    def wsk(self):
        if not self.websockets:
            return
        if not hasattr(self,'_wsk'):
            wsk = self.websocket_handler_class(self)
            if self.websockets=='required' or wsk.checkSocket():
                self._wsk = wsk
            else:
                self.websockets = False
                return
        return self._wsk

    @property
    def register(self):
        """Returns the register for the current domain.

        Always uses the GnrDomainProxy for the current domain (rootDomain in single-domain mode).
        """
        domain_proxy = self.domains[self.currentDomain]
        if domain_proxy:
            return domain_proxy.register
        return None

    @property
    def main_register(self):
        """Returns the register for the rootDomain (_main_).

        Used for shared resources like dbstores cache that are common across all domains.
        """
        return self.domains[self.rootDomain].register

    def get_domainIdentifier(self, domain):
        """Get a unique identifier for a domain, used for register naming.

        For rootDomain (_main_), returns just site_name (no suffix).
        For other domains in multidomain mode, returns site_name|domain.
        Uses '|' as separator to avoid collisions (e.g., site_abc + domain_def vs site_abc_def + domain).
        """
        if not self.multidomain or domain == self.rootDomain:
            return self.site_name
        return f'{self.site_name}|{domain}'

    @property
    def currentDomainIdentifier(self):
        """Returns the unique identifier for the current domain."""
        return self.get_domainIdentifier(self.currentDomain)

    @property
    def current_home_uri(self):
        """Returns the home URI for the current context.

        In multidomain mode, includes the domain prefix.
        """
        if self.multidomain:
            return f'{self.default_uri}{self.currentDomain}/'
        return self.default_uri

    def domainDataFolder(self, *parts):
        """Data folder of the current domain.

        The root domain, and every single-domain site, keep ``data`` itself;
        a workspace owns ``data/_domains/<domain>``, so what a connection or
        a user writes never crosses the tenant boundary.
        """
        domain = self.currentDomain
        if self.multidomain and domain and domain != self.rootDomain:
            return os.path.join(self.site_path, 'data', '_domains', domain, *parts)
        return os.path.join(self.site_path, 'data', *parts)

    @property
    def allConnectionsFolder(self):
        return self.domainDataFolder('_connections')

    @property
    def allUsersFolder(self):
        return self.domainDataFolder('_users')

    @property
    def rootDomainHomeUri(self):
        """Returns the home URI of the rootDomain.

        In multidomain mode _syspackage records live in the root store,
        so they are reachable only through the rootDomain.
        """
        if self.multidomain:
            return f'{self.default_uri}{self.rootDomain}/'
        return self.default_uri

    def getSubscribedTables(self,tables):
        domain_proxy = self.domains[self.currentDomain]
        if domain_proxy and domain_proxy._register is not None:
            return self.register.filter_subscribed_tables(tables,register_name='page')

    def allSubscribedTables(self):
        """Every table observed by at least one live page, from the register index."""
        domain_proxy = self.domains[self.currentDomain]
        if domain_proxy and domain_proxy._register is not None:
            return self.register.subscribed_tables(register_name='page')

    @property
    def connectionLogEnabled(self):
        """The adm preference of the current domain, read once per process:
        switching it while connections are open would log pages without
        their connection, or leave rows that nothing closes."""
        domain = self.currentDomain
        if domain not in self._connectionLogEnabled:
            enabled = False
            if self.db.package('adm'):
                with self._sessionLogEnv():
                    enabled = self.getPreference('dev.connection_log_enabled',pkg='adm')
            self._connectionLogEnabled[domain] = enabled
        return self._connectionLogEnabled[domain]


    @property
    def remote_edit(self):
        return self._remote_edit

    def _initExtraFeatures(self):
        self.extraFeatures = defaultdict(lambda:None)
        extra = self.config['extra']
        if extra:
            for n in extra:
                if n.label.startswith('wsk_') and not self.websockets:
                    #exclude wsk options if websockets are not activated
                    continue
                attr = dict(n.attr)
                if boolean(attr.pop('enabled',False)):
                    self.extraFeatures[n.label] = True
                    for k,v in list(attr.items()):
                        self.extraFeatures['%s_%s' %(n.label,k)] = v

    def serviceList(self, service_type):
        return self.services_handler(service_type).configurations()


    def getService(self, service_type=None, service_name=None, **kwargs):
        logger.debug("Requesting service type %s with name %s", service_type, service_name)
        return self.services_handler.getService(service_type=service_type,
                                                service_name=service_name or service_type,
                                                **kwargs)

    def addStatic(self, static_handler_factory, **kwargs):
        """TODO

        :param service_handler_factory: TODO"""
        return self.statics.add(static_handler_factory, **kwargs)

    @deprecated('Use storage_handler.getVolumeService() instead')
    def getVolumeService(self, storage_name=None):
        return self.storage_handler.getVolumeService(storage_name)

    def storagePath(self, storage_name, storage_path):
        return self.storage_handler.storagePath(storage_name, storage_path)

    def storage(self, storage_name,**kwargs):
        return self.storage_handler.storage(storage_name, **kwargs)

    def storageNode(self,*args,**kwargs):
        return self.storage_handler.storageNode(*args, **kwargs)

    def build_lazydoc(self,lazydoc,fullpath=None,temp_dbstore=None,**kwargs):
        ext = os.path.splitext(fullpath)[1]
        ext = ext.replace('.','') if ext else None 
        if lazydoc.startswith('service:'):
            return  self.getService(lazydoc.split(':')[1])(fullpath=fullpath) is not False
        table,pkey,method = gnrstring.splitAndStrip(lazydoc,sep=',',fixed=3)
        dflt_method = 'create_cached_document_%s' %ext if ext else 'create_cached_document'
        m = getattr(self.db.table(table),(method or dflt_method),None)
        if m:
            self.currentPage = self.dummyPage
            if temp_dbstore:
                self.currentPage.dbstore = temp_dbstore
                self.currentPage.db.currentEnv['storename'] = temp_dbstore
            result = m(pkey)
            return result is not False

    def storageType(self, path_list=None):
        first_segment = path_list[0]
        if ':' in first_segment:
            return first_segment
        else:
            for k in self.storageTypes:
                if first_segment.startswith(k):
                    return k[1:]
    
    def pathListFromUrl(self, url):
        "Returns path_list from given url"
        parsed_url = urlsplit(url)
        path_list = parsed_url.path.split('/')
        return list(filter(None, path_list))

    def storageNodeFromPathList(self, path_list=None, storageType=None):
        "Returns storageNode from path_list"
        if not storageType:
            storageType = self.storageType(path_list)
        if ':' in storageType:
            #site:image -> site
            storage_name, path_list[0] = storageType.split(':', 1)
        elif storageType == 'storage':
            #/_storage/site/pippo -> site
            storage_name, path_list = path_list[1], path_list[2:]
        else:
            #_vol/pippo -> vol
            storage_name = storageType
            path_list.pop(0)

        path = '/'.join(path_list)
        node = self.storageNode('%s:%s'%(storage_name,path),_adapt=False)
        # checked on the node path: the legacy vol: form turns ':' into '/' only there
        if node is not None and (node.path.startswith('/') or '..' in node.path.split('/')):
            return None
        return node

    def storageNodeFromUrl(self, url):
        """Returns the storageNode this site serves at url, None for urls of other hosts,
           of private storages or not served from a storage"""
        external_host = self.external_host
        if not url.startswith(f'{external_host}/'):
            return None
        path_list = self.pathListFromUrl(url[len(external_host):])
        if 'ep_table' in path_list[:3]:
            return self._attachmentNodeFromEndpoint(path_list)
        if path_list and not self.storageType(path_list):
            # the dbstore or domain segment
            path_list = path_list[1:]
        if not path_list or not self.storageType(path_list):
            return None
        node = self.storageNodeFromPathList(path_list)
        if node is None or self.storage_handler.isPrivateNode(node):
            return None
        return node

    def _attachmentNodeFromEndpoint(self, path_list):
        """The file of an attachment served at sys/ep_table/<pkg>/<tbl>/<pkey>/get/filepath,
           when the user of the current page may read it as sys/ep_table would let him"""
        if path_list[:2] != ['sys', 'ep_table']:
            path_list = path_list[1:]
        if path_list[:2] != ['sys', 'ep_table'] or path_list[5:] != ['get', 'filepath']:
            return None
        try:
            tblobj = self.db.table('.'.join(path_list[2:4]))
        except GnrSqlMissingTable:
            return None
        if not hasattr(tblobj, '_atcStorageNode'):
            return None
        readTags = tblobj.column('filepath').attributes.get('readTags')
        if readTags is not False:
            page = self.currentPage
            if page is None or not page.user or \
                    not self.gnrapp.checkResourcePermission(readTags, page.userTags):
                return None
        record = tblobj.record(path_list[4], ignoreMissing=True).output('dict')
        if not record.get('filepath') or not tblobj.recordIsLoadable(record):
            return None
        return tblobj._atcStorageNode(record)

    def _privateAttachmentUrl(self, storageNode, storename=None):
        """For a file in home under the default attachment path of a table whose
           attachments are private (<pkg>_<tbl>/<maintable_id>/<file>): the
           sys/ep_table url of the attachment record holding it, '' when none does.
           None for every other file, served as before. A url without a store looks
           in the root store, then in every store of this instance: StorageNode.url()
           puts none."""
        relpath = self.storage_handler.homeRelativePath(storageNode)
        segments = relpath.split('/') if relpath else []
        if len(segments) < 3:
            return None
        tblobj = self._attachmentTableOfFolder(segments[0])
        if tblobj is None or not tblobj.atc_endpointConfigured():
            return None
        for store in ([storename] if storename else [None, *self._localStores()]):
            with self.db.tempEnv(storename=store):
                pkey = self._attachmentHolding(tblobj, segments[1], relpath)
                if pkey:
                    return self._storeUrl(store, tblobj.endpointPath(pkey, 'get', 'filepath'))
        return ''

    def _localStores(self):
        """The stores of this instance, aux instances left out"""
        stores = {**self.db.dbstores, **self.db.auxstores}
        return [name for name in stores if not name.startswith('instance_')]

    def _attachmentHolding(self, tblobj, maintable_id, relpath):
        """The pkey of the attachment of maintable_id whose filepath, under any storage
           name, is relpath of home"""
        rows = tblobj.query(columns='$id,$filepath', where='$maintable_id=:maintable_id',
                            maintable_id=maintable_id, ignorePartition=True,
                            excludeDraft=False).fetch()
        for row in rows:
            filepath = row['filepath']
            node = self.storageNode(filepath if ':' in filepath else f'home:{filepath}', _adapt=False)
            if node is not None and self.storage_handler.homeRelativePath(node) == relpath:
                return row['pkey']
        return None

    def _storeUrl(self, store, path):
        """externalUrl of path of the store, whose domain it is in multidomain"""
        if not (self.multidomain and store):
            return self.externalUrl(path)
        currentDomain = self.currentDomain
        self.currentDomain = store
        try:
            return self.externalUrl(path)
        finally:
            self.currentDomain = currentDomain

    def _attachmentTableOfFolder(self, folder):
        """The attachment table whose default path starts with folder (<pkg>_<tbl>)"""
        for pkg, package in self.db.packages.items():
            if not folder.startswith(f'{pkg}_'):
                continue
            tblname = f'{folder[len(pkg) + 1:]}_atc'
            if tblname in package.tables:
                tblobj = self.db.table(f'{pkg}.{tblname}')
                if hasattr(tblobj, 'atc_endpointConfigured'):
                    return tblobj
        return None

    def storageDispatcher(self,path_list,environ,start_response,storageType=None,**kwargs):
        storageNode = self.storageNodeFromPathList(path_list, storageType)
        if storageNode is None or self.storage_handler.isPrivateNode(storageNode):
            return self.not_found_exception(environ, start_response)
        attachment_url = self._privateAttachmentUrl(storageNode,
                                                    kwargs.get('temp_dbstore') or kwargs.get('base_dbstore'))
        if attachment_url is not None:
            if not attachment_url:
                return self.not_found_exception(environ, start_response)
            return self.redirect(environ, start_response, location=attachment_url, temporary=True)
        exists = storageNode.exists
        if not exists and '_lazydoc' in kwargs:
            #fullpath = None ### QUI NON DOBBIAMO USARE I FULLPATH
            exists = self.build_lazydoc(kwargs['_lazydoc'],fullpath=storageNode.internal_path,**kwargs) 
            exists = exists and storageNode.exists

        # WHY THIS?
        self.db.closeConnection()
        if not exists:
            if kwargs.get('_lazydoc'):
                headers = []
                start_response('200 OK', headers)
                return ['']
            return self.not_found_exception(environ, start_response)
        return storageNode.serve(environ, start_response,**kwargs)

    def getStaticPath(self, static, *args, **kwargs):
        """TODO

        :param static: TODO"""
        static_name, static_path = static.split(':',1)
        
        symbolic = kwargs.pop('symbolic', False)
        if symbolic:
            return self.storageNode(static, *args).fullpath
        autocreate = kwargs.pop('autocreate', False)
        if not ':' in static:
            return static

        args = self.adaptStaticArgs(static_name, static_path, args)
        static_handler = self.getStatic(static_name)
        if autocreate and static_handler.supports_autocreate:
            assert autocreate == True or autocreate < 0
            if autocreate != True:
                autocreate_args = args[:autocreate]
            else:
                autocreate_args = args
            dest_dir = static_handler.path(*autocreate_args)
            os.makedirs(dest_dir, exist_ok=True)
        dest_path = static_handler.path(*args)
        return dest_path


    def getStaticUrl(self, static, *args, **kwargs):
        """TODO

        :param static: TODO"""
        if not ':' in static:
            return static
        static_name, static_url = static.split(':',1)
        args = self.adaptStaticArgs(static_name, static_url, args)
        return self.storage(static_name).url(*args, **kwargs)

    def adaptStaticArgs(self, static_name, static_path, args):
        """TODO

        :param static_name: TODO
        :param static_path: TODO
        :param args: TODO"""
        args = tuple(static_path.split(os.path.sep)) + args
        if static_name == 'user':
            args = (self.currentPage.user,) + args #comma does matter
        elif static_name == 'conn':
            args = (self.currentPage.connection_id,) + args
        elif static_name == 'page':
            args = (self.currentPage.connection_id, self.currentPage.page_id) + args
        return args

    def getStatic(self, static_name):
        """TODO

        :param static_name: TODO"""
        return self.statics.get(static_name)

    def getApiKeys(self,name):
        node = self.gnrapp.config.getNode(f'api_keys.{name}')
        if node:
            return node.attr

    def exception(self, message):
        """TODO

        :param message: TODO"""
        localizerKw=None
        if self.currentPage and hasattr(self.currentPage, 'localizerKw'):
            localizerKw = self.currentPage.localizerKw
        return  GnrSiteException(message=message,localizerKw=localizerKw)

    def connFolderRemove(self, connection_id=None):
        """
        remove all connection folder to the given connection_id

        if not provide, it will delete all the connection folders
        for connections that do not exist in the register
        """
        if connection_id:
            logger.info("Purging connection folder %s", connection_id)
            shutil.rmtree(os.path.join(self.allConnectionsFolder, connection_id), ignore_errors=True)
        else:
            logger.info("Purging connection folders")
            live_connections=self.register.connections()
            
            connections_folder = self.allConnectionsFolder
            connection_to_remove=[conn_id for conn_id in os.listdir(connections_folder) if conn_id not in live_connections and os.path.isdir(os.path.join(connections_folder, conn_id))]
            for conn_id in connection_to_remove:
                self.connFolderRemove(conn_id)
        

    def onInited(self):
        """Called once on every fresh GnrWsgiSite instantiation."""
        self.initializePackages()

    def on_reloader_restart(self):
        """TODO"""
        self.register.on_reloader_restart()
        #self.shared_data.dump()

    def on_site_stop(self):
        """TODO"""
        self.register.on_site_stop()


    def initializePackages(self):
        """TODO"""
        self.gnrapp.pkgBroadcast('onSiteInited')

    def resource_name_to_path(self, res_id, safe=True):
        """TODO

        :param res_id: TODO
        :param safe: boolean. TODO"""
        project_resource_path = os.path.join(self.site_path, '..', '..', 'resources', res_id)
        if os.path.isdir(project_resource_path):
            return project_resource_path
        if 'resources' in self.gnr_config['gnr.environment_xml']:
            for path in self.gnr_config['gnr.environment_xml'].digest('resources:#a.path'):
                res_path = expandpath(os.path.join(path, res_id))
                if os.path.isdir(res_path):
                    return res_path
        if safe:
            raise Exception('Error: resource %s not found' % res_id)


    def getUrlInfo(self,path_list,request_kwargs=None,default_path=None):
        info = UrlInfo(self,path_list,request_kwargs)
        if not info.relpath and default_path:
            default_info = UrlInfo(self,default_path,request_kwargs)
            default_info.request_args = path_list
            return default_info
        return info

    def find_gnrjs_and_dojo(self):
        """TODO"""
        self.dojo_path = {}
        self.gnr_path = {}
        for lib, path, cdn in self.gnr_config['gnr.environment_xml.static'].digest('js:#k,#a.path,#a.cdn'):
            if lib.startswith('dojo_'):
                self.dojo_path[lib[5:]] = path
            elif lib.startswith('gnr_'):
                self.gnr_path[lib[4:]] = path

    def load_site_config(self,external_site=None):
        """TODO"""
        return PathResolver().get_siteconfig(external_site or self.site_name)

    def external_site_config(self,sitename):
        return self.load_site_config(external_site=sitename)

    @property
    def custom_config(self):
        if not getattr(self,'_custom_config',None):
            custom_config = Bag(self.config)
            preferenceConfig = self.getPreference(path='site_config',pkg='sys')
            if preferenceConfig is not None and preferenceConfig != '':
                for pathlist,node in preferenceConfig.getIndex():
                    v = node.value
                    attr = node.attr
                    currnode = custom_config.getNode(pathlist,autocreate=True)
                    for k,v in list(attr.items()):
                        if v not in ('',None):
                            currnode.attr[k] = v
                    if v and not isinstance(v,Bag):
                        currnode.value = v
            self._custom_config = custom_config
        return self._custom_config

    @property
    def locale(self):
        if self.currentPage:
            return self.currentPage.locale
        return self.server_locale

    def getPackageFolder(self,pkg):
        return self.gnrapp.packages[pkg].packageFolder

    def callExternalUrl(self,url,method=None,**kwargs):
        kwargs = kwargs or dict()
        for k in kwargs:
            kwargs[k] = self.gnrapp.catalog.asTypedText(kwargs[k])
        if method:
            url = '%s/%s' %(url,method)
        url= urllib.request.urlopen(url,urllib.parse.urlencode(kwargs))
        return url.read()

    def callGnrRpcUrl(self,url,method,*args,**kwargs):
        kwargs = kwargs or dict()
        for k in kwargs:
            kwargs[k] = self.gnrapp.catalog.asTypedText(kwargs[k])
        urlargs = [url,method]+list(args)
        url = '/'.join(urlargs)
        headers = {'Content-type': 'application/x-www-form-urlencoded'}
        response = requests.post(url, headers=headers, data=kwargs)
        return self.gnrapp.catalog.fromTypedText(response.text)

    def errorHandler(self, exception=None, **kwargs):
        page = self.currentPage
        if page:
            kwargs.setdefault('user', page.user)
            kwargs.setdefault('user_ip', page.user_ip)
            kwargs.setdefault('user_agent', page.user_agent)
            kwargs.setdefault('page_id', getattr(page, 'page_id', None))
            request = getattr(page, 'request', None)
            if request:
                kwargs['request_uri'] = request.url
                kwargs['request_host'] = request.host_url

        if self.multidomain:
            kwargs.setdefault('current_domain', self.currentDomain)
        error_id = self.gnrapp.errorHandler(exception=exception, **kwargs)
        if error_id and page:
            notify_user = kwargs.get('notify_user')
            if notify_user:
                try:
                    if notify_user is True:
                        notify_user = str(exception)
                    msg = '%s (ref: %s)' % (notify_user, error_id)
                    page.setInClientData('gnr.server_error', msg, fired=True)
                except Exception:
                    logger.debug('Failed to notify user of error %s', error_id)
        if error_id:
            self._sendToErrorEndpoints(error_id, kwargs)
        return error_id

    def _sendToErrorEndpoints(self, error_id, error_info):
        endpoint = self.config['error_handler?error_endpoint']
        if not endpoint:
            return
        error_info['error_id'] = error_id
        Thread(target=self._postToEndpoint,
               args=(endpoint, error_info), daemon=True).start()

    def _postToEndpoint(self, endpoint, error_info):
        try:
            requests.post(endpoint, json=error_info, timeout=5)
        except Exception:
            logger.warning('Failed to send error to endpoint %s', endpoint)

    @deprecated(message='use errorHandler')
    def writeException(self, exception=None, traceback=None):
        return self._writeErrorRecord(exception=exception, error_type='EXC',
                                      traceback=traceback)

    @deprecated(message='use errorHandler')
    def writeError(self, description=None, error_type=None, **kwargs):
        return self._writeErrorRecord(description=description,
                                      error_type=error_type or 'ERR',
                                      error_kwargs=kwargs)

    def rpc_writeError(self, description=None, error_type=None, **kwargs):
        # the record carries the db env: it never goes back to the client
        page = self.currentPage
        if not page or not page.avatar:
            return
        self._writeErrorRecord(description=description,
                               error_type=error_type or 'ERR',
                               error_kwargs=kwargs)

    def _writeErrorRecord(self, error_kwargs=None, **kwargs):
        try:
            if error_kwargs is not None:
                error_data = Bag({k: v for k, v in self.db.currentEnv.items()
                                  if not k.startswith('_')})
                error_data.update(error_kwargs)
                kwargs['traceback'] = error_data
            error_id = self.errorHandler(**kwargs)
            if not error_id or not self.db.package('sys'):
                return None
            with self.db.tempEnv(connectionName='system', storename=self.db.rootstore):
                record = self.db.table('sys.error').record(
                    error_code=error_id, ignoreMissing=True,
                    ignoreDuplicate=True).output('dict') or None
                self.db.rollback()
                return record
        except Exception:
            logger.exception('Failed to write error %s',
                             kwargs.get('description') or kwargs.get('exception'))


    def loadResource(self, pkg, *path):
        """TODO

        :param pkg: the :ref:`package <packages>` object
        :param *path: TODO"""
        return self.resource_loader.loadResource(*path, pkg=pkg)

    def get_path_list(self, path_info):
        """TODO

        :param path_info: TODO"""
        # No path -> indexpage is served
        if path_info == '/' or path_info == '':
            path_info = self.indexpage
        path_list = path_info.strip('/').split('/')
        path_list = [p for p in path_list if p]
        return path_list

    def _get_home_uri(self):
        if self.multidomain:
            return f'{self.default_uri}{self.currentDomain}/'
        if self.currentPage and self.currentPage.dbstore:
            return '%s%s/' % (self.default_uri, self.currentPage.dbstore)
        else:
            return self.default_uri

    home_uri = property(_get_home_uri)

    def parse_request_params(self, request):
        """TODO

        :param params: TODO"""
        out_dict = dict()
        for source in (request.values, request.files):
            for name,value in source.lists():
                try:
                    name = str(name)
                    if len(value)==1:
                        out_dict[name]=value[0]
                    else:
                        out_dict[name] = value
                except UnicodeDecodeError:
                    self.errorHandler(
                        description='UnicodeDecodeError parsing request parameter',
                        loglevel='warning', origin='data'
                    )
        return out_dict

    @property
    def dummyPage(self):
        environ_builder = EnvironBuilder(method='GET',base_url=self.external_host,path='/sys/headless')
        request = Request(environ_builder.get_environ())
        response = Response()
        page = self.resource_loader(['sys', 'headless'], request, response)
        page.locale = self.server_locale
        return page
    
    
    def get_mobile_app_config(self,mobile_os=None):
        bundles = self.getResource('mobile_app/bundles.xml')
        if bundles:
            try:
                bundles = Bag(bundles)['#0']
            except Exception as e:
                bundles = None
                logger.error("Mobile app bundles %s file exists but can't be read: %s", bundles, e)
                
        if not bundles:
            # Backward compatibility: prefer mobile_app/bundles.xml resource
            bundles = self.gnrapp.config['mobile_app']
            
        if not bundles:
            return {}
        
        if mobile_os:
            return bundles.getAttr(mobile_os) or {}
        return {k:bundles.getAttr(k) for k in bundles.keys()}

    def is_mobile_app_enabled(self):
        mobile_config = self.get_mobile_app_config()
        return (mobile_config.get('ios',{}).get('store_url') \
                or mobile_config.get('android',{}).get('store_url')) is not None

    def get_genroapp_download_url(self, platform):
        """Return the GenroApp download link for a desktop platform.

        :param platform: the platform part of ``connection.user_device``
                         (``mac``, ``windows``, ``linux``)

        A ``download_url`` on the platform node of ``mobile_app/bundles.xml``
        overrides the public link published by Softwell."""
        return self.get_mobile_app_config(platform).get('download_url') \
            or GENROAPP_DOWNLOADS.get(platform)

    def get_logged_connection(self):
        """The register item of the connection named by the cookie of the current request,
        None when it belongs to no logged user."""
        cookie = GnrWebRequest(self.currentRequest).get_cookie(
            self.currentDomainIdentifier, 'marshal', secret=self.config['secret'] or self.site_name)
        if not cookie:
            return None
        cookie = dict(cookie)
        connection = self.register.connection(cookie.get('connection_id'))
        if not connection or connection['user'] != cookie.get('user') or not connection.get('user_id'):
            return None
        return connection

    def get_genroapp_modules_path(self):
        """Return the resolved folder of the GenroApp modules signed by Softwell
        for this site, or ``None`` when the site has none."""
        path = os.path.realpath(self.getStaticPath(GENROAPP_MODULES))
        return path if os.path.isdir(path) else None


    
    def getResource(self, path, ext=None, pkg=None):
        return self.resource_loader.getResource(path, ext=ext, pkg=pkg)

    def virtualPage(self, table=None,table_resources=None,py_requires=None):
        page = self.dummyPage
        if table and table_resources:
            for path in table_resources.split(','):
                page.mixinTableResource(table=table,path=path)

        if py_requires:
            for path in py_requires.split(','):
                page.mixinComponent(path)
        return page

    def dispatcher(self, environ, start_response):
        request = Request(environ)
        self.currentRequest = request
        request.max_form_memory_size = 100_000_000
        self.currentDomain = self.rootDomain

        try:
            try:
                result = self._dispatcher(environ, start_response)
            except Exception as e:
                self.raiseIfDeveloper()
                self.errorHandler(exception=e, traceback=True)
                exc = InternalServerError(
                    description='Internal server error; SCRIPT_NAME=%r; PATH_INFO=%r;'
                    % (environ.get('SCRIPT_NAME'), environ.get('PATH_INFO')))
                result = exc(environ, start_response)
            finally:
                self.cleanup()
                # Do not re-set currentDomain here: cleanup() already reset it
                # to None, which pops this thread's entry from the underlying
                # ThreadedDict. Assigning rootDomain again would re-add a
                # {tid: '_main_'} entry that is never removed, i.e. the same
                # unbounded thread-local growth fixed for currentRequest/
                # currentPage in #379. The currentDomain getter already falls
                # back to rootDomain when unset, so no re-assignment is needed.
        except BaseException:
            request.close()
            raise
        # Upload streams may back a streaming response; keep them alive
        # until the server closes the response iterable.
        return _RequestClosingIterator(result, request)

    def raiseIfDeveloper(self, exception=None):
        page = self.currentPage
        if self.debug and page and page.isDeveloper():
            if exception is not None:
                raise exception
            raise

    @property
    def external_host(self):
        if (self.currentPage and hasattr(self.currentPage,'request')):
            external_host = self.currentPage.external_host
        else:
            external_host = self.configurationItem('wsgi?external_host',mandatory=True)
        external_host = (external_host or '').rstrip('/')
        # Include domain in external_host for absolute URLs in multidomain mode
        if self.multidomain and self.currentDomain:
            external_host = f'{external_host}/{self.currentDomain}'
        return external_host
    
    @property
    def external_secret(self):
        return getEnvironmentItem('external_secret',default=getUuid(),update=True)
        
    def configurationItem(self,path,mandatory=False):
        result = self.config[path]
        if mandatory and result is None:
            logger.warning('Missing mandatory configuration item: %s' %path)
        return result
    
    def pwa_config(self):
        pwa = self.config['pwa']
        if pwa:
            result = {}
            for k,v in pwa.items():
                result[k] = v.replace('\t','').replace('\n','').replace('\r','').strip()
            return result
        return self.config.getAttr('pwa')

    @functools.lru_cache
    def lookup_webtools_static_route(self, request_path):
        return self.webtools_static_routes.get(request_path, None)

    def _dispatcher(self, environ, start_response):
        """Main :ref:`wsgi` dispatcher, serve static files and
        self.createWebpage for :ref:`gnrcustomwebpage`
        :param environ: TODO
        :param start_response: TODO"""
        
        self.currentPage = None
        t = time()
        request = self.currentRequest
        response = Response()

        # default mime type
        response.mimetype = 'text/html'
        request_kwargs = self.parse_kwargs(self.parse_request_params(request))
        
        # Url parsing start
        path_list = self.get_path_list(request.path)

        # lookup webtools static routes
        webtool_static_route_handler = self.lookup_webtools_static_route(request.path)
        if webtool_static_route_handler:
            return self.serve_tool(['_tools', webtool_static_route_handler], environ, start_response, **request_kwargs)

        # can this be moved?
        if path_list == ['favicon.ico']:
            path_list = ['_site', 'favicon.ico']
            self.log_print('', code='FAVICON')

        # can this be moved?
        if path_list == ['_pwa_worker.js']:
            path_list = ['_rsrc','common', 'pwa','worker.js']
            # return response(environ, start_response)


        self.currentAuxInstanceName = request_kwargs.get('aux_instance')
        user_agent = request.user_agent.string or ''
        isMobile = len(IS_MOBILE.findall(user_agent))>0
        if isMobile:
            request_kwargs['_mobile'] = True
        request_kwargs.pop('_no_cache_', None)
        download_name = request_kwargs.pop('_download_name_', None)

        # Route the request: extract domain/dbstore from path
        router = DbStoreRouter(self, path_list, request_kwargs, request_path=request.path)
        if not router.route():
            return NotFound()(environ, start_response)
        if router.redirect_to:
            return redirect(router.redirect_to,code=301)(environ, start_response)
        router.register_aux_instance_stores()
        # Sync currentDomain with database environment
        self.db.currentEnv['currentDomain'] = self.currentDomain
        path_list = router.path_list or ['index']

        first_segment = path_list[0]
        last_segment = path_list[-1]
        # this can be moved.
        if first_segment == '_ping':
            try:
                self.log_print('kwargs: %s' % str(request_kwargs), code='PING')
                result = self.serve_ping(response, environ, start_response, **request_kwargs)
                if not isinstance(result, (bytes,str)):
                    return result
                response = self.setResultInResponse(result, response, info_GnrTime=time() - t)
                self.cleanup()
            except Exception as exc:
                raise
            finally:
                self.cleanup()
            return response(environ, start_response)

        # this can be moved
        if first_segment == '_pwa_manifest.json':
            try:
                result = self.serve_manifest(response, environ, start_response, **request_kwargs)
                if not isinstance(result, (bytes,str)):
                    return result
                response = self.setResultInResponse(result, response)
                self.cleanup()
            except Exception as exc:
                raise
            finally:
                self.cleanup()
            return response(environ, start_response)
        if first_segment == '_beacon':
            try:
                method = request_kwargs.pop('method',None)
                if method:
                    handler = getattr(self,method,None)
                    if handler and hasattr(handler,'beacon'):
                        handler(**request_kwargs)
                self.cleanup()
            except Exception as exc:
                raise
            finally:
                self.cleanup()
            return response(environ, start_response)

        #static elements that doesn't have .py extension in self.root_static
        if self.root_static and not first_segment.startswith('_') and '.' in last_segment and not (':' in first_segment):
            if last_segment.split('.')[-1]!='py':
                path_list = self.root_static.split('/')+path_list
                first_segment = path_list[0]
        storageType = self.storageType(path_list)
        if storageType:
            self.log_print('%s : kwargs: %s' % (path_list, str(request_kwargs)), code='STORAGE')
            return self.storageDispatcher(path_list, environ, start_response, 
                                                        storageType=storageType, **request_kwargs)
        elif first_segment.startswith('_tools'):
            self.log_print('%s : kwargs: %s' % (path_list, str(request_kwargs)), code='TOOLS')
            return self.serve_tool(path_list, environ, start_response, **request_kwargs)
        elif first_segment.startswith('_'):
            self.log_print('%s : kwargs: %s' % (path_list, str(request_kwargs)), code='STATIC')
            try:
                return self.statics.static_dispatcher(path_list, environ, start_response, **request_kwargs)
            except GnrDebugException as exc:
                raise
            except Exception as exc:
                return self.not_found_exception(environ,start_response)
        else:
            self.log_print('%s : kwargs: %s' % (path_list, str(request_kwargs)), code='RESOURCE')
            try:
                page = self.resource_loader(path_list, request, response, environ=environ,request_kwargs=request_kwargs)
                if page:
                    page.download_name = download_name
            except HTTPException as exc:
                return exc(environ, start_response)
            except Exception as exc:
                logger.exception("wsgisite.dispatcher: self.resource_loader failed with non-HTTP exception.")
                logger.exception(str(exc))
                raise

            if getattr(page, '__gramlot_page__', False):
                from gnr.web.gramlotpage import GramlotPage
                if isinstance(page, GramlotPage):
                    try:
                        return page.serve(request, response)(environ, start_response)
                    finally:
                        self.cleanup()

            if not (page and page._call_handler):
                return self.not_found_exception(environ, start_response)
            self.currentPage = page
            self.onServingPage(page)
            try:
                result = page()
                if page.download_name:
                    download_name = str(page.download_name)
                    content_type = getattr(page,'forced_mimetype',None) or mimetypes.guess_type(download_name)[0]
                    if content_type:
                        page.response.content_type = content_type
                    page.response.add_header("Content-Disposition", str("attachment; filename=%s" %download_name))

                try:
                    file_types = file, io.IOBase
                except NameError:
                    file_types = (io.IOBase,)
                if isinstance(result, file_types):
                    return self.statics.fileserve(result, environ, start_response,nocache=True,download_name=page.download_name)
            except GnrUnsupportedBrowserException:
                return self.serve_htmlPage('html_pages/unsupported.html', environ, start_response)
            except NotFound:
                return self.serve_htmlPage('html_pages/missing_result.html', environ, start_response)
            finally:
                self.onServedPage(page)
                
            response = self.setResultInResponse(
                result, response, info_GnrTime=time() - t,
                info_GnrSqlTime=page.sql_time, info_GnrSqlCount=page.sql_count,
                info_GnrXMLTime=getattr(page,'xml_deltatime',None),
                info_GnrXMLSize=getattr(page,'xml_size',None),
                forced_headers=page.getForcedHeaders(),
                mimetype=getattr(page,'forced_mimetype',None)
            )

            return response(environ, start_response)

    def serve_htmlPage(self, htmlPageName, environ, start_response):
        uri = self.dummyPage.getResourceUri(htmlPageName)
        if uri:
            path_list = uri[1:].split('/')
            return self.statics.static_dispatcher(path_list, environ, start_response,nocache=True)



    @extract_kwargs(info=True)
    def setResultInResponse(self, result, response,info_kwargs=None,forced_headers=None,**kwargs):
        """TODO

        :param result: TODO
        :param response: TODO
        :param totaltime: TODO"""
        if forced_headers:
            for k,v in list(forced_headers.items()):
                response.headers[k] = str(v)
        for k,v in list(info_kwargs.items()):
            if v is not None:
                v=str(v)
                response.headers['X-%s' %k] = v
        if isinstance(result, str):
            #response.mimetype = kwargs.get('mimetype') or 'text/plain'

            response.mimetype = kwargs.get('mimetype') or response.mimetype or 'text/plain'
            logger.debug(f'response mimetipe {response.mimetype} content_type {response.content_type}')
            response.data=result # PendingDeprecationWarning: .unicode_body is deprecated in favour of Response.text
        
        elif isinstance(result, (bytes,str)):
            response.data=result
        elif isinstance(result, Response):
            response = result
        elif isinstance(result, Bag):
            # A Bag is callable (Bag.__call__) but is regular page/rpc result
            # data, not a WSGI app, so it must be serialised here rather than
            # reaching the branch below: returned as a WSGI application it
            # would later be invoked as response(environ, start_response) and
            # raise a TypeError, since Bag.__call__ takes 0 or 1 argument.
            # Same serialisation the method= entry point applies through
            # GnrWebPageRpc.result_xml.
            response.mimetype = kwargs.get('mimetype') or 'text/xml'
            response.data = result.toXml(unresolved=True, omitUnknownTypes=True)
        elif callable(result):
            # Objects that ARE the WSGI response: werkzeug HTTPException
            # instances, GnrWsgiSite.forbidden_exception and friends.
            response = result
        return response

    def onServingPage(self, page):
        """TODO

        :param page: TODO"""
        pass

    def onServedPage(self, page):
        """TODO

        :param page: TODO"""
        pass

    @metadata(beacon=True)
    def onClosedPage(self, page_id=None, **kwargs):
        """Drops page when closing: the beacon is all a closed page sends,
        so its end is logged, and the cleanup given its chance, from here."""
        self.register.drop_page(page_id)
        self.resource_loader.drop_page_class_cache(page_id)
        if page_id:
            with self._sessionLogEnv():
                self.pageLog('close', page_id=page_id)
        self._maybeRunCleanup()

    def cleanup(self):
        """clean up"""
        debugger = getattr(self.currentPage,'debugger',None)
        if debugger:
            debugger.onClosePage()
        self.currentPage = None
        self.db.closeConnection()
        # cleanup thread storage
        self.currentPage = None
        self.currentRequest = None
        self.currentAuxInstanceName = None
        self.currentDomain = None

    def serve_tool(self, path_list, environ, start_response, **kwargs):
        """TODO

        :param path_list: TODO
        :param environ: TODO
        :param start_response: TODO"""
        toolname = path_list[1]
        args = path_list[2:]
        tool = self.load_webtool(toolname)
        if not tool:
            return self.not_found_exception(environ, start_response)
        tool.site = self
        response = Response()
        kwargs['environ'] = environ
        kwargs['response'] = response
        result = tool(*args, **kwargs)
        content_type = getattr(tool, 'content_type', 'text/plain')
        response.mimetype = content_type
        headers = getattr(tool, 'headers', [])
        download_name = getattr(tool, 'download_name', None)
        if download_name:
            headers.append(("Content-Disposition", f"attachment; filename={download_name}"))
        for header_name, header_value in headers:
            response.headers[header_name] = header_value
        if isinstance(result, Response):
            response = result
        else:
            response.data=result
        return response(environ, start_response)

    def load_webtool(self, tool_name):
        """TODO

        :param tool_name: the tool name"""
        webtool = self.webtools.get(tool_name)
        if webtool:
            return webtool()

    def request_url(self,environ):
        return Request(environ).url

    def not_found_exception(self, environ, start_response, debug_message=None):
        """TODO

        :param environ: TODO
        :param start_response: add??
        :param debug_message: TODO"""
        exc = NotFound(
                description='The resource at %s could not be found; SCRIPT_NAME=%r; PATH_INFO=%r; debug: %s'
                % (self.request_url(environ), environ.get('SCRIPT_NAME'), environ.get('PATH_INFO'),
                   debug_message or '(none)'))
        return exc(environ, start_response)

    def redirect(self, environ, start_response, location=None,temporary=False):
        if temporary:
            exc = redirect(location, code=307)
        else:
            exc = redirect(location, code=301)
        return exc(environ, start_response)

    def unauthorized_exception(self, environ, start_response, debug_message=None):
        """Returns a 401 Unauthorized exception response
        :param environ: WSGI environ dict
        :param start_response: WSGI start_response callable
        :param debug_message: Optional debug message to include in the exception description"""
        exc = Unauthorized(
                description='Authentication is required to access %s; SCRIPT_NAME=%r; PATH_INFO=%r; debug: %s'
                % (self.request_url(environ), environ.get('SCRIPT_NAME'), environ.get('PATH_INFO'),
                   debug_message or '(none)'))
        return exc(environ, start_response)

    def forbidden_exception(self, environ, start_response, debug_message=None):
        """Returns a 403 Forbidden exception response
        :param environ: WSGI environ dict
        :param start_response: WSGI start_response callable
        :param debug_message: Optional debug message to include in the exception description"""
        exc = Forbidden(
                description='The resource at %s could not be viewed; SCRIPT_NAME=%r; PATH_INFO=%r; debug: %s'
                % (self.request_url(environ), environ.get('SCRIPT_NAME'), environ.get('PATH_INFO'),
                   debug_message or '(none)'))
        return exc(environ, start_response)

    def failed_exception(self, message, environ, start_response, debug_message=None):
        """TODO

        :param message: TODO
        :param environ: TODO
        :param start_response: add??
        :param debug_message: TODO"""
        if '%%s' in message:
            message = message % self.request_url(environ)
        exc = PreconditionFailed(
                description='%s; SCRIPT_NAME=%r; PATH_INFO=%r; debug: %s'
                % (message, environ.get('SCRIPT_NAME'), environ.get('PATH_INFO'),
                   debug_message or '(none)'))
        return exc(environ, start_response)

    def client_exception(self, message, environ):
        """TODO

        :param message: TODO
        :param environ: TODO"""
        message = 'ERROR REASON : %s' % message
        exc = BadRequest(
                description='%s; SCRIPT_NAME=%r; PATH_INFO=%r'
                % (message, environ.get('SCRIPT_NAME'), environ.get('PATH_INFO')))
        return exc

    def build_wsgiapp(self, options=None):
        """Build the wsgiapp callable wrapping self.dispatcher with WSGI middlewares"""
        wsgiapp = self.dispatcher
        if 'sentry' in self.config:
            try:
                import sentry_sdk
                from sentry_sdk.integrations.wsgi import SentryWsgiMiddleware
                from sentry_sdk import set_tags
                set_tags({"genropy_instance": self.site_name})
                sentry_sdk.init(
                    dsn=self.config['sentry?pydsn'],
                    traces_sample_rate=float(self.config['sentry?traces_sample_rate']) if self.config['sentry?traces_sample_rate'] else 1.0,
                    profiles_sample_rate=float(self.config['sentry?profiles_sample_rate']) if self.config['sentry?profiles_sample_rate'] else 1.0)
                wsgiapp = SentryWsgiMiddleware(wsgiapp)
            except Exception as e:
                logger.error(f"Sentry support has been disabled due to configuration errors: {e}")

        if boolean(self.config['wsgi?compression']):
            min_size = int(self.config['wsgi?compression_min_size'] or 500)
            level = int(self.config['wsgi?compression_level'] or 6)
            wsgiapp = GzipMiddleware(wsgiapp, minimum_size=min_size, compression_level=level)
            logger.info(f"Gzip compression enabled (min_size={min_size}, level={level})")

        # when the application is executed being a reverse proxy / ssl terminator,
        # werkzeug needs this middleware to compute the correct external host
        # which is used by externalUrl in the Site object when the value is
        # computed using the request data.
        # Limited to Kubernetes environment for initial staging testing
        if os.environ.get("KUBERNETES_SERVICE_HOST", None):
            wsgiapp = ProxyFix(wsgiapp, x_for=1, x_proto=1, x_host=1)
        return wsgiapp

    def build_gnrapp(self, options=None):
        """Builds the GnrApp associated with this site"""
        instance_path = os.path.join(self.site_path, 'instance')
        if not os.path.isdir(instance_path):
            instance_path = self.getInstanceFolder()
        if not os.path.isdir(instance_path):
            instance_path = self.config['instance?path'] or self.config['instances.#0?path']
        self.instance_path = instance_path
        restorepath = options.restore if options else None
        # --xpr of gnr web serve, already parsed by the server: the other commands building a site have no such option
        experimental_config = getattr(options, 'experimental_config', None)
        restorefiles=[]
        if self.remote_db:
            instance_path = '%s:%s' %(instance_path,self.remote_db)
        app = GnrWsgiWebApp(instance_path, site=self,restorepath=restorepath,
                            custom_config=experimental_config)
        self.config.setItem('instances.app', app, path=instance_path)
        return app

    def onAuthenticated(self, avatar):
        """TODO

        :param avatar: the avatar (user that logs in)"""
        self.gnrapp.pkgBroadcast('onAuthenticated',avatar)

    def checkPendingConnection(self):
        """Close the log rows a previous run left open for the current domain."""
        if self.connectionLogEnabled:
            # FIXME: evaluate methods to remove this dependency from a package
            with self._sessionLogEnv():
                self.db.table('adm.connection').dropExpiredConnections()

    def pageLog(self, event, page_id=None, end_ts=None):
        """Record a page event in adm.served_page

        :param event: 'open', 'close' or 'expire'
        :param page_id: the 22 characters page id
        :param end_ts: when the page ended, if not now"""
        if self.connectionLogEnabled == 'A':
            self.db.table('adm.served_page').pageLog(event, page_id=page_id, end_ts=end_ts)

    def connectionLog(self, event, connection_id=None, end_ts=None):
        """Record a connection event in adm.connection

        :param event: 'open', 'close' or 'expire'
        :param connection_id: the 22 characters connection id
        :param end_ts: when the connection ended, if not now"""
        if self.connectionLogEnabled:
            self.db.table('adm.connection').connectionLog(event, connection_id=connection_id, end_ts=end_ts)

    def setPreference(self, path, data, pkg=''):
        """TODO

        :param path: TODO
        :param data: TODO
        :param pkg: the :ref:`package <packages>` object"""
        if self.db.package('adm'):
            pkg = pkg or self.currentPage.packageId
            self.db.table('adm.preference').setPreference(path, data, pkg=pkg)

    def getPreference(self, path, pkg=None, dflt=None, mandatoryMsg=None):
        """TODO

        :param path: TODO
        :param pkg: the :ref:`package <packages>` object
        :param dflt: TODO"""
        if self.db.package('adm'):
            pkg = pkg or self.currentPage.packageId
            return self.db.table('adm.preference').getPreference(path, pkg=pkg, dflt=dflt, mandatoryMsg=mandatoryMsg)

    def getUserPreference(self, path, pkg=None, dflt=None, username=None):
        """TODO

        :param path: TODO
        :param pkg: the :ref:`package <packages>` object
        :param dflt: TODO
        :param username: TODO"""
        if self.db.package('adm'):
            page = self.currentPage
            username = username or (page.user if page else None)
            if not username:
                return dflt
            pkg = pkg or (page.packageId if page else None)
            return self.db.table('adm.user').getPreference(path=path, pkg=pkg, dflt=dflt, username=username)

    def setUserPreference(self, path, data, pkg=None, username=None):
        """TODO

        :param path: TODO
        :param data: TODO
        :param pkg: the :ref:`package <packages>` object
        :param username: TODO"""
        if self.db.package('adm'):
            page = self.currentPage
            username = username or (page.user if page else None)
            if not username:
                return
            pkg = pkg or (page.packageId if page else None)
            self.db.table('adm.user').setPreference(path, data, pkg=pkg, username=username)

    @property
    def ukeInstanceId(self):
        if not getattr(self,'_ukeInstanceId',None):
            r = self.db.table('uke.instance').getInstanceRecord()
            self._ukeInstanceId = r['id']
            ukeInstance = self.db.application.getAuxInstance('uke')
            if ukeInstance:
                if not ukeInstance.db.table('uke.instance').existsRecord(r['id']):
                    ukeInstance.db.table('uke.instance').insert(r)
                    ukeInstance.db.commit()
        return self._ukeInstanceId

    def dropConnectionFolder(self, connection_id=None):
        """:param connection_id: TODO"""
        connectionFolder = self.allConnectionsFolder
        if connection_id:
            connectionFolder = os.path.join(connectionFolder, connection_id)
        for root, dirs, files in os.walk(connectionFolder, topdown=False):
            for name in files:
                os.remove(os.path.join(root, name))
            for name in dirs:
                os.rmdir(os.path.join(root, name))
        if connection_id:
            os.rmdir(connectionFolder)

    def lockRecord(self, page, table, pkey):
        """TODO

        :param page: TODO
        :param table: the :ref:`database table <table>` name on which the query will be executed,
                      in the form ``packageName.tableName`` (packageName is the name of the
                      :ref:`package <packages>` to which the table belongs to)
        :param pkey: the record :ref:`primary key <pkey>`"""
        if 'sys' in self.gnrapp.db.packages:
            return self.gnrapp.db.table('sys.locked_record').lockRecord(page, table, pkey)

    def unlockRecord(self, page, table, pkey):
        """TODO

        :param page: TODO
        :param table: the :ref:`database table <table>` name on which the query will be executed,
                      in the form ``packageName.tableName`` (packageName is the name of the
                      :ref:`package <packages>` to which the table belongs to)
        :param pkey: the record :ref:`primary key <pkey>`"""
        if 'sys' in self.gnrapp.db.packages:
            return self.gnrapp.db.table('sys.locked_record').unlockRecord(page, table, pkey)

    def clearRecordLocks(self, **kwargs):
        pass


    def onClosePage(self, page):
        """A method called on when a page is closed on the client

        :param page: the :ref:`webpage` being closed"""
        page_id = page.page_id

        self.pageLog('close', page_id=page_id)
        self.clearRecordLocks(page_id=page_id)
        page._closed = True
        self._maybeRunCleanup()

    def _maybeRunCleanup(self):
        """Lottery + atomic claim + spawn cleanup thread.

        Runs only when the local lottery (cleanup_threshold) wins AND
        the daemon's claim_cleanup gates the call by interval.

        cleanup_threshold is a percentage in [0, 100]. The default 5
        means there is a 5% chance, per page-close event, that this
        worker attempts to spawn a cleanup pass. The interval gate on
        the daemon (cleanup_interval_minutes) ensures that even when
        the lottery fires often, only one pass runs per interval."""
        if random.random() * 100 >= self.cleanup_threshold:
            return
        interval_seconds = self.cleanup_interval_minutes * 60
        try:
            won = self.register.claim_cleanup(interval_seconds)
        except Exception:
            logger.exception("claim_cleanup failed")
            return
        if not won:
            return
        Thread(target=self._runCleanupThread, kwargs=dict(domain=self.currentDomain),
               daemon=True).start()

    def _runCleanupThread(self, domain=None):
        try:
            self._runCleanup(domain=domain)
        finally:
            self.db.closeConnection()

    def _runCleanup(self, domain=None):
        """Clean the folders of one domain, in whatever thread.

        The on-event pass runs in a thread of its own, where currentDomain
        is unset and falls back to the root domain: the caller hands over
        the domain it claimed the cleanup on, or the register and the
        folders of the workspace would never be the ones walked. Without a
        domain the walk takes the caller's, and leaves it alone: a request
        thread still has its own rpc to finish on that register."""
        if domain is None:
            self._cleanupConnectionFolders()
            return
        self.currentDomain = domain
        try:
            self._cleanupConnectionFolders()
        finally:
            self.currentDomain = None

    def _cleanupConnectionFolders(self):
        """Drops stale pages/connections from the register of the current
        domain and removes their filesystem folders under _connections/.

        Walks _connections/ and the live connections once. For each entry:
        - if not in live connections AND old enough -> rmtree
        - if in live connections -> expire stale pages of that connection
          (drop from register + rmtree their per-page subfolders) and
          expire the connection itself if stale (drop + rmtree).

        A connection has a folder only once one of its pages writes a
        file: the live ones are walked whether they have it or not.

        Idempotent and safe to call concurrently: register expire methods
        and rmtree(ignore_errors=True) tolerate concurrent state changes."""
        try:
            live_connections = self.register.connections()
        except Exception:
            logger.exception("Cleanup failed reading register")
            return
        folders = []
        if os.path.isdir(self.allConnectionsFolder):
            folders = os.listdir(self.allConnectionsFolder)
        dropped_pages = 0
        dropped_connections = 0
        removed_folders = 0
        connection_max_age_seconds = self.connection_max_age
        for entry in folders + [c for c in live_connections if c not in folders]:
            path = os.path.join(self.allConnectionsFolder, entry)
            if entry not in live_connections:
                if not os.path.isdir(path):
                    continue
                try:
                    age = time() - os.stat(path).st_mtime
                except OSError:
                    continue
                if age < connection_max_age_seconds:
                    continue
                shutil.rmtree(path, ignore_errors=True)
                removed_folders += 1
                continue
            try:
                stale_pages = self.register.expire_pages(entry)
            except Exception:
                logger.exception("expire_pages failed for %s", entry)
                stale_pages = {}
            for page_id in stale_pages:
                shutil.rmtree(os.path.join(path, page_id), ignore_errors=True)
                dropped_pages += 1
            try:
                connection_end_ts = self.register.expire_connection(entry)
            except Exception:
                logger.exception("expire_connection failed for %s", entry)
                connection_end_ts = None
            if connection_end_ts:
                shutil.rmtree(path, ignore_errors=True)
                dropped_connections += 1
            if stale_pages or connection_end_ts:
                try:
                    self._logExpired(entry, stale_pages, connection_end_ts)
                except Exception:
                    logger.exception("Session log update failed for %s", entry)
        if dropped_pages or dropped_connections or removed_folders:
            logger.info("Cleanup: dropped %d pages, %d connections, "
                        "removed %d orphan folders",
                        dropped_pages, dropped_connections, removed_folders)

    def _sessionLogEnv(self):
        """The db environment of the current domain: outside a page nothing
        else points the db at the store the domain logs its sessions in."""
        domain = self.currentDomain
        storename = domain if self.multidomain and domain != self.rootDomain else None
        return self.db.tempEnv(storename=storename, currentDomain=domain)

    def _logExpired(self, connection_id, stale_pages, connection_end_ts):
        with self._sessionLogEnv():
            for page_id, end_ts in stale_pages.items():
                self.pageLog('expire', page_id=page_id, end_ts=end_ts)
            if connection_end_ts:
                self.connectionLog('expire', connection_id=connection_id, end_ts=connection_end_ts)

    def sqlDebugger(self,**kwargs):
        page = self.currentPage
        if page and self.debug and page.debug_sql:
            page.dev.sqlDebugger.output(page, **kwargs)
            page.sql_count = page.sql_count + 1
            page.sql_time = page.sql_time + kwargs.get('delta_time',0)

    def _get_currentPage(self):
        """property currentPage it returns the page currently used in this thread"""
        return self._currentPages.get()

    def _set_currentPage(self, page):
        """set currentPage for this thread"""
        self._currentPages.set(page)

    currentPage = property(_get_currentPage, _set_currentPage)

    def _get_currentAuxInstanceName(self):
        """property currentAuxInstanceName it returns the page currently used in this thread"""
        return self._currentAuxInstanceNames.get()

    def _set_currentAuxInstanceName(self, auxInstance):
        """set currentAuxInstanceName for this thread"""
        self._currentAuxInstanceNames.set(auxInstance)

    currentAuxInstanceName = property(_get_currentAuxInstanceName, _set_currentAuxInstanceName)

    def _get_currentRequest(self):
        """property currentRequest it returns the request currently used in this thread"""
        return self._currentRequests.get()

    def _set_currentRequest(self, request):
        """set currentRequest for this thread"""
        self._currentRequests.set(request)

    currentRequest = property(_get_currentRequest, _set_currentRequest)

    def _get_currentDomain(self):
        """property currentDomain - returns the domain currently used in this thread.

        Returns rootDomain (_main_) as default if not explicitly set.
        In request context, dispatcher sets this at the start of each request.
        """
        return self._currentDomains.get() or self.rootDomain

    def _set_currentDomain(self, domain):
        """set currentDomain for this thread"""
        self._currentDomains.set(domain)

    currentDomain = property(_get_currentDomain, _set_currentDomain)

    def callTableScript(self, page=None, table=None, respath=None, class_name=None, runKwargs=None, **kwargs):
        """Call a script from a table's resources (e.g: ``_resources/tables/<table>/<respath>``).

        This is typically used to customize prints and batch jobs for a particular installation

        :param page: TODO
        :param table: the :ref:`database table <table>` name on which the query will be executed,
                      in the form ``packageName.tableName`` (packageName is the name of the
                      :ref:`package <packages>` to which the table belongs to)
        :param respath: TODO
        :param class_name: TODO
        :param runKwargs: TODO"""
        script = self.loadTableScript(page=page, table=table, respath=respath, class_name=class_name)
        if runKwargs:
            for k, v in list(runKwargs.items()):
                kwargs[str(k)] = v
        result = script(**kwargs)
        return result

    def loadTableScript(self, page=None, table=None, respath=None, class_name=None,**kwargs):
        """TODO

        :param page: TODO
        :param table: the :ref:`database table <table>` name on which the query will be executed,
                      in the form ``packageName.tableName`` (packageName is the name of the
                      :ref:`package <packages>` to which the table belongs to)
        :param respath: TODO
        :param class_name: TODO"""
        return self.resource_loader.loadTableScript(page=page, table=table, respath=respath, class_name=class_name,**kwargs)

    def _get_resources(self):
        if not hasattr(self, '_resources'):
            self._resources = self.resource_loader.site_resources()
        return self._resources

    resources = property(_get_resources)

    def _get_resources_dirs(self):
        if not hasattr(self, '_resources_dirs'):
            # Build locally and publish complete: assigning the attribute first and
            # reversing in place afterwards exposes a half-initialized list to
            # concurrent readers (see issue #984).
            dirs = list(self.resources.values())
            dirs.reverse()
            self._resources_dirs = dirs
        return self._resources_dirs

    resources_dirs = property(_get_resources_dirs)

    def pkg_page_url(self, pkg, *args):
        """TODO

        :param pkg: the :ref:`package <packages>` object"""
        return ('%s%s/%s' % (self.home_uri, pkg, '/'.join(args))).replace('//', '/')

    def webtools_url(self, tool, **kwargs):
        """TODO

        :param tool: TODO"""
        kwargs_string = '&'.join(['%s=%s' % (k, v) for k, v in list(kwargs.items())])
        return '%s%s_tools/%s?%s' % (self.external_host, self.home_uri, tool, kwargs_string)

    def serve_ping(self, response, environ, start_response, page_id=None, reason=None, **kwargs):
        response.content_type = "text/xml"
        cookie = GnrWebRequest(self.currentRequest).get_cookie(
            self.currentDomainIdentifier, 'marshal', secret=self.config['secret'])
        kwargs['connection_id'] = dict(cookie).get('connection_id') if cookie else None
        result = self.register.handle_ping(page_id=page_id,reason=reason,**kwargs)
        if result is False:
            return self.failed_exception('no longer existing page %s' % page_id, environ, start_response)
        notice = self.shutdownNotice()
        if notice:
            result.setItem('shutdown', Bag(notice))
        return result.toXml(unresolved=True, omitUnknownTypes=True)

    def shutdownNotice(self):
        """The announced shutdown as the pings of every domain carry it, or None.

        The entry is read from the rootDomain register at most once every
        SHUTDOWN_CACHE_SECONDS per process, not at every ping."""
        entry, read_ts = self._shutdown_entry
        now = time()
        if now - read_ts > self.SHUTDOWN_CACHE_SECONDS:
            entry = self.main_register.globalStore().getItem(SHUTDOWN_KEY)
            self._shutdown_entry = (entry, now)
        return shutdown_notice(entry)

    def serve_manifest(self, response, environ, start_response, page_id=None, reason=None, **kwargs):
        response.content_type = "application/json"
        return self.pwa_handler.manifest()

    def parse_kwargs(self, kwargs):
        """TODO
        :param kwargs: the kw arguments
        """
        catalog = self.gnrapp.catalog
        use_tytx = transport_format(self.gnrapp) == 'tytx'
        result = dict()
        for k, v in list(kwargs.items()):
            k = k.strip()
            if isinstance(v, (bytes,str)):
                try:
                    if use_tytx and isinstance(v, str) and v.endswith('::RPC'):
                        # Keep callable references as names; normal RPC dispatch authorizes them.
                        v = v[:-5]
                    elif use_tytx and isinstance(v, str) and v.endswith(PARAMETER_SUFFIX):
                        v = decode_parameter(v, self.gnrapp)
                    else:
                        v = catalog.fromTypedText(v)
                    result[k] = v
                except Exception as e:
                    raise
            else:
                result[k] = v
        return result

    @deprecated('deprecated since version 0.7')
    def site_static_path(self, *args):
        """.. warning:: deprecated since version 0.7"""
        return self.storage('site').path(*args)

    @deprecated('deprecated since version 0.7')
    def site_static_url(self, *args):
        """.. warning:: deprecated since version 0.7"""
        return self.storage('site').url(*args)


    def shellCall(self,*args):
        return subprocess.Popen(args, stdout=subprocess.PIPE).communicate()[0]

    def extractTextContent(self, filepath=None):
        filename,ext = os.path.splitext(filepath)
        tifname = '%s.tif' %filename
        txtname = '%s.txt' %filename
        try:
            self.shellCall('convert','-density','300',filepath,'-depth','8',tifname)
            self.shellCall('tesseract', tifname, filename)
        except Exception:
            logger.warning('missing tesseract in this installation')
            return
        result = ''
        if not os.path.isfile(txtname):
            return
        with open(txtname,'r') as f:
            result = f.read()
        if os.path.exists(tifname):
            os.remove(tifname)
        if os.path.exists(txtname):
            os.remove(txtname)
        return result

    def uploadedContent(self, file_handle=None, dataUrl=None, filename=None):
        """The bytes and the file name of an upload, ``(None, None)`` when nothing was sent.

        A file handle is read from its start and left at its start, so an upload
        hook can read it again."""
        if file_handle is not None:
            f = file_handle.stream
            # an onUploadingMethod hook may have already read the handle
            if f.seekable():
                f.seek(0)
            content = f.read()
            if f.seekable():
                f.seek(0)
            original_filename = os.path.basename(file_handle.filename)
            original_ext = os.path.splitext(original_filename)[1]
            filename = filename or original_filename
        elif dataUrl:
            dataUrlPattern = re.compile('data:(.*);base64,(.*)$')
            g= dataUrlPattern.match(dataUrl)#.group(2)
            mimetype,base64Content = g.groups()
            original_ext = mimetypes.guess_extension(mimetype)
            content = base64.b64decode(base64Content)
        else:
            return None,None
        if not os.path.splitext(filename)[1]:
            filename = '%s%s' %(filename,original_ext)
        return content, filename

    def scanUpload(self, file_handle=None, dataUrl=None, filename=None):
        """Scan an upload with the service named ``antivirus``, when one is configured.

        Called before any upload hook runs, since a hook can import the content.

        :raises GnrUploadException: when the file contains a threat, or when the
            antivirus could not scan it; the technical reason goes to the log"""
        antivirus = self.getService('antivirus')
        if antivirus is None:
            return
        content, filename = self.uploadedContent(file_handle=file_handle, dataUrl=dataUrl, filename=filename)
        if not content:
            return
        try:
            threat = antivirus.scan(content=content, filename=filename)
        except AntivirusUnavailable as error:
            logger.error('Upload of %s refused: %s', filename, error)
            raise GnrUploadException(filename=filename,
                                     reason='!!the mandatory antivirus service is not available at the moment',
                                     localizer=self.gnrapp.localizer)
        if threat:
            raise GnrUploadException(filename=filename, reason='!!virus detected: %(threat)s',
                                     threat=threat, localizer=self.gnrapp.localizer)

    def uploadFile(self,file_handle=None,dataUrl=None,filename=None,uploadPath=None):
        content, filename = self.uploadedContent(file_handle=file_handle, dataUrl=dataUrl, filename=filename)
        if content is None:
            return None,None
        if not content:
            raise GnrUploadException(filename=filename, reason='!!the file is empty',
                                     localizer=self.gnrapp.localizer)
        file_node = self.storageNode(uploadPath, filename,autocreate=-1)
        service = file_node.service
        storage_params = self.storage_handler.getStorageParameters(service.service_name) or {}
        if (service.service_implementation == 'aws_s3' and service.readonly
                and not storage_params.get('readonly')):
            file_node = self.storageNode('site:%s/%s' % (service.service_name, file_node.path),
                                         autocreate=-1)
        file_path = file_node.fullpath
        file_url = file_node.internal_url()
        with file_node.open(mode='wb') as outfile:
            outfile.write(content)
        if not file_node.exists or file_node.size != len(content):
            raise GnrUploadException(filename=filename, reason='!!the file was not stored completely',
                                     localizer=self.gnrapp.localizer)
        return file_path,file_url

    def zipFiles(self, file_list=None, zipPath=None):
        """Allow to zip one or more files

        :param file_list: a string with the files names to be zipped
        :param zipPath: the result path of the zipped file"""
        import zipfile
        zipresult = self.storageNode(zipPath)
        if isinstance(file_list, str):
            file_list = file_list.split(',')
        with zipresult.open(mode='wb') as zipresult:
            zip_archive = zipfile.ZipFile(zipresult, mode='w', compression=zipfile.ZIP_DEFLATED, allowZip64=True)
            for fpath in file_list:
                newname = None
                if isinstance(fpath,tuple):
                    fpath,newname = fpath
                fpath = self.storageNode(fpath)
                if fpath.isdir:
                    self._zipDirectory(fpath,zip_archive)
                    continue
                if not newname:
                    newname = fpath.basename
                with fpath.local_path(mode='r') as local_path:
                    zip_archive.write(local_path, newname)
            zip_archive.close()

    def _zipDirectory(self, path, zip_archive):
        from gnr.lib.services.storage import StorageResolver
        def cb(n):
            if n.attr.get('file_ext')!='directory':
                fpath = self.storageNode(n.attr['abs_path'])
                with fpath.local_path(mode='r') as local_path:
                    zip_archive.write(local_path,n.attr['abs_path'].replace(path.fullpath,''))
                    
        dirres = StorageResolver(path, _page=self.dummyPage)
        dirres().walk(cb,_mode='')

        
    def externalUrl(self, url, _link=False,_signed=None,_expire_ts=None,_expire_minutes=None,**kwargs):
        """TODO

        :param url: TODO"""
        params = urllib.parse.urlencode(kwargs)
        #url = os.url.join(self.homeUrl(), url)
        if url == '':
            url = self.home_uri
        f =  '{}{}' if url.startswith('/') else '{}/{}'
        url = f.format(self.external_host,url)
        if params:
            url = f'{url}?{params}'
        if _signed:
            url = self.auth_token_generator.generate_url(url,expire_ts=_expire_ts,expire_minutes=_expire_minutes)
        if _link:
            return '<a href="%s" target="_blank">%s</a>' %(url,_link if _link is not True else '')
        return url
