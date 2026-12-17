#-*- coding: utf-8 -*-
#--------------------------------------------------------------------------
# package           : GenroPy web - see LICENSE for details
# module gnrwebcore : core module for genropy web framework
# Copyright (c)     : 2004 - 2007 Softwell sas - Milano 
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

#Created by Giovanni Porcari on 2007-03-24.
#Copyright (c) 2007 Softwell. All rights reserved.

from gnr.core.gnrlang import GnrException
from gnr.lib.services.mail import MailService
from gnr.core.gnrbag import Bag
from gnr.web.gnrbaseclasses import TableTemplateToHtml
from gnr.core.gnrstring import templateReplace
from gnr.core.gnrdecorator import extract_kwargs


class AdmMailService(MailService):
    
    
    def sendUserTemplateMail(self,record_id=None,letterhead_id=None,
                            template_id=None,table=None,template_code=None,
                            template=None,
                            attachments=None,to_address=None, subject=None,
                            cc_address=None,bcc_address=None,from_address=None,
                            reply_to=None, priority=None, **kwargs):
        mailpars = self.mailParsFromUserTemplate(record_id=record_id,letterhead_id=letterhead_id,
                            template_id=template_id,table=table,template_code=template_code,
                            template=template,
                            attachments=attachments,to_address=to_address,subject=subject,
                            cc_address=cc_address,bcc_address=bcc_address,from_address=from_address,
                            reply_to=reply_to, priority=priority, **kwargs)
        return self.sendmail(**mailpars)
    
    @extract_kwargs(extra=True)
    def mailParsFromUserTemplate(self,record_id=None,letterhead_id=None,
                            template_id=None,table=None,template_code=None,
                            template = None,attachments=None,to_address=None,subject=None,
                            cc_address=None,bcc_address=None,from_address=None,
                            extra_kwargs=None, reply_to=None, priority=None, language=None, **kwargs):
        data_localized = None
        if template:
            if isinstance(template,Bag):
                tpl = template
            else:
                #template = dict(table='',pkey='',field='')
                tpl = self.parent.db.table(template['table']).readColumns(pkey=template['pkey'],
                                                                                columns=f'${template["field"]}',
                                                                                bagFields=True)
        elif template_id:
            tpl,data_localized,table = self.parent.db.table('adm.userobject').readColumns(pkey=template_id,
                                                                columns='$data,$data_localized,$tbl',bagFields=True)
        elif template_code and table:
            tpl,data_localized = self.parent.db.table('adm.userobject').readColumns(where='$tbl=:tb AND $code=:tc AND $objtype=:ot',
                                                             ot='template',tc=template_code,tb=table,
                                                             columns='$data,$data_localized',bagFields=True)
        else:
            raise GnrException('missing parameters for getting template')
        tpl = Bag(tpl)
        metadata = tpl['metadata'] or Bag()
        compiled = tpl['compiled']
        email_pars = dict(Bag(metadata['email_compiled']).items())
        if data_localized:
            if not language and email_pars.get('language'):
                record_id = self.parent.db.table(table).recordAs(record_id)
                language = templateReplace(email_pars['language'],record_id)
            variant = self._localizedTemplate(Bag(data_localized),language)
            if variant:
                compiled = variant['compiled']
                email_pars['subject'] = variant['metadata.email_compiled.subject'] or email_pars.get('subject','')
        htmlbuilder = TableTemplateToHtml(table=self.parent.db.table(table))
        letterhead_id = letterhead_id or metadata['default_letterhead']
        if letterhead_id:
            html_text = htmlbuilder(record=record_id,template=compiled,letterhead_id=letterhead_id, extra_kwargs=extra_kwargs)
        else:
            html_text = htmlbuilder.contentFromTemplate(record=record_id,template=compiled, extra_kwargs=extra_kwargs)
        to_address = to_address or templateReplace(email_pars.get('to_address',''),htmlbuilder.record)
        subject = subject or templateReplace(email_pars.get('subject',''),htmlbuilder.record)
        cc_address = cc_address or templateReplace(email_pars.get('cc_address',''),htmlbuilder.record)
        bcc_address = bcc_address or templateReplace(email_pars.get('bcc_address',''),htmlbuilder.record)
        from_address =from_address or templateReplace(email_pars.get('from_address',''),htmlbuilder.record)
        if not from_address:
            from_address = self.get_account_params(**kwargs)['from_address']
        attachments = attachments or templateReplace(email_pars.get('attachments',''),htmlbuilder.record)
        if attachments and isinstance(attachments,str):
            attachments = attachments.replace('\n',',').split(',')
            attachments = [a for a in attachments if a]
        if not to_address:
            raise GnrException('Missing email address')
        cc_address = set(cc_address.split(',') if cc_address else [])
        bcc_address = set(bcc_address.split(',') if bcc_address else [])

        to_address = to_address.split('\n')
        filtered_to_address = set()
        for addr in to_address:
            if addr.lower().startswith('cc:'):
                cc_address = cc_address.union(set(addr[3:].split(',')))
            elif addr.lower().startswith('bcc:'):
                bcc_address = bcc_address.union(set(addr[4:].split(',')))
            else:
                filtered_to_address = filtered_to_address.union(set(addr.split(',')))
        cc_address = ','.join(cc_address)
        bcc_address = ','.join(bcc_address)
        to_address = ','.join(filtered_to_address)
        kwargs.setdefault('html',True)
        kwargs.update(to_address=to_address,subject=subject,cc_address=cc_address, bcc_address=bcc_address,
                      from_address=from_address, body=html_text,attachments=attachments,
                      reply_to=reply_to, priority=priority)

        return kwargs

    def _localizedTemplate(self,data_localized,language):
        language = (language or '').strip()[:2].lower()
        if not language:
            return
        for code,variant in data_localized.items():
            compiled = variant['compiled'] if variant else None
            body = compiled['main'] if isinstance(compiled,Bag) else compiled
            if code.lower()==language and (body or '').strip():
                return variant
