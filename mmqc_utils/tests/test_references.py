from pathlib import Path

import pytest

from mmqc_utils import normalize_reference, tei_raw_references


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("pp 481–509", "pp 481-509"),
        ("“Title” O’Rourke", '"Title" O\'Rourke'),
        ("lit­erature", "literature"),
        ("Smith &amp; Jones", "Smith & Jones"),
        ("ﬁbroblast", "fibroblast"),
        ("  Akira S,\n Maeda   K  ", "Akira S, Maeda K"),
    ],
)
def test_normalize_reference(raw: str, expected: str) -> None:
    assert normalize_reference(raw) == expected


FIXTURE = Path(__file__).parent / "fixtures" / "msb-02.listbibl.tei.xml"
"""msb-02 (10.1038/s44320-026-00243-4) through GROBID 0.8.2, from VerifiCite's
benchmark/output/msb-02/s44320-026-00243-4.grobid.tei.xml (sha256 8093f7cd...76c7),
cut down to TEI > text > back > div > listBibl."""


def test_tei_raw_references_on_recorded_grobid_output() -> None:
    refs = tei_raw_references(FIXTURE.read_bytes())
    assert len(refs) == 56  # GROBID splits one of the 55 printed entries in two
    assert refs[0] == (
        "American Cancer Society (2025) Cancer facts & figures 2025. American Cancer Society."
    )
    assert all(r == normalize_reference(r) for r in refs)


def test_tei_raw_references_reads_only_back_matter_entries_with_a_note() -> None:
    tei = """<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader><fileDesc><sourceDesc>
      <biblStruct><note type="raw_reference">the paper itself</note></biblStruct>
    </sourceDesc></fileDesc></teiHeader><text><back><div><listBibl>
      <biblStruct><analytic><title>no note</title></analytic></biblStruct>
      <biblStruct><note type="raw_reference">Smith J (2020) A <hi>title</hi> – x</note></biblStruct>
    </listBibl></div></back></text></TEI>"""
    assert tei_raw_references(tei) == ["Smith J (2020) A title - x"]
