"""The 'base' summary template of a dynamic-fields column is its default rendering (issue #14).

Uses the shared test_invoice fixture from this directory's conftest:
``invc.product.details`` is a subfields column pointing to ``invc.product_type``,
whose ``df_custom_templates`` holds the summary templates. The template is
compiled by the template editor of this working tree and rendered on a record
read from the database, as a print does.
"""

import os

import pytest

from gnr.core.gnrbag import Bag
from gnr.core.gnrlang import gnrImport
from gnr.core.gnrstring import templateReplace

from core.common import BaseGnrTest

TPLEDITOR_PATH = os.path.join(os.path.dirname(__file__), '..', '..', '..',
                              'resources', 'common', 'gnrcomponents', 'tpleditor.py')


def setup_module(module):
    BaseGnrTest.setup_class()


def teardown_module(module):
    BaseGnrTest.teardown_class()


class EditorPage:
    """The page side of the template editor: the compiler only reads db and locale."""

    def __init__(self, db):
        self.db = db
        self.locale = 'en-US'


def summary_templates(**templates):
    result = Bag()
    for name, tpl in templates.items():
        result.setItem(name, Bag(dict(tpl=tpl, tplname=name)))
    return result


def template_var(fieldpath, varname, df_template=None):
    return Bag(dict(fieldname=varname, fieldpath=fieldpath, varname=varname,
                    dtype='X', df_template=df_template))


@pytest.fixture(scope='module')
def editor(db_sqlite):
    module = gnrImport(os.path.abspath(TPLEDITOR_PATH), avoidDup=True)
    page = EditorPage(db_sqlite)

    def compile_template(table, varname, *variables):
        varsbag = Bag()
        for i, variable in enumerate(variables):
            varsbag.setItem(f'r_{i}', variable)
        return module.TemplateEditorBase.te_compileTemplate(page, table=table,
                                                            datacontent=f'<p>${varname}</p>',
                                                            varsbag=varsbag)['compiled']
    return compile_template


@pytest.fixture(scope='module')
def product(db_sqlite):
    """A typed product sold in some invoice row, so it is reachable through a relation too."""
    row = db_sqlite.table('invc.invoice_row').query(
        columns='$id,$product_id,@product_id.product_type_id AS product_type_id',
        where='@product_id.product_type_id IS NOT NULL', order_by='$id', limit=1).fetch()[0]
    return dict(id=row['product_id'], product_type_id=row['product_type_id'], invoice_row_id=row['id'])


@pytest.fixture
def set_templates(db_sqlite, product):
    def store(**templates):
        with db_sqlite.table('invc.product_type').recordToUpdate(product['product_type_id']) as rec:
            rec['df_custom_templates'] = summary_templates(**templates)
        with db_sqlite.table('invc.product').recordToUpdate(product['id']) as rec:
            rec['details'] = Bag(dict(color='red', weight='12oz'))
        db_sqlite.commit()
    return store


def render(db, table, pkey, compiled):
    record = db.table(table).record(pkey=pkey, virtual_columns=compiled.getItem('main?virtual_columns')
                                    ).output('bag')
    return templateReplace(compiled, record, safeMode=True, noneIsBlank=False, locale='en-US',
                           formats=compiled.getItem('main?formats'),
                           masks=compiled.getItem('main?masks'),
                           dtypes=compiled.getItem('main?dtypes'),
                           df_templates=compiled.getItem('main?df_templates'))


def generic_formatting(db, product):
    details = db.table('invc.product').recordAs(product['id'])['details']
    return f'<p>{details.getFormattedValue(joiner="<br/>")}</p>'


class TestBaseTemplatePath:

    def test_column_of_the_table(self, db_sqlite):
        path = db_sqlite.table('invc.product').df_getBaseTemplatePath('details')
        assert path == '@product_type_id.df_custom_templates.base.tpl'

    def test_column_through_a_relation(self, db_sqlite):
        path = db_sqlite.table('invc.invoice_row').df_getBaseTemplatePath('@product_id.details')
        assert path == '@product_id.@product_type_id.df_custom_templates.base.tpl'

    def test_column_without_subfields(self, db_sqlite):
        assert db_sqlite.table('invc.product').df_getBaseTemplatePath('description') is None

    def test_alias_column(self, db_sqlite):
        path = db_sqlite.table('invc.invoice_row').df_getBaseTemplatePath('product_details')
        assert path == '@product_id.@product_type_id.df_custom_templates.base.tpl'

    def test_not_a_column(self, db_sqlite):
        assert db_sqlite.table('invc.product').df_getBaseTemplatePath('no_such_column') is None


class TestBaseTemplateInPrint:

    def test_dragged_column_renders_through_base(self, db_sqlite, editor, product, set_templates):
        set_templates(base='Color: $color, weight: $weight')
        compiled = editor('invc.product', 'details', template_var('details', 'details'))
        assert compiled.getItem('main?df_templates') == {
            'details': '@product_type_id.df_custom_templates.base.tpl'}
        assert render(db_sqlite, 'invc.product', product['id'], compiled) == \
            '<p>Color: red, weight: 12oz</p>'

    def test_empty_base_keeps_the_generic_formatting(self, db_sqlite, editor, product, set_templates):
        set_templates(base='')
        compiled = editor('invc.product', 'details', template_var('details', 'details'))
        assert render(db_sqlite, 'invc.product', product['id'], compiled) == \
            generic_formatting(db_sqlite, product)

    def test_explicit_summary_wins_over_base(self, db_sqlite, editor, product, set_templates):
        set_templates(base='Color: $color', label='Weight: $weight')
        label = '@product_type_id.df_custom_templates.label.tpl'
        compiled = editor('invc.product', 'details', template_var('details', 'details', label))
        assert render(db_sqlite, 'invc.product', product['id'], compiled) == '<p>Weight: 12oz</p>'

    def test_column_through_a_relation_renders_through_base(self, db_sqlite, editor, product,
                                                             set_templates):
        set_templates(base='Color: $color')
        compiled = editor('invc.invoice_row', 'product_details',
                          template_var('@product_id.details', 'product_details'))
        assert render(db_sqlite, 'invc.invoice_row', product['invoice_row_id'], compiled) == \
            '<p>Color: red</p>'
