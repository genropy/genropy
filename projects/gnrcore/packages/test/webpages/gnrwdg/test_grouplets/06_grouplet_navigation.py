# -*- coding: utf-8 -*-

"""Test page for grouplet navigation: groupletPanel (tree/multiButton),
groupletWizard, collapsible grid, and tree-based menu selection."""


class GnrCustomWebPage(object):
    py_requires = """gnrcomponents/testhandler:TestHandlerFull,
                     gnrcomponents/formhandler:FormHandler,
                     gnrcomponents/grouplet/grouplet:GroupletHandler,
                     gnrcomponents/grouplet/grouplet:GroupletGridHandler,
                     th/th:TableHandler"""

    # --- GroupletPanel ---

    def test_1_panel_tree(self, pane):
        """groupletPanel in tree mode: dialogTableHandler on myprospect with full grouplet tree"""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.myprospect',
            datapath='.prospect_tree',
            viewResource='View',
            formResource='Form',
            view_store__onStart=True)

    def test_2_panel_multibutton_table(self, pane):
        """groupletPanel with topic and table: multiButton selector for technical grouplets"""
        pane.borderContainer(height='500px', border='1px solid silver',
                         datapath='.panel_mb').groupletPanel(
            table='test.myticket',
            topic='technical',
            value='^.data',
            frameCode='mb_table_panel', region='center')

    def test_3_panel_multibutton_no_table(self, pane):
        """groupletPanel with topic, no table: multiButton selector for app grouplets, and no form"""
        pane.borderContainer(height='500px', border='1px solid silver',
                         datapath='.panel_app').groupletPanel(
            topic='app',
            useForm=False,
            value='^.record',
            frameCode='mb_app_panel', region='center')

    # --- GroupletWizard ---

    def test_4_wizard_booking(self, pane):
        """Booking wizard: dialogTableHandler with wizard form"""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.booking',
            datapath='.booking',
            viewResource='View',
            formResource='Form',
            view_store__onStart=True)


    def test_5_wizard_no_summary(self, pane):
        """No-summary wizard (wizard_grouplets root) on myticket.
        Reopen a SAVED ticket, move to step 2, save from the toolbar:
        the wizard must NOT reposition to step 1 on the reload that
        follows the save. A NEW record must still open on step 1, and
        so must ANOTHER saved ticket opened while on step 2.
        Step 2 hosts a groupletGrid whose editors carry
        validate_notnull: emptying product or qty must mark the form
        invalid (no console noise)."""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.myticket',
            datapath='.ticket_wizard',
            viewResource='ViewWizard',
            formResource='FormWizard',
            view_store__onStart=True)

    def test_6_collapsible_grid(self, pane):
        """myprospect with collapsible topic-grid form (FormGrid resource)"""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.myprospect',
            datapath='.prospect_collapsible',
            viewResource='View',
            formResource='FormGrid',
            view_store__onStart=True)

    # --- Menu navigation ---

    def test_7_menu_tree(self, pane):
        """Navigate grouplets via tree menu: click a grouplet caption in the tree
        to render it in the center panel."""
        bc = pane.borderContainer(height='500px', border='1px solid silver',
                                  datapath='.comune_menu')

        left = bc.contentPane(region='left', width='220px',
                              splitter=True, border_right='1px solid silver',
                              padding='10px')
        left.dataRpc('.grouplets_menu', self.gr_getGroupletMenu,
                       table='glbl.comune', _onStart=True)
        left.tree(storepath='.grouplets_menu',
                  hideValues=True,
                  labelAttribute='caption',
                  selectedLabelClass='selectedTreeNode',
                  openOnClick=True,
                  getLabelClass="""
                      if(!node.attr.grouplet_caption){ return 'setting_group'; }
                  """,
                  connect_onClick="""
                      if($2.item.attr.resource && $2.item.attr.grouplet_caption){
                          SET .selected_resource = $2.item.attr.resource;
                          SET .selected_caption = $2.item.attr.grouplet_caption;
                      }
                  """)

        right = bc.borderContainer(region='center')
        top = right.contentPane(region='top', height='30px',
                                padding='5px', border_bottom='1px solid silver')
        top.div('^.selected_caption',
                font_weight='bold', font_size='1.2em')
        right.contentPane(region='center', overflow='auto').grouplet(
            resource='^.selected_resource',
            table='glbl.comune',
            value='^.data')

    def test_8_menu_topic_filter(self, pane):
        """Grouplet menu filtered by topic: tree shows only grouplets within 'technical'"""
        bc = pane.borderContainer(height='500px', border='1px solid silver',
                                  datapath='.ticket_topic_menu')

        left = bc.contentPane(region='left', width='220px',
                              splitter=True, border_right='1px solid silver',
                              padding='10px')
        left.dataRpc('.topic_menu', self.gr_getGroupletMenu,
                       table='test.myticket', topic='technical', _onStart=True)
        left.tree(storepath='.topic_menu',
                  hideValues=True,
                  labelAttribute='caption',
                  selectedLabelClass='selectedTreeNode',
                  openOnClick=True,
                  connect_onClick="""
                      if($2.item.attr.resource && $2.item.attr.grouplet_caption){
                          SET .selected_resource = $2.item.attr.resource;
                          SET .selected_caption = $2.item.attr.grouplet_caption;
                      }
                  """)

        right = bc.borderContainer(region='center')
        top = right.contentPane(region='top', height='30px',
                                padding='5px', border_bottom='1px solid silver')
        top.div('^.selected_caption',
                font_weight='bold', font_size='1.2em')
        right.contentPane(region='center', overflow='auto').grouplet(
            resource='^.selected_resource',
            table='test.myticket',
            value='^.data')

    def test_9_menu_multibutton(self, pane):
        """Non-table grouplet menu with topic: multiButton selection from grouplets/app"""
        frame = pane.framePane(frameCode='app_grouplet_frame',
                               height='500px', border='1px solid silver',
                               datapath='.app_grouplet')
        bar = frame.top.slotBar('*,mb,*', _class='mobile_bar')
        bar.dataRpc('.app_menu', self.gr_getGroupletMenu,
                    topic='app', _onStart=True)
        bar.mb.multibutton(value='^.selected_code', storepath='.app_menu')
        bar.dataController("""
            if(code){
                var node = menu.getNode(code);
                if(node){ SET .selected_resource = node.attr.resource; }
            }
        """, code='^.selected_code', menu='=.app_menu')
        frame.center.contentPane(overflow='auto').grouplet(
            resource='^.selected_resource',
            value='^.record')

    def test_10_menu_dialog_table(self, pane):
        """Ticket system: form_add menu creates typed tickets with dynamic grouplet"""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.myticket',
            datapath='.tickets',
            viewResource='View',
            formResource='Form',
            view_store__onStart=True)

    def test_11_wizard_resume(self, pane):
        """groupletWizardForm with resumeStepField: no toolbar, no padlock.
        Move a saved ticket to step 3 and save, open another ticket, reopen
        the first: it opens on step 3. Moving back saves the step it lands
        on, so closing asks nothing and the ticket reopens there. Going back
        keeps the later steps ticked; the stepper only goes back, forward is
        Next. A NEW record opens on step 1. The recap shows
        the subject (recap_remote_subject, that step only) and the note
        (remote_ticket_note, every step); reopening another ticket on the
        recap shows its subject, not the previous one. draftConfirm: a ticket
        that is not a draft opens on the recap, locked, with only Back to
        draft (backToDraft); a draft's recap has Save draft (saves and closes)
        and Complete Ticket (asks, confirms, reloads read-only)."""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.myticket',
            datapath='.ticket_wizard_resume',
            viewResource='ViewWizard',
            formResource='FormWizardResume',
            view_store__onStart=True)

    def test_12_wizard_left(self, pane):
        """test_11 with stepperPosition='left': the steps in a rail on the
        left, full height, the footer under the step only."""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.myticket',
            datapath='.ticket_wizard_left',
            viewResource='ViewWizard',
            formResource='FormWizardLeft',
            view_store__onStart=True)

    def test_13_wizard_step_summary_left(self, pane):
        """stepSummary=True, stepper on the left: every step reached shows
        its grouplet's __info__ template under the caption, the active one
        included. Fill Contact and Shipping and advance to Confirm. Back to
        Contact: the later steps keep their tick and their summary; change
        the name: the summary follows once the step is saved. A click on a
        later step does nothing: forward is Next. Notes has no template: it
        never shows one."""
        pane.borderContainer(height='420px', border='1px solid silver',
                             datapath='.wizard_summary_left').groupletWizard(
            topic='wizard_summary', value='^.record',
            frameCode='wizard_summary_left', stepperPosition='left',
            stepSummary=True, region='center')

    def test_14_wizard_no_step_summary(self, pane):
        """test_13 without stepSummary: the steps declare a template, and
        the stepper shows only the captions, as before."""
        pane.borderContainer(height='420px', border='1px solid silver',
                             datapath='.wizard_no_summary').groupletWizard(
            topic='wizard_summary', value='^.record',
            frameCode='wizard_no_summary', stepperPosition='left',
            region='center')

    def test_15_wizard_save_on_one_step(self, pane):
        """saveOnNext='charge', saveLabel, confirmedReadOnly on test.booking
        (no draftField). A NEW booking: Period → Holder → Charge saves
        nothing (the list does not grow); the Next of Charge reads Register;
        it inserts the booking and lands on Registered, locked, without
        Back. Close the dialog: no pending-changes question. Reopen the
        booking: it opens on Registered, locked."""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.booking',
            datapath='.booking_save_step',
            viewResource='View',
            formResource='FormSaveStep',
            view_store__onStart=True)

    def test_16_wizard_navigation_bar(self, pane):
        """groupletWizardForm with keepToolbar and the th option
        modal='navigation': a ticket opens in a dialog whose top bar shows
        ‹ Back and the Prev/Next arrows. The arrows move through the list,
        disabled on the first and last ticket; Back closes the dialog."""
        pane.borderContainer(height='500px').contentPane(
            region='center').dialogTableHandler(
            table='test.myticket',
            datapath='.ticket_wizard_navigation',
            viewResource='ViewWizard',
            formResource='FormWizardNavigation',
            view_store__onStart=True)
