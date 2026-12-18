import copy
import pytest
from app.packs import PackError, load_pack, validate_pack
def valid():
    p=copy.deepcopy(load_pack("real_estate"))
    p["compliance_keywords"]=["legal","court","refund","fraud","police"]
    return p
def test_valid_pack_passes(): assert validate_pack(valid())["key"]=="real_estate"
@pytest.mark.parametrize("mut",[
 lambda p:p.pop("name"),
 lambda p:p.update(version="1.0"),
 lambda p:p["departments"][0]["agents"].append(dict(p["departments"][0]["agents"][0])),
 lambda p:p["workflows"][0].update(steps=["unknown_step_xyz"]),
 lambda p:p["workflows"][0].update(approval_steps=["send"]),
 lambda p:p.update(kpis=["unknown_kpi_xyz"]),
 lambda p:p.update(templates=[{"text":"Hello {{ }}"}]),
 lambda p:p.update(compliance_keywords=["legal"]),
])
def test_broken_pack_raises_with_key(mut):
    p=valid()
    mut(p)
    with pytest.raises(PackError) as e:
        validate_pack(p)
    assert "real_estate" in str(e.value) or "missing" in str(e.value)
