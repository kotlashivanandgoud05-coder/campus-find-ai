"""Tests for image validation, text helpers and the intake agent."""
import io
from datetime import timedelta

import pytest
from PIL import Image

import config
import images
from agents import intake
from tests.conftest import make_image
from utils import clean_text, parse_time, tokens, utcnow


def test_valid_image_is_downscaled_and_reencoded_as_jpeg():
    out = images.process_upload(make_image("PNG", (3000, 2000)), "image/png")
    img = Image.open(io.BytesIO(out))
    assert img.format == "JPEG" and max(img.size) <= config.MAX_IMAGE_SIDE


def test_exif_metadata_is_stripped():
    src = Image.new("RGB", (50, 50), "red")
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMaker"
    buf = io.BytesIO()
    src.save(buf, "JPEG", exif=exif)
    out = images.process_upload(buf.getvalue(), "image/jpeg")
    assert not dict(Image.open(io.BytesIO(out)).getexif())


@pytest.mark.parametrize("data,ctype", [
    (b"not an image", "image/png"),            # garbage bytes
    (b"<?php echo 1; ?>", "image/jpeg"),       # script disguised as image
    (b"", "image/png"),                        # empty
])
def test_invalid_uploads_rejected(data, ctype):
    with pytest.raises(images.ImageError):
        images.process_upload(data, ctype)


def test_wrong_mime_and_oversize_rejected():
    with pytest.raises(images.ImageError):
        images.process_upload(make_image("PNG", (10, 10)), "application/pdf")
    with pytest.raises(images.ImageError):
        images.process_upload(b"\x00" * (config.MAX_UPLOAD_BYTES + 1), "image/png")


def test_image_path_blocks_traversal(tmp_path):
    assert images.image_path("../../etc/passwd") is None
    assert images.image_path("") is None
    name = images.save_image(images.process_upload(make_image(), "image/png"))
    assert images.image_path(name) is not None and images.load_image(name)


def test_clean_text_and_tokens():
    assert clean_text("  hi\x00\x07 there \n\n you ") == "hi there you"
    assert len(clean_text("x" * 5000, 50)) == 50
    assert tokens("Black iPhones") == {"black", "phone"}
    assert "a" in tokens("Block A", keep_short=True)


def test_parse_time_validation():
    day = (utcnow() - timedelta(days=10)).strftime("%Y-%m-%d")
    assert parse_time(f"{day}T09:00:00Z").hour == 9
    assert parse_time(f"{day}T09:00:00+05:30").hour == 3  # converted to UTC
    for bad in ("yesterday", "2999-01-01T00:00", "2001-01-01T00:00"):
        with pytest.raises(ValueError):
            parse_time(bad)


def test_intake_heuristic_extracts_category_color_brand():
    attrs = intake.extract_attributes("Black Samsung phone with a blue case")
    assert attrs["category"] == "phone" and attrs["color"] == "black" and attrs["brand"] == "samsung"
    assert intake.extract_attributes("mysterious gizmo")["category"] == "other"


def test_intake_merges_gemini_output_and_validates_category(monkeypatch):
    fake = {"category": "Id Card", "color": "Blue", "brand": "", "distinctive_marks": "torn lanyard", "summary": "ID"}
    monkeypatch.setattr(intake.llm, "generate_json", lambda *a, **k: fake)
    attrs = intake.extract_attributes("student card")
    assert attrs["category"] == "id_card" and attrs["color"] == "blue" and attrs["distinctive_marks"] == "torn lanyard"
    monkeypatch.setattr(intake.llm, "generate_json", lambda *a, **k: {"category": "spaceship"})
    assert intake.extract_attributes("student card")["category"] in intake.CATEGORIES


def test_compare_images_clamps_and_handles_failure(monkeypatch):
    monkeypatch.setattr(intake.llm, "generate_json", lambda *a, **k: {"similarity": 7})
    assert intake.compare_images(b"a", b"b") == 1.0
    monkeypatch.setattr(intake.llm, "generate_json", lambda *a, **k: None)
    assert intake.compare_images(b"a", b"b") is None
