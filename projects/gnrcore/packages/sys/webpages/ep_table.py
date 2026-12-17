# -*- coding: utf-8 -*-
from urllib.parse import quote

from gnr.lib.gnrheif import HEIF_EXTENSIONS, heif_preview_jpeg, heif_storage_path
from gnr.sql.gnrsql_exceptions import GnrSqlMissingTable
from gnr.sql.gnrsqltable import GnrSqlBusinessLogicException
from gnr.core.gnrstring import templateReplace
from gnr.core.gnrbag import Bag
from gnr.web.gnrwebpage import GnrUserNotAllowed


class GnrCustomWebPage(object):
    convert_result = False
    skip_connection = False

    def rootPage(self,pkg,tbl,pkey,ep,source,*args,**kwargs):
        ephandler = getattr(self,f'ep_{ep}',self.ep_missing)
        table = f'{pkg}.{tbl}'
        try:
            tblobj = self.db.table(table)
        except GnrSqlMissingTable:
            self.ep_error = 'Missing table {table}'
            return 
        return ephandler(tblobj,pkey,source,*args,**kwargs)

    def ep_missing(self,*args,**kwargs):
        return 'Missing'

    def ep_get(self,tblobj,pkey,source=None,version=None,force_download=False,heif_preview=False,**kwargs):
        if not source:
            return
        try:
            documentNode = self._get_documentNode(tblobj,pkey=pkey,source=source,version=version,**kwargs)
        except GnrUserNotAllowed:
            self._response.status_code = 403
            return '' if self.connection.loggedUser else self._notLoggedPage()
        if not documentNode:
            self._response.status_code = 404
            return ''
        if heif_preview and not force_download and documentNode.ext.lower() in HEIF_EXTENSIONS:
            try:
                preview = heif_preview_jpeg(documentNode)
            except (ImportError, OSError, ValueError, SyntaxError, EOFError, RuntimeError):
                pass  # Keep the original download available when the file cannot be decoded.
            else:
                self.response.content_type = 'image/jpeg'
                return preview
        if self.is_inline_displayable(documentNode) or force_download:
            self.response.content_type = documentNode.mimetype
            self.response.add_header('Content-Disposition', self._contentDisposition(documentNode, force_download))
            if self.response.content_type == 'application/pdf' and documentNode.watermark:
                pdfService = self.site.getService('pdf')
                return pdfService.watermarkedPDF([documentNode],watermark=documentNode.watermark,watermark_align='center')

            with documentNode.open('rb') as f:
                return f.read()
        else:
            if version:
                kwargs['version'] = version
            download_url = self.db.application.site.externalUrl(tblobj.endpointPath(pkey,'get',source),force_download=True,**kwargs)
            tpl = self.getResourceContent(resource='ep_table/download_file_tpl', ext='html')
            return templateReplace(
                tpl,{'download_url':download_url}
            )


    def _contentDisposition(self, documentNode, force_download=False):
        # without it a viewer names the document after the url's last segment, the source column
        basename = documentNode.basename
        fallback = basename.encode('ascii', 'replace').decode().replace('"', '_')
        disposition = 'attachment' if force_download else 'inline'
        return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{quote(basename)}"

    def _notLoggedPage(self):
        # a saved link opened without a live session: say why and point to the login
        tpl = self.getResourceContent(resource='ep_table/not_logged_tpl', ext='html')
        return templateReplace(tpl,{
            'message':self._('!![en]You are not logged in, or your session has expired. Log in, then open the link again.'),
            'login_label':self._('!![en]Log in'),
            'login_url':self.site.home_uri})

    def _checkUserPermission(self,tags,_current_page_id=None,_calling_page_id=None,**kwargs):
        # authorised by the user of the request's own connection, never by the page id in the url
        user = self.connection.loggedUser
        if not user or not self.application.checkResourcePermission(tags,self.userTags):
            raise GnrUserNotAllowed
        page_id = _current_page_id or _calling_page_id
        page_item = self.site.register.page(page_id) if page_id else None
        if page_item and page_item['user'] == user:
            return page_item

    def _checkRecordReadable(self, tblobj, record):
        # the fetch by pkey skips the env conditions: the table's loading hook is where a
        # row-level read rule closes that path, as for a form
        table_onLoading = getattr(tblobj, 'onLoading', None)
        if not table_onLoading:
            return
        try:
            table_onLoading(record, False, {}, {})
        except GnrSqlBusinessLogicException:
            raise GnrUserNotAllowed

    def _get_documentNode(self,tblobj,pkey=None,source=None,version=None,**kwargs):
        if version=='_latest_':
            version = None
        colobj = tblobj.column(source)
        isCachedInField = colobj is not None
        readTags = None
        handlername = f'_table.{tblobj.fullname}.getDocument_{source}'
        related_page_item = None
        try:
            handler = self.getPublicMethod('rpc',handlername)
        except AttributeError:
            handler = None
        documentPath = None
        record = tblobj.record(pkey).output('record')
        if isCachedInField:
            readTags = colobj.attributes.get('readTags')
            documentPath = record[source]
        elif handler:
            readTags = getattr(handler,'tags',None)
            pathTemplate = getattr(handler,'pathTemplate',None)
            if pathTemplate:
                documentPath = pathTemplate.format(record)
        if not documentPath:
            documentPathHandler = getattr(tblobj,f'{handlername}_path',None)
            if documentPathHandler:
                documentPath = documentPathHandler(record,**kwargs)
        if readTags is not False:
            #do with permissions
            related_page_item = self._checkUserPermission(readTags,**kwargs)
        self._checkRecordReadable(tblobj, record)
        documentNode = None
        clientRecordUpdater = Bag()
        storage_path = (heif_storage_path(documentPath) if source == 'filepath' and hasattr(tblobj, '_atcStorageNode')
                        else documentPath)
        legacy_volume = storage_path != documentPath
        if documentPath:
            documentNode = self.site.storageNode(storage_path, version=version)
            if documentNode and not version and not documentNode.exists:
                documentNode = None
        if handler and not documentNode and not version:
            documentPath = handler(pkey,documentPath=documentPath,**kwargs)
            documentNode = self.site.storageNode(documentPath)
        if not documentNode:
            return
        if isCachedInField and not legacy_volume and record[source] != documentNode.fullpath:
            with tblobj.recordToUpdate(pkey,raw=True) as rec:
                rec[source] = documentNode.fullpath
            clientRecordUpdater[source] = record[source]
            self.db.commit()
        versions_bag =  self._getVersionBag(documentNode,**kwargs)
        if related_page_item:
            clientRecordUpdater.addItem(f'${source}_versions',versions_bag)
            clientRecordUpdater[tblobj.pkey] = record['id']
            fields = ','.join(clientRecordUpdater.keys())
            self.setInClientRecord(tblobj,record=clientRecordUpdater,
                                            fields=fields,
                                            page_id=related_page_item['register_item_id'],
                                            silent=True)
        documentNode.watermark = None
        if version:
            version_attrs = versions_bag.getAttr(version)
            if version_attrs and not version_attrs['isLatest']:
                outdatedWatermark = colobj.attributes.get('outdatedWatermark') if  isCachedInField else None
                if handler and not outdatedWatermark:
                    outdatedWatermark = getattr(handler,'outdatedWatermark',None)
                combined_attrs = {**version_attrs, **record.asDict()}
                documentNode.watermark = outdatedWatermark.format(**combined_attrs)
        return documentNode



    def _getVersionBag(self,documentNode,**kwargs):
        result = Bag()
        for version in documentNode.versions:
            localized_date = self.toText(version['LastModified'],dtype='D')
            version_key = version['VersionId'] if not version['IsLatest'] else '_latest_'
            result.addItem(version_key.replace('.','_'),None,caption=self._('!![en]Latest') if version['IsLatest'] else localized_date,version_id=version['VersionId'],
                                                date=version['LastModified'],
                                                localized_date=localized_date,
                                                isLatest=version['IsLatest'],
                                                version_key=version_key)
        return result


    def is_inline_displayable(self,storageNode):
        INLINE_MIME_TYPES = {
            'text/html',
            'text/plain',
            'application/pdf',
            'image/jpeg',
            'image/png',
            'image/gif',
            'image/webp',
            'image/svg+xml'
        }
        return storageNode.mimetype.lower() in INLINE_MIME_TYPES
