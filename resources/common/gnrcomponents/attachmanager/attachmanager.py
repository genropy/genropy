# -*- coding: utf-8 -*-
#--------------------------------------------------------------------------
# Copyright (c) : 2004 - 2007 Softwell sas - Milano 
# Written by    : Giovanni Porcari, Michele Bertoldi
#                 Saverio Porcari, Francesco Porcari , Francesco Cavazzana
#--------------------------------------------------------------------------
#This library is free software; you can redistribute it and/or
#modify it under the terms of the GNU Lesser General Public
#License as published by the Free Software Foundation; either
#version 2.1 of the License, or (at your option) any later version.

#This library is distributed in the hope that it will be useful,
#but WITHOUT ANY WARRANTY; without even the implied warranty of
#MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
#Lesser General Public License for more details.

#You should have received a copy of the GNU Lesser General Public
#License along with this library; if not, write to the Free Software
#Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA


import hashlib, html, os

from gnr.core.gnrdict import dictExtract
from gnr.web.gnrbaseclasses import BaseComponent
from gnr.web.gnrwebstruct import struct_method
from gnr.core.gnrdecorator import public_method,extract_kwargs
from gnr.lib.gnrheif import HEIF_EXTENSIONS


DEFAULT_DROPAREA_LABEL = '<div>[!!Drop document here]</div><div>[!!or double click to upload]</div>'

# HEIF files are served as a JPEG preview (heif_preview), so they open as images
IMAGES_EXT = ('.png','.jpg','.jpeg','.gif','.webp') + tuple(f'.{ext}' for ext in HEIF_EXTENSIONS)
VIDEOS_EXT = ('.mp4','.webm','.mov','.m4v')
UNPLAYABLE_VIDEOS_EXT = ('.avi','.mpg','.mpeg','.wmv','.mkv','.flv')
NO_PREVIEW_EXT = ('.doc','.docx','.xls','.xlsx','.ppt','.pptx','.odt','.ods','.odp','.rtf',
                  '.zip','.rar','.7z','.gz','.tar')


def formatSize(size):
    if not size:
        return None
    for unit in ('B','KB','MB','GB'):
        if size < 1024 or unit == 'GB':
            return '%s %s' %(size if unit == 'B' else '%.1f' %size,unit)
        size = size/1024.


def chipCaption(description=None,ext=None,size=None,kind=None):
    caption = '<span class="atc_chip_icon atc_chip_%s"></span><span class="atc_chip_name">%s</span>' %(
                        kind or 'file',html.escape(description or ''))
    meta = ' '.join([v for v in ((ext or '').lstrip('.').upper(),formatSize(size)) if v])
    if meta:
        caption = '%s<span class="atc_chip_meta">%s</span>' %(caption,html.escape(meta))
    return caption


class ViewAtcMobile(BaseComponent):
    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('fileurl',width='100%', 
                    template='<div class="atc_iframe_wrapper"><iframe src="#" width="100%" height="100%" class="atc_iframe_resizer" frameBorder="0"></iframe><div>')


class ViewAtcMobileNoPreview(BaseComponent):
    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('description',width='100%', 
                    template='<div class="atc_description">#<div>')


class FormAtcMobile(BaseComponent):
    def th_form(self, form):
        bc = form.center.borderContainer(datapath='.record')
        bc.contentPane(region='center').iframe(src='^.viewurl',height='100%',width='100%',border=0)
        bc.dataFormula(".viewurl", "genro.dom.detectPdfViewer(fileurl)", fileurl='^.fileurl', _virtual_column='fileurl')

    def th_options(self):
        return dict(formCaption=True,modal='navigation')

    


class AttachManagerViewBase(BaseComponent):

    def th_hiddencolumns(self):
        return '$fileurl,$is_foreign_document,$external_url,$filepath'

    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('_row_count',counter=True,hidden=True)
        r.fieldcell('description',edit=True,width='20em')
    
    def th_order(self):
        return '_row_count'

class AttachManagerView(AttachManagerViewBase):
    def th_struct(self,struct):
        r = struct.view().rows()
        #r.fieldcell('full_external_url',hidden=True)
        r.fieldcell('_row_count',counter=True,hidden=True)
        #tbl.column('filepath' ,name_long='!!Filepath')
        r.fieldcell('description',edit=True,width='20em')
        #r.fieldcell('mimetype')
        if hasattr(r.tblobj,'atc_types'):
            r.fieldcell('atc_type',edit=True,name='!!Type')
        if hasattr(r.tblobj,'atc_download'):
            r.fieldcell('atc_download',edit=True,name='!!Open')
        r.fieldcell('full_external_url', name='!!DL', width='2.5em',
               template='<a href="$full_external_url" target="_blank"><img src="/_rsrc/common/css_icons/svg/16/link_connected.svg" height="13px" /></a>')
        
        r.cell('copyurl',calculated=True,name='!!Copy',cellClasses='cellbutton',
                    format_buttonclass='copy iconbox',
                    format_isbutton=True, width='3em',
                    format_onclick="""
            var row = this.widget.rowByIndex($1.rowIndex);
            var external_url = row.full_external_url;
            genro.textToClipboard(external_url,_T('Copied into clipboard'));
            """)
        if r.tblobj.attributes.get('handle_ocr'):
            r.cell('imp',calculated=True,name='!!Imp.',format_isbutton=True,format_buttonclass='iconbox document',
                format_onclick="""
                    genro.serverCall('_table.'+this.attr.table+'.atc_importAttachment',{pkey:this.widget.rowIdByIndex($1.rowIndex)},
                                     function(){console.log("ocr done")});
                """,width='22px')
        for field,c in r.tblobj.columns.items():
            cellkw = dictExtract(c.attributes,'cell_')
            if cellkw:
                r.fieldcell(field,**cellkw)


class AttachGalleryView(AttachManagerViewBase):
    def th_hiddencolumns(self):
        return '$fileurl,$description,$external_url,$filepath'

    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('_row_count',counter=True,hidden=True)
        r.cell('gallerycell',width='100%',calculated=True)

    @public_method
    def th_applymethod(self,selection):
        def apply_gallerycell(row):
            url = row['fileurl']
            if not url:
                return dict(gallerycell="<div class='gallerybox_caption'>%s</div>" %row['description'])
            # an endpoint url ends with get/filepath?source_ext=..: the extension is the file's
            n,ext = os.path.splitext(row['filepath'] or url)
            if ext not in IMAGES_EXT:
                url = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 80'%3E%3Crect x='8' y='4' width='48' height='72' rx='4' fill='none' stroke='%23ccc' stroke-width='2'/%3E%3Cpath d='M20 24h24M20 34h24M20 44h16' stroke='%23ddd' stroke-width='2' stroke-linecap='round'/%3E%3Ctext x='32' y='66' text-anchor='middle' font-size='8' fill='%23bbb' font-family='sans-serif'%3E{ext}%3C/text%3E%3C/svg%3E".format(ext=ext.replace('.','').upper())
            return dict(gallerycell='<div class="gallerybox"" ><div class="gallerybox_caption" >%s</div><img style="height:90px;max-width:100%%;" border=0 draggable="false" src="%s" /></div>' % (row['description'],url))
        selection.apply(apply_gallerycell)


class Form(BaseComponent):
    
    def th_form(self, form):
        if form.attributes.pop('atcZoomBar',None):
            bc = self._atc_zoomStage(form.center)
        else:
            bc = form.center.borderContainer(datapath='.record')
        metahandler = self.atc_metadata if hasattr(self,'atc_metadata') else self._th_hook('atc_metadata',mangler=form) 
        if metahandler:
            metahandler(bc)
        fattr = form.attributes
        askMetadata = self._askMetadata(form)
        self._atc_viewerStack(bc,region='center',askMetadata=askMetadata,
                               attachment_table=fattr['table'],
                            frameCode = fattr['frameCode'])
        

    def _askMetadata(self,form):
        fattr = form.attributes
        askMetadata = fattr.pop('askMetadata',None)
        if not askMetadata:
            askMetadata = self._th_hook('atc_onDropAsk',mangler=form) 
        return askMetadata
    
    def _atc_viewerStack(self,parent,askMetadata=None,attachment_table=None,frameCode=None,
                     onUploadingMethod=None,onUploadedMethod=None,imageOnClick=None,**kwargs):
        sc = parent.stackContainer(**kwargs)
        bc = sc.borderContainer(title='!![en]Viewer')
        bc.attachmentPreviewViewer(src='^.fileurl',selectedPage='^#FORM.viewerMode',region='center',
                                    currentPreviewZoom='^#FORM.currentPreviewZoom',imageOnClick=imageOnClick)
        da = sc.contentPane(title='!![en]Uploader').div(position='absolute',top='10px',left='10px',right='10px',bottom='10px',
            text_align='center',border='3px dotted #999',rounded=8)
        upload_message = '!!Drag here or double click to upload' if not self.isMobile else "!!Double click to upload"
        center_cell = da.table(height='100%',width='100%').tr().td()
        center_cell.div(upload_message,width='100%',font_size='30px',color='#999',hidden='^#FORM.controller.locked')
        da.dropUploader(position='absolute',top=0,bottom=0,left=0,right=0,z_index=10,
                        _class='attachmentDropUploader',
                        ask = askMetadata,
                        onUploadingMethod=onUploadingMethod or self.onUploadingAttachment,
                        onUploadedMethod=onUploadedMethod or self.onUploadedAttachment,
                        rpc_maintable_id='=#FORM.record.maintable_id',
                        rpc_pkey='=#FORM.pkey',
                        rpc_attachment_table=attachment_table,
                        nodeId=f'{frameCode}_uploader',
                        onResult='this.form.reload();')
        self._atc_stackSwitcher(parent,sc)
        
    def _atc_stackSwitcher(self,parent,sc):
        parent.dataController("sc.switchPage(newrecord?1:0)",
                            newrecord='^#FORM.controller.is_newrecord',
                            sc=sc.js_widget)

    def _atc_zoomStage(self,pane):
        bc = pane.borderContainer()
        stage = bc.contentPane(region='center',overflow='hidden',_class='atc_form_stage')
        viewer = stage.borderContainer(position='absolute',top=0,left=0,right=0,bottom=0,
                                       datapath='.record')
        zoombar = bc.div(_class='atc_form_zoombar',hidden='^#FORM.viewerMode?=#v!="image"')
        zoombar.div('−',_class='atc_form_zoomstep',connect_onclick='AttachManager.zoomStep(this,-1);')
        zoombar.div('^#FORM.chips.zoomLabel',_class='atc_form_zoomlabel',
                    connect_onclick='AttachManager.zoomStep(this,0);')
        zoombar.div('+',_class='atc_form_zoomstep',connect_onclick='AttachManager.zoomStep(this,1);')
        stage.dataController("AttachManager.zoomStep(this,0);",_fired='^#FORM.controller.loaded')
        return viewer
        
    def th_options(self):
        return dict(showtoolbar=False,showfooter=False,autoSave=True)

    @public_method
    def th_onLoading(self, record, newrecord, loadingParameters, recInfo):
        if newrecord:
            record['id'] = self.db.table(record.tablename).newPkeyValue()


class FormPlaceholder(BaseComponent):
    py_requires = 'gnrcomponents/attachmanager/attachmanager:Form'

    def th_form(self, form):
        bc = form.center.borderContainer(datapath='.record')
        metahandler = self.atc_metadata if hasattr(self,'atc_metadata') else self._th_hook('atc_metadata',mangler=form) 
        if metahandler:
            metahandler(bc)
        fattr = form.attributes
        askMetadata = fattr.pop('askMetadata',None)
        self._atc_viewerStack(bc,region='center',askMetadata=askMetadata,
                                attachment_table=fattr['table'],
                                frameCode = fattr['frameCode'],
                                onUploadingMethod=self.onUploadingAttachmentUpd,
                                onUploadedMethod=self.onUploadedAttachment)
    
    def _atc_stackSwitcher(self,parent,sc):
        parent.dataController("sc.switchPage(fileurl?0:1)",fileurl='^#FORM.record.fileurl',sc=sc.js_widget)


    def th_options(self):
        return dict(showtoolbar=False,showfooter=False,autoSave=True)

 

class FormChips(Form):

    def th_form(self, form):
        bar = form.top.bar.replaceSlots('left_placeholder','12,atcname,6,changeName,4,externalUrl')
        bar = bar.replaceSlots('right_placeholder','download,8')
        if form.attributes.get('atcDownload'):
            bar.download.lightButton(_class='atc_form_btn atc_form_download',tip='!!Download',
                                     action='genro.download(fileurl);',fileurl='=#FORM.record.fileurl')
        name = bar.atcname.div(_class='atc_form_name')
        bar.dataController("node.textContent = value || '';",value='^#FORM.record.description',node=name.js_domNode)
        fb = bar.changeName.div(_class='iconbox tag',tip='!!Change description').tooltipPane().div(
                    padding='10px').formbuilder(cols=1,border_spacing='3px',datapath='#FORM.record')
        fb.textbox(value='^.description',lbl='!!Description')
        fb = bar.externalUrl.div(_class='iconbox globe',hidden='^#FORM.record.external_url?=!#v',
                                 tip='!!External url').tooltipPane().div(
                    padding='10px').formbuilder(cols=1,border_spacing='3px',datapath='#FORM.record')
        fb.textbox(value='^.external_url',lbl='!!External url')
        self._atc_viewerStack(self._atc_zoomStage(form.center),region='center',
                              attachment_table=form.attributes['table'],
                              frameCode=form.attributes['frameCode'],
                              imageOnClick='AttachManager.zoomStep(this,this.getRelativeData("#FORM.currentPreviewZoom")?0:1);')

    def th_options(self):
        return dict(modal='navigation',modal_dismissTitle='!![en]Back',autoSave='onLeave',showfooter=False,
                    titleTemplate='!![en]Attachment')


class ViewPalette(BaseComponent):
    def th_hiddencolumns(self):
        return '$filepath'
        
    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('description',width='100%',name='!!Attachment')
        r.fieldcell('fileurl',hidden=True)

    def th_view(self,view):
        view.top.popNode('bar')


class FormPalette(Form):
    pass


class UploaderViewerPane(BaseComponent):
    js_requires='gnrcomponents/attachmanager/attachmanager'
    css_requires = 'gnrcomponents/attachmanager/attachmanager'

    @extract_kwargs(uploader=True)
    @struct_method
    def upv_uploaderViewerPane(self,parent,fileurl=None,upload_message=None,uploader_kwargs=None,**kwargs):
        sc = parent.stackContainer(_workspace=True,**kwargs)
        bc = sc.borderContainer()
        bc.attachmentPreviewViewer(src=fileurl,
                                   region='center',overflow='hidden',
                                   currentPreviewZoom='^#WORKSPACE.currentPreviewZoom')
        da = sc.contentPane().div(position='absolute',top='10px',left='10px',right='10px',bottom='10px',
            text_align='center',border='3px dotted #999',rounded=8)
        if not upload_message:
            upload_message = '!!Drag here or double click to upload' if not self.isMobile else "!!Double click to upload"
        center_cell = da.table(height='100%',width='100%').tr().td()
        center_cell.div(upload_message,width='100%',font_size='30px',color='#999')
        da.dropUploader(position='absolute',top=0,bottom=0,left=0,right=0,z_index=10,
                        _class='attachmentDropUploader',
                        **uploader_kwargs)
        bc.dataController("""sc.switchPage(fileurl?0:1)""",fileurl=fileurl,sc=sc.js_widget)


class AttachManager(BaseComponent):
    py_requires = 'th/th:TableHandler,gnrcomponents/attachmanager/attachmanager:UploaderViewerPane'
    js_requires='gnrcomponents/attachmanager/attachmanager'
    css_requires = 'gnrcomponents/attachmanager/attachmanager'

    @struct_method
    def at_attachmentBottomDrawer(self,bottom,title=None,height=None,closable=None,**kwargs):
        title = title or '!![en]Attachments'
        bottom.attributes.update(
            height=height or '300px',
            closable_label=title,
            closable=closable or 'close', 
            closable__class='attachment_drawer'
        )
        th = bottom.attachmentViewer(preview=False,margin='5px',margin_top=0,title=title,**kwargs)
        th.view.grid_envelope.attributes['border'] = '1px solid silver'
        th.view.grid_envelope.attributes['border_radius'] = '10px'
        th.view.grid_envelope.attributes['margin'] = '10px'
        th.view.grid_envelope.attributes['margin_top'] = '0'

    def _atc_dropAreaLabel(self,label=None):
        #the caller replaces only the text: the styled atc_galleryDropArea wrapper is always preserved
        content = '<div>%s</div>' %label if label else DEFAULT_DROPAREA_LABEL
        return '<div class="atc_galleryDropArea">%s</div>' %content

    @extract_kwargs(default=True,uploader=True)
    @struct_method
    def at_attachmentViewer(self,pane,title=None,
                            datapath='.attachments',maintable_id=None,
                            relation=None,table=None,preview=True,delrow=False,searchOn=False,
                            viewResource=None,uploaderButton=None,ask=None,default_kwargs=None,
                            uploader_kwargs=None,**kwargs):
        if not table:
            relation=relation or '@atc_attachments'
        viewResource = viewResource or ('gnrcomponents/attachmanager/attachmanager:ViewAtcMobile' if preview else 'gnrcomponents/attachmanager/attachmanager:ViewAtcMobileNoPreview')
        th = pane.dialogTableHandler(relation=relation,table=table,
                                        title=title or '!![en]Attachments',
                                        viewResource=viewResource,
                                        formResource='gnrcomponents/attachmanager/attachmanager:FormAtcMobile',
                                        mobileTemplateGrid=True,
                                        searchOn=searchOn,datapath=datapath,configurable=False,delrow=delrow,addrow=False,
                                     **kwargs)
        if uploaderButton:
            th.view.bottom.dropUploader(
                            label=self._atc_dropAreaLabel(uploader_kwargs.pop('label',None)),
                            height='40px',
                            ask=ask,
                            onUploadingMethod=self.onUploadingAttachment,
                            onUploadedMethod=self.onUploadedAttachment,
                            rpc_maintable_id= maintable_id.replace('^','=') if maintable_id else '=#FORM.pkey',
                            rpc_attachment_table= th.view.grid.attributes['table'],
                            _class='importerPaletteDropUploaderBox',
                            cursor='pointer',nodeId='%(nodeId)s_uploader' %th.attributes,
                            **{f'rpc_{k}':v for k,v in default_kwargs.items()},
                            **uploader_kwargs)

        if not searchOn:
            th.view.top.pop('bar')
        return th 

    @struct_method
    def at_attachmentPreviewViewer(self,parent,src=None,currentPreviewZoom=None,imageOnClick=None,**kwargs):
        sc = parent.stackContainer(_virtual_column='fileurl',**kwargs)
        # each page gets its own src: a hidden element must never request the url.
        # A hidden img fetching a PDF without Origin poisons the browser cache for
        # the CORS fetch of PDF.js when the storage redirects to a signed S3 url (#1921)
        sc.contentPane(pageName='document', overflow='hidden').iframe(src='^.$preview_src.document',height='100%',
                                    avoidCache=True,width='100%',border='0px',documentClasses=True)
        imgPane = sc.contentPane(pageName='image', overflow='auto')
        click_kw = dict(connect_onclick=imageOnClick) if imageOnClick else \
            dict(onclick="genro.openBrowserTab(this.src, {target:'_blank'})")
        img = imgPane.img(src='^.$preview_src.image', _class='atc_img_fit',
                          connect_ondragstart="$1.dataTransfer.setData('gnr-image', this.getAttributeFromDatasource('src'));",
                          style='display:block;cursor:zoom-in;',**click_kw)
        if currentPreviewZoom:
            imgPane.dataController("""
                genro.dom.setClass(imgDom,'atc_img_fit',!zoomValue);
                imgDom.style.zoom = zoomValue || '';
            """,zoomValue=currentPreviewZoom,imgDom=img.js_domNode)
        sc.contentPane(pageName='video', overflow='hidden').video(src='^.$preview_src.video',height='100%',width='100%',
                                    border=0,controls=True,preload='none')
        unsupported = sc.contentPane(pageName='unsupported', overflow='auto')
        unsupportedbox = unsupported.div(position='absolute',top=0,bottom=0,left=0,right=0,display='flex',
                            flex_direction='column',align_items='center',justify_content='center',
                            padding='30px',text_align='center')
        unsupportedbox.div(_class='iconbox warning',font_size='40px',color='#bbb',margin_bottom='16px')
        unsupportedbox.div('!!This file cannot be previewed in the browser.',
                            color='#666',font_size='15px',margin_bottom='20px',max_width='420px')
        actions = unsupportedbox.div(display='flex',gap='10px')
        actions.button('!!Download',action='genro.download(url)',url=src)
        actions.button('!!Open in a new tab',
                            action='genro.openBrowserTab(url,{target:"_blank"})',url=src)

        parent.dataController("""
        let ext = '';
        let page = null;
        if(src){
            const parsedSrc = parseURL(src);
            ext = (parsedSrc.params.source_ext || parsedSrc.file.split('.').pop() || '').toLowerCase();
            if(IMAGES_EXT.includes(`.${ext}`)){
                page = 'image';
            }else if(VIDEOS_EXT.includes(`.${ext}`)){
                page = 'video';
            }else if(UNPLAYABLE_VIDEOS_EXT.includes(`.${ext}`) || NO_PREVIEW_EXT.includes(`.${ext}`)){
                page = 'unsupported';
            }else{
                page = 'document';
            }
        }
        SET .$ext = ext;
        SET .$preview_src.document = page=='document' ? src : '';
        SET .$preview_src.image = page=='image' ? src : '';
        SET .$preview_src.video = page=='video' ? src : '';
        if(page){
            sc.switchPage(page);
        }
        """,src=src,sc=sc.js_widget,_onBuilt=True,
            IMAGES_EXT=IMAGES_EXT, VIDEOS_EXT=VIDEOS_EXT,
            UNPLAYABLE_VIDEOS_EXT=UNPLAYABLE_VIDEOS_EXT,NO_PREVIEW_EXT=NO_PREVIEW_EXT)

    @extract_kwargs(default=True,vpane=True,fpane=True,uploader=True)
    @struct_method
    def at_attachmentGrid(self,pane,title=None,searchOn=False,pbl_classes=True,datapath='.attachments',
                            screenshot=False,viewResource=None,
                            design=None,maintable_id=None,uploaderButton=True,ask=None,default_kwargs=None,vpane_kwargs=None,
                            fpane_kwargs=None,uploader_kwargs=None,**kwargs):
        design = design or 'sidebar'
        bc = pane.borderContainer(design=design)
        d = dict(sidebar=dict(region='left',width='400px'),headline=dict(region='top',height='300px'))
        kwargs.setdefault('grid_selfDragRows',True)
        kwargs.setdefault('autoSave',True)
        d[design].update(vpane_kwargs)
        th = bc.contentPane(splitter=True,**d[design]).inlineTableHandler(relation='@atc_attachments',
                                        viewResource=viewResource or 'gnrcomponents/attachmanager/attachmanager:AttachManagerView',
                                        hider=True,statusColumn=True,title=title,
                                        addrow=False,pbl_classes=pbl_classes,
                                        semaphore=False, searchOn=searchOn,datapath=datapath,**kwargs)
        if screenshot:
            th.view.top.bar.replaceSlots('delrow','delrow,screenshot,5')
        if uploaderButton:
            th.view.bottom.dropUploader(
                            label=self._atc_dropAreaLabel(uploader_kwargs.pop('label',None)),
                            height='40px',
                            ask=ask,
                            onUploadingMethod=self.onUploadingAttachment,
                            onUploadedMethod=self.onUploadedAttachment,
                            rpc_maintable_id= maintable_id.replace('^','=') if maintable_id else '=#FORM.pkey',
                            rpc_attachment_table= th.view.grid.attributes['table'],
                            _class='importerPaletteDropUploaderBox',
                            cursor='pointer',nodeId='%(nodeId)s_uploader' %th.attributes,
                            **{f'rpc_{k}':v for k,v in default_kwargs.items()},
                            **uploader_kwargs)
        fpane_kw = dict(margin='2px',border='1px solid var(--border-color)')
        fpane_kw.update(fpane_kwargs)
        readerpane = bc.contentPane(region='center',datapath=datapath,overflow='hidden',**fpane_kw)
        readerstack = readerpane.stackContainer(selectedPage='^.reader_mode',height='100%',width='100%')
        readerstack.contentPane(pageName='viewer',overflow='hidden').iframe(src='^.reader_url',height='100%',
                            width='100%',avoidCache=True,border=0,documentClasses=True)
        # External/foreign attachments (external_url, no stored file) cannot be framed:
        # the iframe widget blanks "directory" URLs, leaving a confusing empty pane.
        # Show a notice with an open-in-new-tab action instead.
        notice = readerstack.contentPane(pageName='notice',overflow='auto')
        noticebox = notice.div(position='absolute',top=0,bottom=0,left=0,right=0,display='flex',
                            flex_direction='column',align_items='center',justify_content='center',
                            padding='30px',text_align='center')
        noticebox.div(_class='iconbox globe',font_size='40px',color='#bbb',margin_bottom='16px')
        noticebox.div('!!This attachment links to an external site and cannot be previewed here.',
                            color='#666',font_size='15px',margin_bottom='20px',max_width='420px')
        noticebox.button('!!Open in a new tab',
                            action='genro.openBrowserTab(url,{target:"_blank"})',url='^.reader_url')
        readerpane.dataController("""SET .reader_url = fileurl;
                            SET .reader_mode = foreign ? 'notice' : 'viewer';""",
                            fileurl='^.view.grid.selectedId?fileurl',
                            foreign='^.view.grid.selectedId?is_foreign_document')
        return th

    @struct_method
    def at_attachmentPane(self,pane,title=None,searchOn=False,pbl_classes=True,
                        datapath='.attachments',mode=None,viewResource=None,**kwargs):
        frame = pane.framePane(frameCode='attachmentPane_#')
        bc = frame.center.borderContainer()
        mode = mode or 'sidebar'
        d = dict(sidebar=dict(region='left',width='400px'),headline=dict(region='top',height='300px'))
        th = bc.contentPane(splitter=True,childname='atcgrid',**d[mode]).inlineTableHandler(relation='@atc_attachments',
                                        viewResource= viewResource or 'gnrcomponents/attachmanager/attachmanager:AttachManagerView',
                                        hider=True,autoSave=True,statusColumn=True,
                                        addrow=False,delrow=False,pbl_classes=pbl_classes,
                                        autoSelect=True,
                                     semaphore=False, searchOn=False,datapath=datapath,**kwargs)
        th.view.top.popNode('bar')
        th.view.grid.attributes.update(dropTarget_grid='Files',
                                        onDrop='AttachManager.onDropFiles(this,files,"this.form.reload();");',
                                        dropTypes='Files',_uploader_fkey='=#FORM.pkey',
                                        _uploader_onUploadingMethod=self.onUploadingAttachment,
                                        _uploader_onUploadedMethod=self.onUploadedAttachment)
        readerpane = bc.contentPane(region='center',datapath=datapath,margin='2px',border='1px solid #efefef',
                                rounded=6,childname='atcviewer',overflow='hidden')
        readerpane.iframe(src='^.reader_url',height='100%',width='100%',
                            avoidCache=True, border=0, documentClasses=True)
        readerpane.dataController('SET .reader_url=fileurl',fileurl='^.view.grid.selectedId?fileurl')
        bar = frame.top.slotToolbar('5,vtitle,*,delrowbtn',vtitle=title or '!!Attachments')
        bar.delrowbtn.slotButton('!!Delete attachment',iconClass='iconbox delete_row',
                        action='gr.publish("delrow")',gr=th.view.grid)
        return frame

    @struct_method
    def at_slotbar_screenshot(self,pane,**kwargs):
        pane.slotButton('"Snapshot',iconClass='iconbox photo',action="""FIRE .takeSnapshot;""")
        pane.dataController("""
                        var attachment_table = this.getInheritedAttributes()['table'];
                        var kw = {attachment_table:attachment_table,maintable_id:fkey,onUploadingMethod:onUploadingMethod,
                                  onUploadedMethod:onUploadedMethod,uploaderId:'attachmentManager'};
                        var fm = genro.getParentGenro().framedIndexManager;
                        if(fm){
                            fm.callOnCurrentIframe('dev','takePicture',[kw]);
                        }else{
                            genro.dev.takePicture(kw);
                        }
            """,_fired='^.takeSnapshot',fkey='=#FORM.pkey',onUploadingMethod=self.onUploadingAttachment,
                onUploadedMethod=self.onUploadedAttachment)

    @extract_kwargs(uploader=True)
    @struct_method
    def at_attachmentGallery(self,pane,title=None,searchOn=False,
                        datapath='.attachments',mode=None,viewResource=None,
                        table=None,maintable_id=None,nodeId=None,
                        parentStack=None,
                        uploaderButton=True,uploader_kwargs=None,
                        **kwargs):
        #it will replace at_attachmentPane and at_attachmentGrid

        frame = pane.framePane(frameCode='attachmentPane_#',title=title,datapath=datapath,**kwargs)
        bc = frame.center.borderContainer()
        mode = mode or 'sidebar'
        d = dict(sidebar=dict(region='left',width='180px'),headline=dict(region='top',height='300px'))
        thkwargs = dict()
        if not table:
            thkwargs['relation'] = '@atc_attachments'
        else:
            thkwargs['table'] = table
            thkwargs['condition'] = "$maintable_id=:maintable_id"
            thkwargs['condition_maintable_id'] = maintable_id
        th = bc.contentPane(splitter=True,childname='atcgrid',border_right='1px solid var(--border-color)',closable=True,**d[mode]).plainTableHandler(
                                        viewResource= viewResource or 'gnrcomponents/attachmanager/attachmanager:AttachGalleryView',
                                        hider=True,addrow=False,delrow=False,_class='noheader atc_gallerygrid',
                                        nodeId=nodeId or 'thattachments_#',
                                        datapath='.th',
                                        configurable=False,
                                        autoSelect=True,semaphore=False,
                                        view_grid_onDrag_image="""
                                            const row = dragValues.gridrow && dragValues.gridrow.rowdata;
                                            if(row && row.fileurl){
                                                const url = parseURL(row.fileurl);
                                                const ext = url.params.source_ext || url.file.split('.').pop();
                                                if(dragInfo.sourceNode.attr._imageExtensions.includes('.'+ext.toLowerCase())){
                                                    dragValues['gnr-image'] = row.fileurl;
                                                }
                                            }
                                        """,
                                        view_grid_connect_onRowDblClick="""
                                                                        var row = this.widget.rowByIndex($1.rowIndex);
                                                                        FIRE .changeDescription = {pkey:row._pkey,description:row.description}
                                                                        """,
                                        searchOn=False,
                                        **thkwargs)
        th.view.grid.attributes['_imageExtensions'] = IMAGES_EXT
        th.view.top.bar.replaceSlots('#','2,searchOn,*',toolbar=False,background='#DBDBDB',border_bottom='1px solid var(--border-color)')
        readerpane = bc.contentPane(region='center',childname='atcviewer',overflow='hidden')
        readerpane.dataController('SET .reader_url=fileurl',fileurl='^.th.view.grid.selectedId?fileurl')
        readerpane.attachmentPreviewViewer(src='^.reader_url',
                                    currentPreviewZoom='^.currentPreviewZoom')
        bar = frame.top.slotToolbar('2,vtitle,*,previewZoom,delrowbtn',vtitle=title or '!!Attachments')
        bar.previewZoom.horizontalSlider(value='^.currentPreviewZoom', minimum=0, maximum=1,
                                 intermediateChanges=False, width='15em',default_value=0)
        bar.delrowbtn.slotButton('!!Delete attachment',iconClass='iconbox delete_row',
                        action='gr.publish("delrow")',gr=th.view.grid)

        if uploaderButton:
            th.view.bottom.dropUploader(
                            label=self._atc_dropAreaLabel(uploader_kwargs.pop('label',None)),
                            height='40px',
                            onUploadingMethod=self.onUploadingAttachment,
                            onUploadedMethod=self.onUploadedAttachment,
                            rpc_maintable_id= maintable_id.replace('^','=') if maintable_id else '=#FORM.pkey' ,
                            rpc_attachment_table= th.view.grid.attributes['table'],
                            _class='importerPaletteDropUploaderBox',
                            cursor='pointer',nodeId='%(nodeId)s_uploader' %th.attributes,
                            **uploader_kwargs)
        th.view.grid.dataController("""
            genro.dlg.prompt(dlgtitle,{lbl:_T('Description'),dflt:pars.description,action:function(result){
                    genro.serverCall(rpcmethod,{pkey:pars.pkey,description:result,table:table},function(){},null,'POST');
                }})
            """,pars='^.changeDescription',dlgtitle='!!Change description',
            table=th.view.grid.attributes['table'],rpcmethod=self.atc_updateDescription)

        th.view.dataController("genro.publish('changed_attachments_number',{table:table.slice(0,-4),pkey:maintable_id,count:(totalrows || 0)});",
                                totalrows='^.store?totalrows',
                                table=th.view.grid.attributes['table'],
                                maintable_id=maintable_id.replace('^','=') if maintable_id else '=#FORM.pkey')
        return frame

    @public_method
    def atc_updateDescription(self,pkey=None,description=None,table=None,**kwargs):
        with self.db.table(table).recordToUpdate(pkey) as record:
            record['description'] = description
        self.db.commit()



    @struct_method
    def at_attachmentMultiButtonFrame(self,pane,datapath='.attachments',formResource=None,parentForm=True,ask=None,
                                      toolbarPosition=None,itemsMaxWidth=None,singleFile=False,
                                      table=None,maintable_id=None,**kwargs):
        toolbarPosition = toolbarPosition or 'top'
        store_kwargs = dict()
        if not table:
            store_kwargs['relation'] = '@atc_attachments'
        else:
            store_kwargs['table'] = table
            store_kwargs['condition'] = '$maintable_id=:maintable_id'
            store_kwargs['condition_maintable_id'] = maintable_id
            if maintable_id and '#FORM' in maintable_id:
                suffix = maintable_id.lstrip('^=').split('#FORM', 1)[1]
                store_kwargs['default_maintable_id'] = '=#FORM/parent/#FORM%s' % suffix
            else:
                store_kwargs['default_maintable_id'] = '=#FORM/parent/#FORM.pkey'
        frame = pane.multiButtonForm(frameCode='attachmentPane_#',datapath=datapath,
                            caption='description',parentForm=parentForm,multibutton_minimal=True,
                            multibutton_itemsMaxWidth=itemsMaxWidth,
                            form_askMetadata=ask,form_atcZoomBar=True,
                            formResource= formResource or 'gnrcomponents/attachmanager/attachmanager:Form',
                            multibutton_deleteAction="""
                                if(this.form && this.form.isDisabled()){
                                    return;
                                }
                                var s = this._value.getNode('store').gnrwdg.store;
                                s.deleteAsk([value]);
                            """,
                            multibutton_deleteSelectedOnly=True,
                            toolbarPosition=toolbarPosition,
                            store_order_by='$_row_count',
                            **store_kwargs)
        if not singleFile:
            frame.multiButtonView.item(code='add_atc',caption='+',frm=frame.form.js_form,
                                    action='frm.newrecord();',
                parentForm=parentForm,deleteAction=False,
                disabled='==!_store || _store.len()==0 || (this.form?this.form.isDisabled():false)',
                _store='^.store',
                _flock='^#FORM.controller.locked')
        table = frame.multiButtonView.itemsStore.attributes['table']
        frame.form.store.handler("load", virtual_columns='$full_external_url')
        bar = getattr(frame,toolbarPosition).bar.replaceSlots('#','2,mbslot,10,changeName,6,copyUrl,6,externalUrl,*')
        fb = bar.changeName.div(_class='atc_bar_btn atc_bar_edit',hidden='^.form.controller.is_newrecord',
                                tip='!!Change description').tooltipPane(
                connect_onClose='FIRE .saveDescription;',
            ).formlet(cols=1,width='22em',datapath='.form.record')
        fb.textbox(value='^.description',lbl='!!Description')
        bar.copyUrl.lightbutton(_class='atc_bar_btn atc_bar_copy', hidden='^.form.controller.is_newrecord',tip='!!Copy attachment url',
                    action="""genro.textToClipboard(full_external_url,_T('!![en]Copy and paste attachment url'));""",
                    full_external_url='^.form.record.full_external_url')
        frame.parametersForm = fb
        fb = bar.externalUrl.div(_class='atc_bar_btn atc_bar_url',hidden='^.form.controller.filepath',tip='!!External url').tooltipPane(
                connect_onClose='FIRE .saveDescription;',
            ).formlet(cols=1,width='30em')
        fb.textbox(value='^.form.record.external_url',lbl='!!External url')
        # FIXME: the delay has a an arbitrary value
        frame.dataController("""
            if(parentForm && frm.getParentForm().isNewRecord()){
                frame.setHiderLayer(true,{message:newrecordmessage,background_color:'white'});
            }else{
                frame.setHiderLayer(false);
                frm.newrecord();
            }
            """,store='^.store',_delay=500,
            newrecordmessage="!!Save record before upload attachments",
            _fired='^#FORM.controller.loaded',
            _if='!store || store.len()==0',
            parentForm=parentForm,
            frm=frame.form.js_form,frame=frame)
        frame.dataController("frm.lazySave()",frm=frame.form.js_form,_fired='^.saveDescription')
        return frame

    @extract_kwargs(default=True,uploader=True)
    @struct_method
    def at_attachmentChips(self,pane,datapath='.attachments',table=None,maintable_id=None,
                           ask=None,download=False,parentForm=True,addLabel=None,emptyMessage=None,
                           nodeId=None,default_kwargs=None,uploader_kwargs=None,**kwargs):
        if not table:
            maintable = pane.getInheritedAttributes().get('table') or self.maintable
            table = self.db.table(maintable).attributes['atc_attachmenttable']
        nodeId = nodeId or 'atc_chips_%i' %id(pane)
        uploaderId = '%s_uploader' %nodeId
        store_kwargs = dict()
        if maintable_id:
            store_kwargs['maintable_id'] = maintable_id
        else:
            store_kwargs['maintable_id'] = '=#FORM.pkey'
            store_kwargs['_loader'] = '^#FORM.controller.loaded'
        wrapper = pane.div(datapath=datapath,nodeId=nodeId,_class='atc_chips',
                           dropTarget=True,dropTypes='Files',
                           onDrop="genro.nodeById('%s').attr.onDrop(dropInfo,files);" %uploaderId,
                           **({} if parentForm else {'parentForm':False}),
                           **kwargs)
        self.subscribeTable(table,True)
        # the upload chip leads, so it stays in sight however many attachments follow
        wrapper.dropUploader(label=addLabel or '!!Attach',openOnClick=True,
                             ask=ask,
                             onUploadingMethod=self.onUploadingAttachment,
                             onUploadedMethod=self.onUploadedAttachment,
                             rpc_maintable_id=maintable_id.replace('^','=') if maintable_id else '=#FORM.pkey',
                             rpc_attachment_table=table,
                             onResult="this.fireEvent('.reload',true);%s" %(uploader_kwargs.pop('onResult',None) or ''),
                             _class='atc_chips_add',nodeId=uploaderId,
                             **{f'rpc_{k}':v for k,v in default_kwargs.items()},
                             **uploader_kwargs)
        mb = wrapper.multibutton(value='^.clicked',sticky=False,caption='atc_chip_caption',
                                 deleteAction="""if(this.form && this.form.isDisabled()){
                                                     return;
                                                 }
                                                 this._value.getNode('store').gnrwdg.store.deleteAsk([value]);""")
        mb.store(table=table,storepath='.store',nodeId='%s_store' %nodeId,condition='$maintable_id=:maintable_id',
                 columns='$description,$fileurl,$filepath,$external_url,$_row_count',
                 order_by='$_row_count',applymethod=self.atc_chipsApply,
                 _if='maintable_id && maintable_id!="*newrecord*" && maintable_id!="*norecord*"',
                 _else='this.store.clear();',_reloader='^.reload',
                 liveUpdateUnattended=True,**store_kwargs)
        wrapper.div(emptyMessage or '!!No attachments',_class='atc_chips_message')
        formId = '%s_form' %nodeId
        wrapper.thFormHandler(table=table,formId=formId,datapath='.preview',
                              formResource='gnrcomponents/attachmanager/attachmanager:FormChips',
                              store_storeType='Collection',store_parentStore=nodeId,atcDownload=download,
                              **({'dialog_fullScreen':True} if self.isMobile else {'dialog_parentRatio':.9}))
        wrapper.attributes.update({
            'subscribe_form_%s_onLoaded' %formId:"AttachManager.chipsLoaded('%s');" %formId,
            'subscribe_form_%s_onSaved' %formId:"this.fireEvent('.reload',true);",
            'subscribe_form_%s_onDismissed' %formId:"AttachManager.chipsDismissed(this,'%s');" %formId})
        wrapper.dataController("""
            var row = store?store.getNodeByAttr('_pkey',clicked.action):null;
            if(!row){
                return;
            }
            if(row.attr.external_url){
                genro.openBrowserTab(row.attr.fileurl);
                return;
            }
            genro.formById(formId).load({destPkey:row.attr._pkey});
            """,clicked='^.clicked',store='=.store',formId=formId,_if='clicked')
        wrapper.dataController("genro.dom.setClass(chips,'atc_chips_isempty',!(store && store.len()));",
                               store='^.store',chips=wrapper.js_domNode)
        if parentForm:
            wrapper.dataController("genro.dom.setClass(chips,'atc_chips_locked',this.form?this.form.isDisabled():false);",
                                   locked='^#FORM.controller.locked',status='^#FORM.controller.status',
                                   chips=wrapper.js_domNode)
        return wrapper

    @public_method
    def atc_chipsApply(self,selection,**kwargs):
        tblobj = selection.dbtable
        def apply_chip(row):
            filepath = row.get('filepath')
            ext = os.path.splitext(filepath or row.get('external_url') or '')[1].lower()
            if row.get('external_url'):
                kind,size = 'link',None
            else:
                kind = 'image' if ext in IMAGES_EXT else 'video' if ext in VIDEOS_EXT else 'pdf' if ext == '.pdf' else 'file'
                sn = tblobj._atcStorageNode(row) if filepath else None
                size = sn.size if sn and sn.exists else None
            return dict(atc_chip_caption=chipCaption(description=row.get('description'),ext=ext,
                                                     size=size,kind=kind))
        selection.apply(apply_chip)

    def _handleFileHash(self,kwargs):
        file_handle = kwargs.get('file_handle')
        kwargs['filepath_original_name'] = os.path.basename(file_handle.filename)
        kwargs['filepath_hash'] = hashlib.md5(file_handle.stream.read()).hexdigest()
        file_handle.stream.seek(0)

    @public_method
    def onUploadingAttachment(self,kwargs):
        attachment_table = kwargs.get('attachment_table')
        maintable_id = kwargs.get('maintable_id')
        filename = kwargs.get('filename')
        self._handleFileHash(kwargs)
        attachment_tblobj =  self.db.table(attachment_table)
        atcNode = attachment_tblobj._getDestAttachmentNode(maintable_id=maintable_id,filename=filename)
        kwargs['uploadPath'] = atcNode.dirname
        kwargs['filename'] = atcNode.basename
        kwargs['_atc_description'] = atcNode.cleanbasename
        kwargs['_atc_filepath'] = atcNode.fullpath

    @public_method
    def onUploadedAttachment(self,file_url=None, file_path=None, file_ext=None, action_results=None,
                                **kwargs):
        attachment_table = kwargs.get('attachment_table')
        maintable_id = kwargs.get('maintable_id')
        attachment_tblobj =  self.db.table(attachment_table)
        uploaderId = kwargs.get('uploaderId')
        pkey = kwargs.get('pkey')
        filepath = file_path or kwargs.get('_atc_filepath')
        if pkey and pkey != '*newrecord*':
            with attachment_tblobj.recordToUpdate(pkey) as record:
                record['filepath'] = filepath
                for k,v in kwargs.items():
                    if k.startswith('_'):
                        continue
                    if v is not None and attachment_tblobj.column(k) is not None:
                        record[k] = v
            self.db.commit()
            attachment_tblobj.onUploadedAttachment(record['id'])
            return
        record = attachment_tblobj.newrecord(maintable_id=maintable_id,mimetype=kwargs.get('mimetype'),
                    description=kwargs.get('_atc_description'),filepath=filepath)
        for k,v in kwargs.items():
            if k.startswith('_'):
                continue
            if v is not None and attachment_tblobj.column(k) is not None:
                record[k] = v
        attachment_tblobj.insert(record)
        self.db.commit()
        attachment_tblobj.onUploadedAttachment(record['id'])
        self.clientPublish('inserted_attachment',nodeId=uploaderId,record_id=record['id'])
        
        
    @public_method
    def onUploadingAttachmentUpd(self,kwargs):
        attachment_table = kwargs.get('attachment_table')
        maintable_id = kwargs.get('maintable_id')
        filename = kwargs.get('filename')
        self._handleFileHash(kwargs)
        attachment_tblobj =  self.db.table(attachment_table)
        atcNode = attachment_tblobj._getDestAttachmentNode(maintable_id=maintable_id,filename=filename)
        kwargs['uploadPath'] = atcNode.dirname
        kwargs['filename'] = atcNode.basename
        kwargs['_atc_description'] = atcNode.cleanbasename
        kwargs['_atc_filepath'] = atcNode.fullpath
