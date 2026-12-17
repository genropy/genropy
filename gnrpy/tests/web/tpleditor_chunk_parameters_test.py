"""Structural checks on the templateChunk palette editor (issue #1283).

Every pane here is built through the same entry point the browser uses --
``remoteBuilder`` -> ``te_chunkEditorPane`` -- on a real site: the component
under test is the one in this working tree and no struct object is faked.
"""

import inspect
import os
import re

from core.common import BaseGnrTest

from gnr.app.gnrapp import GnrApp
from gnr.core.gnrbag import Bag
from gnr.web.gnrdummysite import GnrDummySite

CHUNK_COMPONENT = 'gnrcomponents/tpleditor:ChunkEditor'
CHUNK_TABLE = 'adm.htmltemplate'
GRID_DATAPATHS = ('.varsgrid', '.parametersgrid')
# the assignment macros of funcCreate (gnrlang.js): the expression ends at the first ';'
ASSIGNMENT_MACRO = re.compile(r'(?:\W|^)(?:SET|PUT|FIRE|FIRE_AFTER|PUBLISH) \s*\^?[\w.#@$?-]+\s*=\s*([^;\r\n]*)',
                              re.M)


def struct_nodes(struct):
    """Depth first walk of a built struct, yielding every node in it."""
    for node in struct.nodes:
        yield node
        if isinstance(node.value, Bag):
            yield from struct_nodes(node.value)


class TestChunkEditorParameters(BaseGnrTest):
    """No daemon is started for this class: nothing here may need one."""

    @classmethod
    def setup_class(cls):
        super().setup_class()
        app = GnrApp(cls.test_instance_name)
        app.db.model.check(applyChanges=True)
        app.db.commit()
        cls.site = GnrDummySite(cls.test_instance_name, site_name=cls.test_instance_name)

    def chunk_editor_page(self):
        page = self.site.dummyPage
        page.mixinComponent(CHUNK_COMPONENT)
        return page

    def chunk_editor_pane(self, **kwargs):
        return self.site.dummyPage.remoteBuilder(handler='te_chunkEditorPane',
                                                 py_requires=CHUNK_COMPONENT,
                                                 table=CHUNK_TABLE,
                                                 paletteId='tpl_editor_floating',
                                                 **kwargs)

    def metadata_grids(self, pane):
        """Region and store of every bagGrid of the Metadata tab, by datapath."""
        result = {}
        for node in struct_nodes(pane):
            datapath = node.attr.get('datapath')
            if datapath in GRID_DATAPATHS:
                stores = [n.attr['storepath'] for n in struct_nodes(node.value)
                          if n.attr.get('tag') == 'BagStore']
                result[datapath] = dict(region=node.attr.get('region'),
                                        height=node.attr.get('height'),
                                        storepath=stores[0] if stores else None)
        return result

    def save_buttons(self, pane):
        """The save buttons of the palette bars, the ones compiling the chunk."""
        return [node for node in struct_nodes(pane)
                if node.attr.get('tag') == 'SlotButton'
                and 'te_compileTemplate' in (node.attr.get('action') or '')]

    def test_component_under_test(self):
        # the editable install resolves gnr.* to the main checkout, so make sure
        # the component being exercised is the one in this working tree
        mixined = self.site.dummyPage.mixinComponent(CHUNK_COMPONENT)
        component_file = inspect.getsourcefile(mixined._te_frameChunkInfo)
        assert component_file == os.path.join(self.test_genro_root, 'resources',
                                             'common', 'gnrcomponents', 'tpleditor.py')

    def test_parameters_hidden_by_default(self):
        grids = self.metadata_grids(self.chunk_editor_pane())
        assert '.parametersgrid' not in grids
        # the variables grid keeps the whole Metadata tab, as before #1283
        assert grids['.varsgrid']['region'] == 'center'
        assert grids['.varsgrid']['height'] is None

    def test_parameters_shown_on_request(self):
        grids = self.metadata_grids(self.chunk_editor_pane(showParameters=True))
        assert grids['.parametersgrid']['storepath'] == '#ANCHOR.data.parameters'
        assert grids['.parametersgrid']['region'] == 'center'
        # the variables grid makes room for it, as in the full template editor
        assert grids['.varsgrid']['region'] == 'bottom'
        assert grids['.varsgrid']['height'] == '60%'

    def test_body_is_edited_with_jodit_inside_the_letterhead_box(self):
        nodes = list(struct_nodes(self.chunk_editor_pane()))
        tags = {node.attr.get('tag') for node in nodes}
        assert not tags & {'ckEditor', 'ExtendedCkeditor'}
        editors = [node for node in nodes if node.attr.get('tag') == 'ExtendedJoditEditor']
        assert len(editors) == 1
        assert editors[0].attr['value'] == '^.data.content'
        assert editors[0].attr['css_value'] == '^.data.content_css'
        assert editors[0].attr['bodyStyle'] == '^.editor.bodyStyle'
        box = [node for node in nodes
               if node.attr.get('tag') == 'dataFormula' and node.attr.get('path') == '.editor.bodyStyle']
        assert len(box) == 1
        assert box[0].attr['height'] == '^.editor.height'
        assert box[0].attr['width'] == '^.editor.width'

    def test_scripts_survive_the_macro_expansion(self):
        # a truncated expression is a SyntaxError that stops the page build (#1568)
        for pane in (self.chunk_editor_pane(), self.chunk_editor_pane(showParameters=True)):
            for node in struct_nodes(pane):
                code = node.attr.get('script') or node.attr.get('formula')
                if not isinstance(code, str):
                    continue
                for expression in ASSIGNMENT_MACRO.findall(code.replace(';SET', '; SET')):
                    balanced = (expression.count("'") % 2 == 0 and expression.count('"') % 2 == 0
                                and expression.count('(') == expression.count(')'))
                    assert balanced, f'{node.label}: truncated macro expression {expression!r}'

    def test_save_button_forwards_the_parameters(self):
        for pane in (self.chunk_editor_pane(), self.chunk_editor_pane(showParameters=True)):
            buttons = self.save_buttons(pane)
            assert buttons
            for button in buttons:
                # .data.parametersbag was a dangling path: nothing ever wrote it
                assert button.attr['pb'] == '=.data.parameters'
                assert button.attr['vb'] == '=.data.varsbag'

    def test_parameter_formats_reach_the_compiled_template(self):
        parameters = Bag()
        parameters.setItem('r_0', Bag(dict(code='occurrences', format='#,##0')))
        parameters.setItem('r_1', Bag(dict(code='notification_url', mask='%s/detail')))
        compiled = self.chunk_editor_page().te_compileTemplate(
            table=CHUNK_TABLE,
            datacontent='<p>$occurrences</p><p>$notification_url</p>',
            varsbag=Bag(), parametersbag=parameters)['compiled']
        attributes = compiled.getAttr('main')
        assert attributes['formats']['occurrences'] == '#,##0'
        assert attributes['masks']['notification_url'] == '%s/detail'
        # parameters are not columns of the template table
        assert 'occurrences' not in attributes['columns']

    def test_empty_content_compiles_to_an_empty_main(self):
        for content in (None, '', '  \n'):
            compiled = self.chunk_editor_page().te_compileTemplate(
                table=CHUNK_TABLE, datacontent=content, varsbag=Bag())['compiled']
            assert not (compiled['main'] or '').strip()
