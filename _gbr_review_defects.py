"""Source-time defect assessment validation for Studio review clients."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


class Marker(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:str=Field(pattern=r'^[0-9a-f]{32}$')
    seconds:float=Field(ge=0,allow_inf_nan=False)
    category:Literal['glitch','inconsistency','invented_lyrics','breakdown']


class Assessment(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:StrictInt=Field(ge=0)
    completed:StrictBool
    markers:list[Marker]=Field(max_length=500)


def validated_markers(assessment, duration):
    markers=[marker.model_dump() for marker in sorted(assessment.markers,key=lambda marker:marker.seconds)]
    if len({marker['id'] for marker in markers})!=len(markers) or any(marker['seconds']>duration+.001 for marker in markers):
        raise ValueError('Markers must be unique and fall inside the recording')
    return markers
