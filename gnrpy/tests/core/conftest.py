"""Fixtures of the core tests."""

import pytest


@pytest.fixture(params=['genro-bag', 'legacy'])
def bag_config(tmp_path, request):
    config = tmp_path / 'instanceconfig.xml'
    config.write_text(
        f'<GenRoBag><experimental><bag implementation="{request.param}"/></experimental></GenRoBag>'
    )
    return config
