"""A sys/ep_table url opens the record of the store it was built in.

The url of a record living in a dbstore has the store as its first segment, as
every page of that store; without it ``sys/ep_table`` looks for the record in
the root store. The records are in two real sqlite databases, the root one and
``branch_one``, and a request goes through the real ``DbStoreRouter`` and the
real ``sys/ep_table`` page. The site register is a real in-process
``SiteRegister``: only the transport to the daemon is left out.
"""
import os
import re
from urllib.parse import urlsplit

import pytest
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response

from core.common import BaseGnrTest

from gnr.app.gnrapp import GnrApp
from gnr.web.daemon.siteregister import SiteRegister
from gnr.web.daemon.siteregister_client import SiteRegisterClient
from gnr.web.gnrdummysite import GnrDummySite
from gnr.web.gnrwsgisite import DbStoreRouter

HOST = 'http://localhost'
STORE = 'branch_one'


class _FakeDaemon:
    def register(self, obj, name):
        pass


class _FakeServer:
    daemon = _FakeDaemon()
    gnr_daemon_uri = None
    hmac_key = None


class InProcessRegisterClient(SiteRegisterClient):
    """The site register client, talking to a SiteRegister in this process."""

    def __init__(self, siteregister):
        self.siteregister = siteregister

    def add_data_to_register_item(self, register_item):
        register = self.siteregister.get_register(register_item['register_name'])
        register_item['data'] = register.get_item_data(register_item['register_item_id'])
        return register_item


class TestEpTableDbstore(BaseGnrTest):

    @classmethod
    def setup_class(cls):
        super().setup_class()
        store_dbname = os.path.join(cls.tmp_conf_dir, STORE, 'test.db')
        os.makedirs(os.path.dirname(store_dbname))
        for db_attrs in (None, dict(implementation='sqlite', dbname=store_dbname)):
            app = GnrApp(cls.test_instance_name, db_attrs=db_attrs)
            app.db.model.check(applyChanges=True)
            app.db.commit()
            app.db.closeConnection()
        cls.site = GnrDummySite(cls.test_instance_name, site_name=cls.test_instance_name)
        cls.site.config.setAttr('wsgi', external_host=HOST)
        cls.site._register = InProcessRegisterClient(SiteRegister(_FakeServer(), sitename='testsite'))
        cls.db = cls.site.db
        cls.db.stores_handler.add_auxstore(STORE, dict(dbname=store_dbname))
        cls.table = cls.db.table('adm.htmltemplate_atc')
        cls.root_pkey = cls._attachment('root.txt')
        with cls.db.tempEnv(storename=STORE):
            cls.store_pkey = cls._attachment('store.txt')
            cls.store_docx_pkey = cls._attachment('store.docx')
            cls.store_atc_path, cls.store_atc_pkey = cls._default_path_attachment('store_atc.txt')
        cls.root_atc_path, cls.root_atc_pkey = cls._default_path_attachment('root_atc.txt')

    @classmethod
    def teardown_class(cls):
        cls.site.storageNode('home:ep_table_dbstore').delete()
        for path in (cls.store_atc_path, cls.root_atc_path):
            cls.site.storageNode(f'home:{path}').delete()
        cls.db.closeConnection()
        super().teardown_class()

    @classmethod
    def _attachment(cls, filename):
        node = cls.site.storageNode(f'home:ep_table_dbstore/{filename}')
        with node.open('w') as f:
            f.write(f'content of {filename}')
        template_id = cls.db.table('adm.htmltemplate').insert(dict(name=filename))['id']
        pkey = cls.table.insert(dict(maintable_id=template_id, filepath=node.fullpath,
                                     description=filename))['id']
        cls.db.commit()
        return pkey

    @classmethod
    def _default_path_attachment(cls, filename):
        template_id = cls.db.table('adm.htmltemplate').insert(dict(name=filename))['id']
        path = f'adm_htmltemplate/{template_id}/{filename}'
        node = cls.site.storageNode(f'home:{path}', autocreate=-1)
        with node.open('w') as f:
            f.write(f'content of {filename}')
        pkey = cls.table.insert(dict(maintable_id=template_id, filepath=node.fullpath,
                                     description=filename))['id']
        cls.db.commit()
        return path, pkey

    @pytest.fixture(autouse=True)
    def no_login_needed(self, monkeypatch):
        monkeypatch.setitem(self.table.column('filepath').attributes, 'readTags', False)

    def _fileurl(self, pkey, storename=None):
        with self.db.tempEnv(storename=storename, atc_endpoint_url=True):
            return self.table.record(pkey, virtual_columns='$fileurl').output('dict')['fileurl']

    def _open(self, url):
        parsed = urlsplit(url)
        request = Request(EnvironBuilder(method='GET', base_url=HOST, path=parsed.path,
                                         query_string=parsed.query).get_environ())
        request_kwargs = dict(request.args)
        router = DbStoreRouter(self.site, parsed.path.strip('/').split('/'), request_kwargs,
                               request_path=parsed.path)
        assert router.route()
        page = self.site.resource_loader(router.path_list, request, Response(),
                                         request_kwargs=request_kwargs)
        self.site.currentPage = page
        try:
            return page()
        finally:
            self.site.currentPage = None
            self.db.clearCurrentEnv()

    def test_record_in_a_store(self):
        url = self._fileurl(self.store_pkey, STORE)
        assert url.startswith(f'{HOST}/{STORE}/sys/ep_table/adm/htmltemplate_atc/{self.store_pkey}/get/filepath?')
        assert self._open(url) == b'content of store.txt'

    @pytest.mark.parametrize('storename', [None, '_main_db'])
    def test_record_in_the_root_store(self, storename):
        url = self._fileurl(self.root_pkey, storename)
        assert url.startswith(f'{HOST}/sys/ep_table/adm/htmltemplate_atc/{self.root_pkey}/get/filepath?')
        assert self._open(url) == b'content of root.txt'

    @pytest.mark.parametrize('read', ['dict', 'bag', 'query'])
    @pytest.mark.parametrize('current, storename, filename', [
        (STORE, False, 'root.txt'),
        (STORE, '_main_db', 'root.txt'),
        (None, STORE, 'store.txt'),
    ])
    def test_record_read_from_another_store_than_the_current_one(self, read, current, storename, filename):
        pkey = self.store_pkey if filename == 'store.txt' else self.root_pkey
        with self.db.tempEnv(storename=current, atc_endpoint_url=True):
            if read == 'query':
                row = self.table.query(columns='$id,$filepath,$fileurl', where='$id=:pkey', pkey=pkey,
                                       _storename=storename).fetch()[0]
            else:
                row = self.table.record(pkey, virtual_columns='$fileurl', _storename=storename).output(read)
            assert self.db.currentEnv['storename'] == current
        assert self._open(row['fileurl']) == f'content of {filename}'.encode()

    @pytest.mark.parametrize('storename', ['*', f'_main_db,{STORE}'])
    def test_no_store_segment_when_more_stores_are_selected(self, storename):
        assert self._endpoint_column(self.root_pkey, storename).startswith(f'{HOST}/sys/ep_table/')

    def test_instance_without_stores(self, monkeypatch):
        monkeypatch.setattr(self.db.stores_handler, 'auxstores', {})
        assert not self.db.dbstores
        assert self._fileurl(self.root_pkey).startswith(f'{HOST}/sys/ep_table/')

    def _endpoint_column(self, pkey, storename):
        with self.db.tempEnv(storename=storename):
            return self.table.endpointColumn(record={'id': pkey}, field='filepath')

    def test_endpoint_column_of_a_record_in_a_store(self):
        assert self._open(self._endpoint_column(self.store_pkey, STORE)) == b'content of store.txt'

    def test_download_link_of_a_file_the_browser_does_not_show(self):
        body = self._open(self._fileurl(self.store_docx_pkey, STORE))
        download_url = re.search(rf'{HOST}[^"\'\s<]*force_download=True[^"\'\s<]*', body).group(0)
        assert download_url.startswith(f'{HOST}/{STORE}/sys/ep_table/')
        assert self._open(download_url) == b'content of store.docx'

    def test_multidomain_has_the_domain_once(self, monkeypatch):
        monkeypatch.setitem(self.db.multidb_config, 'multidomain', True)
        self.site.currentDomain = STORE
        try:
            url = self._endpoint_column(self.store_pkey, STORE)
        finally:
            self.site.currentDomain = self.site.rootDomain
        assert url.startswith(f'{HOST}/{STORE}/sys/ep_table/')

    def _storage(self, url):
        """status and Location of a storage url, routed as the site routes it"""
        environ = EnvironBuilder(method='GET', base_url=HOST, path=url).get_environ()
        request_kwargs = {}
        router = DbStoreRouter(self.site, url.strip('/').split('/'), request_kwargs, request_path=url)
        assert router.route()
        result = {}

        def start_response(status, headers, exc_info=None):
            result['status'] = int(status.split()[0])
            result['headers'] = dict(headers)

        try:
            b''.join(self.site.storageDispatcher(router.path_list, environ, start_response,
                                                 storageType=self.site.storageType(router.path_list),
                                                 **request_kwargs))
        finally:
            self.db.clearCurrentEnv()
        return result['status'], result['headers'].get('Location')

    def _atc_endpoint(self, pkey):
        return f'/sys/ep_table/adm/htmltemplate_atc/{pkey}/get/filepath'

    @pytest.mark.parametrize('prefix', [f'/{STORE}', ''])
    def test_storage_url_of_an_attachment_in_a_store(self, prefix):
        status, location = self._storage(f'{prefix}/_storage/home/{self.store_atc_path}')
        assert status == 307
        assert location == f'{HOST}/{STORE}{self._atc_endpoint(self.store_atc_pkey)}'
        assert self._open(location) == b'content of store_atc.txt'

    def test_storage_url_of_an_attachment_in_the_root_store(self):
        status, location = self._storage(f'/_storage/home/{self.root_atc_path}')
        assert status == 307
        assert location == f'{HOST}{self._atc_endpoint(self.root_atc_pkey)}'

    def test_a_store_looks_only_in_itself(self):
        assert self._storage(f'/{STORE}/_storage/home/{self.root_atc_path}') == (404, None)

    @pytest.mark.parametrize('prefix', [f'/{STORE}', ''])
    def test_storage_url_of_an_attachment_in_a_domain(self, prefix, monkeypatch):
        monkeypatch.setitem(self.db.multidb_config, 'multidomain', True)
        monkeypatch.setitem(self.db.stores_handler.dbstores, STORE, self.db.auxstores[STORE])
        try:
            status, location = self._storage(f'{prefix}/_storage/home/{self.store_atc_path}')
        finally:
            self.site.currentDomain = self.site.rootDomain
        assert status == 307
        assert location == f'{HOST}/{STORE}{self._atc_endpoint(self.store_atc_pkey)}'
