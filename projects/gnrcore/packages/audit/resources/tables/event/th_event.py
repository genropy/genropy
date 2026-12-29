#!/usr/bin/python
# -*- coding: utf-8 -*-

import datetime

from gnr.web.gnrbaseclasses import BaseComponent
from gnr.core.gnrdecorator import public_method


COLUMNS = ('$event_id,$queue_id,$txid,$ts,$tbl,$record_pkey,$op,$version,$expected_version,'
           '$username,$data')


class EventSelection(BaseComponent):

    @public_method
    def th_selectmethod(self, countOnly=False, **kwargs):
        """The events, with the caption and the changed fields of the records the user may read
        only. The columns are not the caller's: ``data`` is needed here and never reaches the client."""
        audit = self.application.packages['audit']
        if not audit.historyAllowed(self.userTags):
            raise self.exception('user_not_allowed', method='th_selectmethod')
        kwargs['columns'] = COLUMNS
        with audit.historyOpened():
            selection = self.app._default_getSelection(countOnly=countOnly, **kwargs)
            if not countOnly:
                self.audit_readableSelection(selection)
        return selection

    def audit_readableSelection(self, selection):
        eventtbl = self.db.table('audit.event')
        pkeys = {}
        for row in selection.data:
            pkeys.setdefault(row['tbl'], set()).add(row['record_pkey'])
        readable = {tbl: eventtbl.readablePkeys(tbl, keys) for tbl, keys in pkeys.items()}
        captions = {tbl: eventtbl.recordCaptions(tbl, keys) for tbl, keys in readable.items()}
        hidden = {tbl: eventtbl.displayHiddenColumns(tbl) for tbl in pkeys}
        reserved = self._('!![en](reserved)')

        def cb(row):
            tbl, pkey = row['tbl'], row['record_pkey']
            if pkey not in readable[tbl]:
                return dict(caption=reserved, changes='', data=None)
            paths = eventtbl.changedPaths(tbl, row['data'], hidden=hidden[tbl]) if row['op'] == 'U' else []
            return dict(caption=captions[tbl].get(pkey) or pkey, data=None,
                        changes=', '.join(eventtbl.pathLabel(tbl, path) for path in paths))
        selection.apply(cb)


class View(EventSelection):

    def th_struct(self, struct):
        r = struct.view().rows()
        r.fieldcell('event_id', width='6em')
        r.fieldcell('ts', width='10em')
        r.fieldcell('tbl', width='12em')
        r.fieldcell('record_pkey', width='12em')
        r.fieldcell('op', width='3em')
        r.fieldcell('version', width='4em')
        r.fieldcell('username', width='8em')

    def th_order(self):
        return 'event_id:d'

    def th_query(self):
        return dict(column='tbl', op='contains', val='')


class Form(BaseComponent):

    def th_form(self, form):
        pane = form.record
        fb = pane.formbuilder(cols=2, border_spacing='4px')
        fb.field('tbl')
        fb.field('record_pkey')
        fb.field('op')
        fb.field('version')
        fb.field('expected_version')
        fb.field('ts')
        fb.field('username')
        fb.field('txid')
        fb.field('queue_id')
        fb.field('caller', colspan=2, width='100%')
        fb.field('sqlcommand', colspan=2, width='100%')

    def th_options(self):
        return dict(dialog_height='400px', dialog_width='600px', readOnly=True)


class ViewTableHistory(EventSelection):
    """The events of one table, in the table history palette."""

    def th_struct(self, struct):
        r = struct.view().rows()
        r.fieldcell('version', name='V', width='2em')
        r.fieldcell('ts', name='!![en]Date', width='9em', filterField=True)
        r.fieldcell('op', name='!![en]Event', width='7em', filterField=True,
                    values='I:[!![en]Inserted],U:[!![en]Modified],D:[!![en]Deleted],A:[!![en]Initial state]')
        r.cell('caption', name='!![en]Record', width='12em', calculated=True, filterField=True)
        r.fieldcell('username', name='!![en]User', width='7em', filterField=True)
        r.cell('changes', name='!![en]Changed fields', width='12em', calculated=True,
               filterField=True, filterField_aggr=', ')

    def th_order(self):
        return 'event_id:d'

    def th_top_custom(self, top):
        top.slotToolbar('5,sections@event,10,sections@period,*', childname='upper', _position='<bar')

    def th_sections_event(self):
        return [dict(code='all', caption='!![en]All'),
                dict(code='ins', caption='!![en]Inserted', condition="$op='I'"),
                dict(code='upd', caption='!![en]Modified', condition="$op='U'"),
                dict(code='del', caption='!![en]Deleted', condition="$op='D'"),
                dict(code='ini', caption='!![en]Initial state', condition="$op='A'")]

    def th_sections_period(self):
        today = datetime.date.today()
        return [dict(code='d30', caption='!![en]30 days', condition='$ts >= :since',
                     condition_since=today - datetime.timedelta(days=30)),
                dict(code='d90', caption='!![en]90 days', condition='$ts >= :since',
                     condition_since=today - datetime.timedelta(days=90)),
                dict(code='year', caption='!![en]Year', condition='$ts >= :since',
                     condition_since=today - datetime.timedelta(days=365)),
                dict(code='all', caption='!![en]All')]

    def th_queryBySample(self):
        return dict(fields=[dict(field='username', lbl='!![en]User', width='10em'),
                            dict(field='record_pkey', lbl='!![en]Record pkey', width='12em')],
                    cols=2, isDefault=True)
