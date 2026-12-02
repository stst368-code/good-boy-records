import pytest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from _gbr_generation.experiments import choices


@pytest.mark.parametrize('field,value,expected',[
    ('sampler_cfg','1.7',[1.7]),('sampler_cfg','1.6,1.7',[1.6,1.7]),
    ('sampler_cfg','1.5-1.8',[1.5,1.6,1.7,1.8]),
    ('sampler_steps','30-50,5',[30,35,40,45,50]),
    ('sampler_steps','50-30,-5',[50,45,40,35,30]),
    ('sampler_seed','18446744073709551612-18446744073709551615',
        ['18446744073709551612','18446744073709551613','18446744073709551614','18446744073709551615']),
])
def test_plain_value_list_and_inclusive_ranges(field,value,expected):
    assert choices(field,value)==expected


@pytest.mark.parametrize('value',['30-50,0','30-50,-5','1-100000','30-50,no'])
def test_invalid_or_excessive_ranges_cannot_queue(value):
    with pytest.raises(ValueError):choices('sampler_steps',value)
