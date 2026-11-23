import pytest

from src.tools._shared import _parse_mgf as parse_network
from src.tools.step10_library_matching import _parse_mgf as parse_library
from src.tools.step12_molecular_networking import _parse_mgf_raw as parse_raw


@pytest.mark.parametrize("parser", [parse_library, parse_network, parse_raw])
@pytest.mark.parametrize("headers, expected", [
    ("FEATURE_ID=17\nSCANS=17", "17"),
    ("TITLE=descriptive text\nFEATURE_ID=17\nSCANS=99", "17"),
    ("FEATURE_ID=17\nTITLE=descriptive text", "17"),
    ("SCANS=23", "23"),
    ("SCANS=23\nTITLE=existing_identifier", "existing_identifier"),
])
def test_mzmine_feature_identity_is_preserved(tmp_path, parser, headers, expected):
    source = tmp_path / "query.mgf"
    source.write_text(f"BEGIN IONS\n{headers}\nPEPMASS=123.4567\n55.05 100\nEND IONS\n")
    spectra = parser(str(source))
    actual = spectra[0].feature_id if parser is parse_library else spectra[0]["feature_id"]
    assert actual == expected
