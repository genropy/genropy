# -*- coding: utf-8 -*-

from gnr.web.gnrbaseclasses import BaseComponent
from gnr.core.gnrdecorator import public_method

class View(BaseComponent):
    
    def th_hiddencolumns(self):
        return '$data,$pkg'

    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('code',width='10em')
        r.fieldcell('objtype',width='10em')
        r.fieldcell('tbl',width='15em')
        r.fieldcell('userid',width='10em')
        r.fieldcell('description',width='20em')
        r.fieldcell('authtags',width='6em', name='!![en]Tags')
        r.fieldcell('private',width='3em', tick=True, name='!![en]Priv.')
        r.fieldcell('__mod_ts',name='Local modTS',width='8em')
        r.fieldcell('resource_status',width='14em')

        if self.isDeveloper():
            r.cell('save_as_resource',calculated=True,format_buttonclass='buttonInGrid',
                        format_isbutton='!!Make resource',
                        format_onclick="""PUBLISH save_uo_as_resource = {pkeys:this.widget.getSelectedPkeys().length? this.widget.getSelectedPkeys():[this.widget.rowByIndex($1.rowIndex)['_pkey']]};""",
                        name=' ',width='8em')

    def th_order(self):
        return 'code'
    
    def th_query(self):
        return dict(column='code', op='contains', val='')

    def th_options(self):
        return dict(virtualStore=False,addrow=False)

    def th_view(self,view):
        view.dataRpc(None,self.db.table('adm.userobject').saveAsResource,
                        subscribe_save_uo_as_resource=True,
                       _if='pkeys',_onResult='FIRE .runQueryDo;',
                        _lockScreen=True)
    
    def th_top_custom(self,top):
        top.slotToolbar('2,sections@types,*,sections@flags,2',childname='upper',_position='<bar')

    def th_bottom_custom(self,bottom):
        bottom.slotToolbar('2,sections@packages,*,sections@systemuserobject,2', sections_packages_multiButton=15)

    def th_sections_packages(self):
        return self.th_distinctSections(table='adm.userobject',field='pkg')

    def th_sections_types(self):
        return self.th_distinctSections(table='adm.userobject',field='objtype')
    
    def th_sections_flags(self):
        return [dict(code='all', caption='!!All'),
                dict(code='is_mail',caption='!!Mail', condition="$is_mail IS TRUE"),
                dict(code='is_print',caption='!!Print', condition="$is_print IS TRUE"),
                dict(code='is_row',caption='!!Row', condition="$is_row IS TRUE"),
                dict(code='any',caption='!!Any', condition="$flags IS NOT NULL")]

    def th_sections_systemuserobject(self):
        return [dict(code='standard',caption='!!Standard',
                    condition="$system_userobject IS NOT TRUE"),
                dict(code='system',caption='!!System',
                    condition="$system_userobject IS TRUE")]


class View_query(BaseComponent):
    
    def th_hiddencolumns(self):
        return '$pkg'
    
    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('code',width='10em')
        r.fieldcell('userid',width='6em')
        r.fieldcell('description',width='20em')
        r.fieldcell('authtags',width='6em')
        r.fieldcell('private',width='6em')

    def th_options(self):
        return dict(virtualStore=False,addrow=False)


class View_rpcquery(View_query):
    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('code',width='8em')
        r.fieldcell('description',width='25em')
        r.fieldcell('userid',width='6em')
        
        
class View_template(View):
    
    def th_top_custom(self,top):
        top.slotToolbar('2,sections@flags,*',childname='upper',_position='<bar')

    def th_bottom_custom(self,bottom):
        bottom.slotToolbar('2,sections@packages,*', sections_packages_multiButton=15)
        
    def th_options(self):
        return dict(addrow=True, virtualStore=False)


class Form(BaseComponent):

    def th_form(self, form):
        bc = form.center.borderContainer(datapath='.record')
        self.objectParameters(bc.contentPane(region='top'))
        self.objectResourceForm(bc.stackContainer(region='center', selectedPage='^.objtype', margin='2px'))
        
    def objectResourceForm(self,sc):
        for obj in self.db.table('adm.userobject').query(columns='$objtype',distinct=True).fetch():
            objtype = obj['objtype']
            getattr(self,f'objectResource_{objtype}',self.objectResource_base)(sc.borderContainer(pageName=objtype))

    def objectResource_base(self,bc, **kwargs):
        bc.contentPane(region='center').formbuilder().field('data')

    def objectResource_query(self,bc, **kwargs):
        fb = bc.contentPane(region='center').formbuilder(cols=1)
        fb.div('^#FORM.query_as_txt', height='100%', width='100%')
        fb.dataRpc('#FORM.query_as_txt',self.translateWhere, query_object_id='^.id', 
                                            objtype='=#FORM.record.objtype',
                                            _if='objtype=="query"',
                                            table='=#FORM.record.tbl')
        
    @public_method
    def translateWhere(self, query_object_id=None, table=None, **kwargs):
        if not query_object_id:
            return
        qobj= self.db.table('adm.userobject').record(query_object_id, mode='bag')
        wherebag = qobj['data.where']
        return self.db.whereTranslator.toHtml(table,wherebag) 

    def objectResource_template(self,bc, **kwargs):
        bc.dataFormula('#FORM.is_mail', 'is_mail?"*":null', is_mail='^#FORM.record.is_mail')
        bc.dataFormula('#FORM.is_print', 'is_print?true:null', is_print='^#FORM.record.is_print')
        bc.css('.uo_tpl_sheet', """max-width:60em;margin:1em auto;background:var(--surface-bg);
                                   border:thin solid var(--border-color);border-radius:var(--radius-md);
                                   box-shadow:0 .35em .9em -.5em #0003;""")
        bc.css('.uo_tpl_head', 'padding:.6em 1em;border-bottom:thin solid var(--border-color);')
        bc.css('.uo_tpl_lbl', 'color:var(--text-muted);margin-right:.6em;')
        bc.css('.uo_tpl_subject', 'font-weight:600;')
        bc.css('.uo_tpl_subject.uo_tpl_inherited', 'font-weight:normal;font-style:italic;color:var(--text-muted);')
        bc.css('.uo_tpl_body', 'min-height:12em;padding:1em;box-sizing:border-box;')
        languages = self.db.table('adm.language').query(columns='$code', order_by='$code').fetch()
        if not languages:
            bc.dataFormula('#FORM.paletteCode', "pkey?'template_editor_'+pkey:null", pkey='^#FORM.pkey')
            self._userobjectTemplateChunk(bc.contentPane(region='center'),
                                          field='data', paletteCode='^#FORM.paletteCode')
            return
        tc = bc.tabContainer(region='center', margin='2px')
        variants = [('base', '!![en]Base', 'data')]
        variants += [(r['code'], r['code'].upper(), f'data_localized.{r["code"]}') for r in languages]
        bc.dataFormula('#FORM.is_mail_base', 'is_mail?"*,language":null', is_mail='^#FORM.record.is_mail')
        bc.dataFormula('#FORM.is_mail_localized', 'is_mail?"subject":null', is_mail='^#FORM.record.is_mail')
        for code, title, field in variants:
            bc.dataFormula(f'#FORM.paletteCode_{code}', f"pkey?'template_editor_'+pkey+'_{code}':null",
                           pkey='^#FORM.pkey')
            self._userobjectTemplateChunk(tc.contentPane(title=title),
                                          field=field, paletteCode=f'^#FORM.paletteCode_{code}',
                                          emailChunk='^#FORM.is_mail_base' if code == 'base' else '^#FORM.is_mail_localized')

    def _userobjectTemplateChunk(self, pane, field=None, paletteCode=None, emailChunk='^#FORM.is_mail'):
        sheet = pane.div(_class='uo_tpl_sheet')
        subject = f'^#FORM.record.{field}.metadata.email.subject'
        head = sheet.div(_class='uo_tpl_head', hidden='^#FORM.record.is_mail?=!#v')
        head.span('!![en]Subject', _class='uo_tpl_lbl')
        head.span(subject, _class='uo_tpl_subject')
        if field != 'data':
            head.span('^#FORM.record.data.metadata.email.subject',
                      _class='uo_tpl_subject uo_tpl_inherited', hidden=subject)
        sheet.templateChunk(template=f'^#FORM.record.{field}',
                            editable=True,
                            table='^#FORM.record.tbl',
                            selfsubscribe_onChunkEdit='this.form.save();',
                            emailChunk=emailChunk,
                            showLetterhead='^#FORM.is_print',
                            paletteCode=paletteCode,
                            _class='uo_tpl_body')

    def objectResource_dash_groupby(self,bc, **kwargs):
        pass

    
        
    def objectParameters(self, pane):
        fb = pane.formbuilder(cols=2, border_spacing='4px')
        fb.field('code')
        fb.field('description')
        fb.field('tbl', hasDownArrow=True)
        fb.field('private')
        fb.field('authtags', tag='checkBoxText', lbl='!![en]Auth Tags',
                 table='adm.htag', alternatePkey='authorization_tag', popup=True)
        
        fb.field('flags', tag='checkBoxText', lbl='!![en]Flags',
                 values='is_print:[!![en]Print],is_row:[!![en]Row],is_mail:[!![en]Mail]',
                 readOnly='^.objtype?=#v!="template"', popup=True)
        fb.field('notes', tag='simpleTextArea', colspan=2, width='100%', height='40px')
        
    def th_top_custom(self, top):
        bar = top.bar.replaceSlots('right_placeholder', 'right_placeholder,5,save_res')
        bar.save_res.slotButton('!!Save resource', _tags='_DEV_').dataController(
                                """PUBLISH save_uo_as_resource = {pkeys:[_pkey]};""",
                                _pkey='=#FORM.pkey')
    
    def addUserObjectPrompt(self):
        return dict(title='!![en]Object parameters',
                                    fields=[dict(value='^.code', lbl='!![en]Code', validate_notnull=True),
                                            dict(value='^.tbl',tag='dbSelect',lbl='!![en]Table',
                                                 table='adm.tblinfo', hasDownArrow=True, validate_notnull=True),
                                            #dict(value='^.flags', tag='checkBoxText', lbl='!![en]Flags',
                                            #     values='is_print:[!![en]Print],is_row:[!![en]Row],is_mail:[!![en]Mail]',
                                            #     popup=True)
                                            ])

    def th_options(self):
        return dict(copy_paste='*', defaultPrompt=self.addUserObjectPrompt())
        

class Form_query(Form):
    def th_form(self, form):
        pane = form.record
        fb = pane.formbuilder(cols=2, border_spacing='4px')
        fb.field('code')
        fb.field('description')
        fb.field('notes')
        fb.field('authtags', tag='checkBoxText', lbl='!![en]Auth Tags',
                 table='adm.htag', alternatePkey='authorization_tag', popup=True)
        fb.field('private')
        fb.field('quicklist')
        

class Form_rpcquery(BaseComponent):
    def th_form(self, form):
        bc = form.center.borderContainer()
        fb = bc.contentPane(region='top').formbuilder(cols=2, border_spacing='4px',
                                                    datapath='.record')
        fb.field('code')
        fb.field('description')
        fb.field('notes',colspan=2,width='100%')
        fb.div('^.data.where_as_html',height='80px',width='100%',overflow='auto',
                    colspan=2,_class='fakeTextBox',lbl='Where')
        center = bc.tabContainer(region='center',margin='2px')
        self.tokenManagement(center.borderContainer(title='Tokens'))
        center.contentPane(title='!![en]Extended parameters').tree(storepath='#FORM.record.data')


    def tokenManagement(self,bc):
        th = bc.contentPane(region='center').plainTableHandler(relation='@tokens',delrow=True,
                                                                grid_selected_external_url='#FORM.current_external_url',
                                                                    viewResource='ViewFromUserobject')
        bar = th.view.top.bar.replaceSlots('delrow','delrow,addtoken')
        bar.addtoken.slotButton('Add token').dataRpc(self.addRpcQueryToken,
                                        _ask=dict(title='!![en]Get token',
                                                    fields=[dict(name='max_usages',tag='numberTextBox',lbl='Max usages'),
                                                            dict(name='expiry',tag='dateTimeTextBox',lbl='Expiry'),
                                                            dict(name='allowed_user',lbl='Allowed user')]),
                                        userobject_id='=#FORM.record.id')

    def th_options(self):
        return dict(dialog_height='400px', dialog_width='600px',duplicate=True)
    
    @public_method
    def addRpcQueryToken(self,userobject_id=None,max_usages=None,expiry=None,allowed_user=None):
        self.db.table('sys.external_token').create_token(
            page_path='/sys/rpcquery_token',
            method='execute',

            userobject_id=userobject_id,
            max_usages=max_usages,
            expiry=expiry,
            allowed_user=allowed_user
        )
        self.db.commit()

class ViewCustomColumn(BaseComponent):
    
    def th_hiddencolumns(self):
        return '$pkg'
    
    def th_struct(self,struct):
        r = struct.view().rows()
        r.fieldcell('code',width='10em')
        r.fieldcell('userid',width='6em')
        r.fieldcell('description',width='6em')
        r.fieldcell('notes',width='6em')
        r.fieldcell('authtags',width='6em')
        r.fieldcell('private',width='6em')
        
    def th_order(self):
        return 'code'

    def th_query(self):
        return dict(column='objtype', op='contains', val='')

    def th_condition(self):
        return dict(condition='$tbl=:curr_tbl AND $objtype=:ot',condition_ot='formulacolumn',condition_curr_tbl='=current.tbl')

    def th_options(self):
        return dict(virtualStore=False)


class FormCustomColumn(BaseComponent):

    def th_form(self, form):
        pane = form.record.div(margin_left='10px',margin_right='20px',margin_top='10px')
        fb = pane.formbuilder(cols=2, border_spacing='4px',width='100%',fld_width='100%')
        fb.field('code',validate_notnull=True)
        fb.field('description',validate_notnull=True)
        fb.field('notes',colspan=2)
        fb.field('private',html_label=True)
        fb.filteringSelect(value='^.data.dtype',values='B:[!![en]Boolean],T:[!![en]Text],N:[!![en]Numeric],L:[!![en]Integer]',lbl='!!Data type',validate_notnull=True)
        fb.textbox(value='^.data.fieldname',lbl='!!Field',validate_notnull=True)
        fb.textbox(value='^.data.group',lbl='!!Group')
        fb.simpleTextArea(value='^.data.sql_formula',lbl='Sql',colspan=2,width='100%',height='50px')


    @public_method
    def th_onLoading(self,record, newrecord, loadingParameters, recInfo):
        if newrecord:
            record['userid'] = self.user


    def th_options(self):
        return dict(#newTitleTemplate='!!New custom column',titleTemplate='Column:$code-$description',modal=True,
                    default_objtype='formulacolumn',
                    default_tbl='=current.tbl',
                    default_pkg='=current.pkg',dialog_height='210px',dialog_width='500px',
                    duplicate=True)


class Form_template(Form):

    def th_options(self):
        return dict(default_objtype='template',
                    duplicate=True,
                    defaultPrompt=self.addUserObjectPrompt())


class ViewMultidomain(BaseComponent):
    """Minimal view used by /multidb/multidomain_dashboard for cross-store
    exchange of userobjects. No filter sections, no extra actions — just
    the columns relevant to spot a row to drag across stores.
    """

    def th_hiddencolumns(self):
        return '$data,$pkg,$preview,$notes,$authtags,$flags,$required_pkg,$identifier'

    def th_struct(self, struct):
        r = struct.view().rows()
        r.fieldcell('code', width='12em')
        r.fieldcell('objtype', width='8em')
        r.fieldcell('tbl', width='14em')
        r.fieldcell('userid', width='8em')
        r.fieldcell('description', width='20em')
        r.fieldcell('private', width='3em', tick=True, name='!![en]Priv.')
        r.fieldcell('__mod_ts', width='10em', name='!![en]Mod TS')

    def th_order(self):
        return 'code'

    def th_options(self):
        return dict(virtualStore=False, addrow=False, copy_paste=False)
