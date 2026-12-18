"""A storage url does not serve the file of a private attachment: it leads to sys/ep_table.

An attachment table using the endpoint (the default, see AttachmentTable.atc_endpointConfigured)
keeps its files in home under <pkg>_<tbl>/<maintable_id>/. Home is served by url, so the file
was readable without a session by whoever knew its path, whatever ep_table checked. Now the
site redirects such a url to the record's ep_table url, which checks the session, the tags and
the record; a file of that folder held by no record is not served. Requests go through the
site's own storageDispatcher on the adm.htmltemplate_atc table of the gnrtest instance.
"""
import uuid

from werkzeug.test import EnvironBuilder

from core.common import BaseGnrTest

from gnr.app.gnrapp import GnrApp
from gnr.web.gnrdummysite import GnrDummySite


class TestAtcStorageRedirect(BaseGnrTest):

    @classmethod
    def setup_class(cls):
        super().setup_class()
        app = GnrApp(cls.test_instance_name)
        app.db.model.check(applyChanges=True)
        app.db.commit()
        cls.site = GnrDummySite(cls.test_instance_name, site_name=cls.test_instance_name)
        cls.db = cls.site.db
        cls.template_id = cls.db.table('adm.htmltemplate').insert(dict(name='atc_redirect'))['id']
        folder = f'adm_htmltemplate/{cls.template_id}'
        cls.nodes = {}
        for name in ('held.txt', 'orphan.txt', 'legacy.txt', 'site.txt'):
            node = cls.site.storageNode(f'home:{folder}/{name}', autocreate=-1)
            with node.open(mode='w') as f:
                f.write(f'content of {name}')
            cls.nodes[name] = node
        cls.public = cls.site.storageNode(f'home:atc_redirect_test/{uuid.uuid4().hex}.txt', autocreate=-1)
        with cls.public.open(mode='w') as f:
            f.write('public')
        tbl = cls.db.table('adm.htmltemplate_atc')
        cls.pkey = tbl.insert(dict(maintable_id=cls.template_id, filepath=cls.nodes['held.txt'].fullpath,
                                   description='held'))['id']
        cls.legacy_pkey = tbl.insert(dict(maintable_id=cls.template_id, filepath=f'{folder}/legacy.txt',
                                          description='legacy'))['id']
        cls.site_pkey = tbl.insert(dict(maintable_id=cls.template_id, filepath=f'site:{folder}/site.txt',
                                        description='site'))['id']
        cls.db.commit()

    @classmethod
    def teardown_class(cls):
        for node in list(cls.nodes.values()) + [cls.public]:
            node.delete()
        super().teardown_class()

    def _get(self, url):
        environ = EnvironBuilder(method='GET', base_url=self.site.external_host, path=url).get_environ()
        result = {}

        def start_response(status, headers, exc_info=None):
            result['status'] = int(status.split()[0])
            result['headers'] = dict(headers)

        body = b''.join(self.site.storageDispatcher(self.site.pathListFromUrl(url), environ, start_response,
                                                    storageType=self.site.storageType(
                                                        self.site.pathListFromUrl(url))))
        return result['status'], result['headers'], body

    def _endpoint(self, pkey):
        return f'/sys/ep_table/adm/htmltemplate_atc/{pkey}/get/filepath'

    def test_storage_url_of_an_attachment_leads_to_the_endpoint(self):
        path = f'adm_htmltemplate/{self.template_id}/held.txt'
        for url in (f'/home:{path}', f'/_storage/home/{path}', f'/site:{path}'):
            status, headers, _ = self._get(url)
            assert status == 307, url
            assert headers['Location'].endswith(self._endpoint(self.pkey)), url

    def test_a_record_with_a_legacy_path_is_found_too(self):
        status, headers, _ = self._get(f'/home:adm_htmltemplate/{self.template_id}/legacy.txt')
        assert status == 307
        assert headers['Location'].endswith(self._endpoint(self.legacy_pkey))

    def test_a_record_with_a_site_path_is_found_too(self):
        path = f'adm_htmltemplate/{self.template_id}/site.txt'
        for url in (f'/home:{path}', f'/site:{path}'):
            status, headers, _ = self._get(url)
            assert status == 307, url
            assert headers['Location'].endswith(self._endpoint(self.site_pkey)), url

    def test_a_file_no_record_holds_is_not_served(self):
        status, _, body = self._get(f'/home:adm_htmltemplate/{self.template_id}/orphan.txt')
        assert status == 404
        assert b'content of orphan.txt' not in body

    def test_public_attachments_are_served_by_storage_url(self, monkeypatch):
        tbl = self.db.table('adm.htmltemplate_atc')
        monkeypatch.setitem(tbl.attributes, 'endpoint_url', False)
        status, _, body = self._get(f'/home:adm_htmltemplate/{self.template_id}/held.txt')
        assert status == 200
        assert body == b'content of held.txt'

    def test_other_home_files_are_served_as_before(self):
        status, _, body = self._get(f'/{self.public.fullpath}')
        assert status == 200
        assert body == b'public'
