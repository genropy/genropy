# -*- coding: utf-8 -*-

"""simpleTextArea with shortcuts inside a form

A field with `shortcuts` expands the keycodes it knows while the value is
written into the record. Plain text and expanded text must both reach the
form changes, which is what a record store sends to the server on save.
"""

from gnr.core.gnrbag import Bag


class GnrCustomWebPage(object):
    py_requires = "gnrcomponents/testhandler:TestHandlerFull"

    def test_0_shortcuts_in_form(self, pane):
        """Type into Notes (also 'hw', which expands), click Save: Sent shows the new text"""
        pane.data('.store', Bag(dict(notes='Original notes')))
        form = pane.frameForm(frameCode='shortcuts_form', height='220px', width='600px',
                              datapath='.form', border='1px solid silver')
        form.formStore(storeType='Item', handler='memory', locationpath='.#parent.store')
        bar = form.top.slotBar('*,savebtn,5')
        bar.savebtn.button('Save', action="""var changes = this.form.getFormChanges();
                                             SET #FORM.sent_notes = changes.getItem('record.notes') || 'no notes in the changes';
                                             this.form.save();""")
        fb = form.center.contentPane(datapath='.record').formbuilder(cols=1, border_spacing='3px')
        fb.simpleTextArea(value='^.notes', lbl='Notes', shortcuts='hw:hello world',
                          height='80px', width='400px')
        fb.div('^#FORM.sent_notes', lbl='Sent')
        form.dataController('this.form.load()', _onStart=True)
