"""Worker auto selection prefers actual file sizes and preserves explicit choices."""
from pathlib import Path
import sys
import pytest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'_99_tools/_workers_comfyui'))
from client import resolve

@pytest.mark.parametrize('role,names,biggest',[
 ('DiT',['minimax_music3_dit_int8_convrot.safetensors','minimax_music3_dit_fp32.safetensors','minimax_music3_dit_bf16.safetensors'],'minimax_music3_dit_fp32.safetensors'),
 ('text encoder',['minimax_music3_text_encoder_pruned_bf16.safetensors','minimax_music3_text_encoder_bf16.safetensors','minimax_music3_text_encoder_fp8_e4m3fn.safetensors'],'minimax_music3_text_encoder_bf16.safetensors'),
 ('VAE',['minimax_music3_vae_low.safetensors','minimax_music3_dav.safetensors'],'minimax_music3_dav.safetensors'),
])
def test_auto_uses_ranked_music3_models(role,names,biggest):
    assert resolve(names+['some_other_model.safetensors'],None,role)==biggest
    assert resolve(list(reversed(names)),'auto',role)==biggest
    assert resolve(names,'auto',role,preferred=names[0],sizes={name:1000-i*100 for i,name in enumerate(names)})==names[0]
    assert resolve(names,names[0],role)==names[0]
    with pytest.raises(ValueError):resolve(names,'not-installed.safetensors',role)

def test_no_unrelated_family_fallback():
    with pytest.raises(ValueError,match='no MiniMax Music 3'):
        resolve(['other_music_model.safetensors','minimax_music2_dit_fp32.safetensors'],'auto','DiT')


def test_fast_selects_smallest_available_known_checkpoint():
    names=['minimax_music3_dit_fp32.safetensors','minimax_music3_dit_int8_convrot.safetensors']
    assert resolve(names,'auto-smallest','DiT')==names[1]
    assert resolve(names,'auto-smallest','DiT',sizes={names[0]:4,names[1]:8})==names[0]
    assert resolve(names,'auto','DiT',sizes={names[0]:4,names[1]:8})==names[1]
    assert resolve(names,'auto-smallest','DiT',rows=[{'filename':names[0],'size_gb':5},{'filename':names[1],'size_gb':10}])==names[0]
    assert resolve(names+['minimax_music3_dit_unknown.safetensors'],'auto-smallest','DiT')==names[1]
