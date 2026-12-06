"""Manuals stored as one `.manuel.zip` (pdfbundle): their sections are documents like the plain PDFs."""

from pathlib import Path

import pytest
from pdfbundle import pack

from garage import vehicles

EN = b"%PDF-1.4 section EC" + b" text" * 500
FR = b"%PDF-1.4 section EC (FR)" + b" texte" * 500


@pytest.fixture
def bundled(garage) -> Path:
    veh = garage / "HDJ100"
    src = veh.parent / "src"
    src.mkdir()
    (src / "EC.pdf").write_bytes(EN)
    (src / "GI.pdf").write_bytes(b"%PDF-1.4 GI")
    (src / "EC (FR).pdf").write_bytes(FR)
    pack([src / "GI.pdf", src / "EC.pdf"], veh / "02_Engine" / "Note E11.manuel.zip", title="Note E11")
    pack([src / "EC (FR).pdf"], veh / "_traductions_FR" / "02_Engine" / "Note E11 (FR).manuel.zip", title="Note")
    return veh


def test_sections_are_listed_as_documents(bundled):
    docs = vehicles.all_documents(bundled)
    assert "02_Engine/Note E11.manuel.zip/EC.pdf" in docs
    assert "02_Engine/Note E11.manuel.zip/GI.pdf" in docs
    assert "02_Engine/Note E11.manuel.zip" not in docs


def test_a_section_is_served_from_the_archive(client, bundled):
    res = client.get("/v/HDJ100/pdf", params={"path": "02_Engine/Note E11.manuel.zip/EC.pdf"})
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.content == EN


@pytest.mark.parametrize(
    "path",
    [
        "02_Engine/Note E11.manuel.zip/manifest.json",
        "02_Engine/Note E11.manuel.zip/missing.pdf",
        "02_Engine/Note E11.manuel.zip/../../../x.pdf",
        "../HDJ100/02_Engine/Note E11.manuel.zip/EC.pdf/../EC.pdf",
        "02_Engine/Nope.manuel.zip/EC.pdf",
    ],
)
def test_only_listed_sections_are_served(client, bundled, path):
    assert client.get("/v/HDJ100/pdf", params={"path": path}).status_code == 404


def test_a_damaged_archive_is_not_an_error_page(client, bundled):
    (bundled / "02_Engine" / "Broken.manuel.zip").write_bytes(b"not a zip")
    assert "02_Engine/Broken.manuel.zip" not in " ".join(vehicles.all_documents(bundled))
    assert client.get("/v/HDJ100/pdf", params={"path": "02_Engine/Broken.manuel.zip/EC.pdf"}).status_code == 404
    assert client.get("/v/HDJ100/browse").status_code == 200


def test_the_archive_itself_is_not_served(client, bundled):
    assert client.get("/v/HDJ100/file", params={"path": "02_Engine/Note E11.manuel.zip"}).status_code == 415


def test_browse_pairs_sections_and_opens_them_side_by_side(client, bundled):
    html = client.get("/v/HDJ100/browse").text
    assert "Note%20E11.manuel.zip%2FEC.pdf" in html
    duo = client.get(
        "/v/HDJ100/duo",
        params={
            "en": "02_Engine/Note E11.manuel.zip/EC.pdf",
            "fr": "_traductions_FR/02_Engine/Note E11 (FR).manuel.zip/EC (FR).pdf",
        },
    ).text
    assert "indisponible" not in duo
