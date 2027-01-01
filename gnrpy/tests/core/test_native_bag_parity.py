"""The same program gives the same result with the legacy classes and with the facade."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

_GNRPY = Path(__file__).resolve().parents[2]

_PROGRAM = r'''
import io, json, sys
from pathlib import Path
from gnr.core.gnrbag import Bag, BagNode, DirectoryResolver

folder = Path(sys.argv[1])
document = folder / 'document.xml'
results = {}

def shape(bag):
    return [(node.label, shape(node.value) if isinstance(node.value, Bag) else node.value,
             dict(node.attr)) for node in bag]

results['mapping'] = shape(Bag(dict(a=1, b='x')))
results['kwargs'] = shape(Bag(a=1))
results['tuples'] = shape(Bag([('a', 1), ('b', 2, dict(caption='B'))]))
results['bag'] = shape(Bag(Bag(dict(a=1))))
results['xml_text'] = shape(Bag(document.read_text()))
results['xml_path'] = shape(Bag(str(document)))
results['xml_file'] = shape(Bag(io.StringIO(document.read_text())))
results['template'] = shape(Bag('<GenRoBag><a>{GREETING}</a></GenRoBag>', _template_kwargs=dict(GREETING='hello')))
results['entities'] = shape(Bag('<GenRoBag><a cap="&amp;lt;b &lt;i&gt;">x</a></GenRoBag>'))
results['empty_bag'] = [isinstance(value, Bag) and len(value) for value in
                        Bag('<GenRoBag><a _T="bag"/><b _T="BAG"/></GenRoBag>').values()]

data = Bag()
data.setItem('customer.name', 'Rossi', caption='Name')
data.setItem('customer.rows.r_0.qty', 3)
data.addItem('dotted.label', 1)
results['paths'] = shape(data)
results['lookup'] = [data['customer.name'], data['customer.name?caption'], data['missing'],
                     data.getNode('customer.name').label, isinstance(data.getNode('customer'), BagNode)]
results['round_trip'] = shape(Bag(data.toXml()))

other = Bag(data.toXml())
other['customer.name'] = 'Bianchi'
results['diff_html'] = data.diffHtml(other)
results['tree'] = shape(Bag(dict(one=Bag(dict(kind='k', title='One')))).toTree('kind', caption='title'))

(folder / 'files').mkdir(exist_ok=True)
(folder / 'files' / 'first.txt').write_text('x')
listing = DirectoryResolver(str(folder / 'files'))()
results['directory'] = [(node.label, node.attr['file_name'], node.attr['file_ext']) for node in listing]
print(json.dumps(results, default=str))
'''


def _run(tmp_path, mode, program, *arguments):
    config = tmp_path / f'{mode}.xml'
    config.write_text(f'<GenRoBag><experimental><bag implementation="{mode}"/></experimental></GenRoBag>')
    env = dict(os.environ, GNR_INSTANCE_CONFIG=str(config),
               PYTHONPATH=os.pathsep.join([str(_GNRPY), os.environ.get('PYTHONPATH', '')]))
    result = subprocess.run([sys.executable, '-c', program, *arguments], env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture(scope='module')
def results(tmp_path_factory):
    folder = tmp_path_factory.mktemp('parity')
    (folder / 'document.xml').write_text(
        '<GenRoBag><n _T="L">3</n><d _T="D">2026-12-30</d>'
        '<t caption="Text">x &lt; y</t><b _T="BAG"><leaf _T="B">True</leaf></b></GenRoBag>')
    return {mode: _run(folder, mode, _PROGRAM, str(folder)) for mode in ('legacy', 'genro-bag')}


@pytest.mark.parametrize('name', [
    'mapping', 'kwargs', 'tuples', 'bag', 'xml_text', 'xml_path', 'xml_file', 'template', 'entities',
    'empty_bag', 'paths', 'lookup', 'round_trip', 'diff_html', 'tree', 'directory'])
def test_facade_matches_the_legacy_classes(results, name):
    assert results['genro-bag'][name] == results['legacy'][name]


def test_library_classes_keep_their_behavior_beside_the_facade(tmp_path):
    """Other code of the process uses genro_bag directly."""
    found = _run(tmp_path, 'genro-bag', """
import json
import gnr.core.gnrbag as facade
import genro_bag
native = genro_bag.Bag({'a': 1})
print(json.dumps([type(native).__module__.startswith('genro_bag'), hasattr(native, 'to_genropy_js'),
                  isinstance(native, facade.Bag), isinstance(facade.Bag(), genro_bag.Bag),
                  facade.Bag.__module__]))
""")
    assert found == [True, False, True, True, 'gnr.core.gnrbag']
