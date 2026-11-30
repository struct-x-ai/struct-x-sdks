"""extract_file: POST /v1/extract/document. respx-mocked."""
from __future__ import annotations

import base64
import io
import json

import httpx
import pytest
import respx

from structx_sdk import AsyncStructX, RetryPolicy, StructX
from structx_sdk._exceptions import StructXError, TransportError

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"
SCHEMA = {"type": "object", "properties": {"total": {"type": "number"}}}
OK = {
    "id": "e1", "data": {"total": 12.5}, "confidence": 0.97, "field_confidences": [],
    "confidence_source": "model", "model_used": "fast", "latency_ms": 900,
    "tokens": {"input": 5600, "output": 120}, "credits_used": 4, "credits_remaining": 96,
}


def _sent(route) -> dict:
    return json.loads(route.calls.last.request.content)


@pytest.fixture
def retrying(api_key, base_url):
    """A client whose policy WOULD retry: extract_file must still send once."""
    c = StructX(api_key=api_key, base_url=base_url,
                retry=RetryPolicy(max_attempts=3, initial_backoff=0.0, max_backoff=0.0))
    yield c
    c.close()


@respx.mock
def test_sends_the_pdf_as_base64_with_the_options(client, base_url, tmp_path):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    f = tmp_path / "invoice.pdf"
    f.write_bytes(PDF)
    result = client.extract_file(f, schema=SCHEMA, model="balanced", max_credits=40,
                                 fields=["total"], options={"confidence_threshold": 0.8})
    body = _sent(route)
    assert body["document"] == {"type": "base64", "media_type": "application/pdf",
                                "data": base64.b64encode(PDF).decode()}
    assert body["schema"] == SCHEMA and body["model"] == "balanced" and body["max_credits"] == 40
    assert body["fields"] == ["total"] and body["options"] == {"confidence_threshold": 0.8}
    assert "template_slug" not in body and "tier" not in body
    assert result.data == {"total": 12.5} and result.confidence_source == "model"
    assert result.credits_used == 4 and result.id == "e1"


@respx.mock
@pytest.mark.parametrize("make", [
    lambda p: str(p), lambda p: p, lambda p: p.read_bytes(), lambda p: bytearray(p.read_bytes()),
    lambda p: io.BytesIO(p.read_bytes()),
])
def test_accepts_paths_bytes_and_file_objects(client, base_url, tmp_path, make):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    f = tmp_path / "doc.pdf"
    f.write_bytes(PDF)
    client.extract_file(make(f), template_slug="finance.invoice")
    assert base64.b64decode(_sent(route)["document"]["data"]) == PDF
    assert _sent(route)["template_slug"] == "finance.invoice"


def test_rejects_text_mode_files_empty_and_unknown_inputs(client, tmp_path):
    with pytest.raises(StructXError, match="binary file object"):
        client.extract_file(io.StringIO("not bytes"), schema=SCHEMA)
    with pytest.raises(StructXError, match="empty"):
        client.extract_file(b"", schema=SCHEMA)
    with pytest.raises(StructXError, match="takes a path"):
        client.extract_file(12345, schema=SCHEMA)


@respx.mock
def test_never_retried_on_5xx_or_transport_errors(retrying, base_url):
    route = respx.post(f"{base_url}/v1/extract/document").mock(
        return_value=httpx.Response(503, json={"error": "busy", "code": "document_provider_unavailable"}))
    with pytest.raises(StructXError):
        retrying.extract_file(PDF, schema=SCHEMA)
    assert route.call_count == 1

    route.side_effect = httpx.ReadTimeout("slow")
    with pytest.raises(TransportError):
        retrying.extract_file(PDF, schema=SCHEMA)
    assert route.call_count == 2           # one more call, not three


@respx.mock
def test_uses_a_document_sized_timeout(client, base_url, monkeypatch):
    seen = {}
    real = client._http.request

    def spy(*a, **kw):
        seen["timeout"] = kw.get("timeout")
        return real(*a, **kw)

    monkeypatch.setattr(client._http, "request", spy)
    respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    client.extract_file(PDF, schema=SCHEMA)
    assert seen["timeout"] == 180.0
    client.extract_file(PDF, schema=SCHEMA, timeout=30)
    assert seen["timeout"] == 30


@respx.mock
def test_text_extract_still_uses_the_client_default_timeout(client, base_url, monkeypatch):
    seen = {}
    real = client._http.request

    def spy(*a, **kw):
        seen["timeout"] = kw.get("timeout")
        return real(*a, **kw)

    monkeypatch.setattr(client._http, "request", spy)
    respx.post(f"{base_url}/v1/extract").mock(return_value=httpx.Response(200, json={**OK, "confidence_source": None}))
    client.extract("Total: 12.50", schema=SCHEMA)
    assert seen["timeout"] is httpx.USE_CLIENT_DEFAULT


@respx.mock
async def test_async_extract_file(api_key, base_url, tmp_path):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    f = tmp_path / "doc.pdf"
    f.write_bytes(PDF)
    async with AsyncStructX(api_key=api_key, base_url=base_url,
                            retry=RetryPolicy(max_attempts=3, initial_backoff=0.0, max_backoff=0.0)) as c:
        result = await c.extract_file(f, schema=SCHEMA, model="fast")
        assert result.confidence_source == "model"
        assert base64.b64decode(_sent(route)["document"]["data"]) == PDF
        route.mock(return_value=httpx.Response(502, json={"error": "bad", "code": "llm_output_invalid"}))
        with pytest.raises(StructXError):
            await c.extract_file(PDF, schema=SCHEMA)
        assert route.call_count == 2


# ── Images (PNG / JPEG): media type from the bytes, the API's image limits ──

def _png(width: int = 640, height: int = 480, size: int = 64) -> bytes:
    head = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big")
    return head + b"\x00" * max(0, size - len(head))


JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 32


@respx.mock
@pytest.mark.parametrize("data, expected", [
    (PDF, "application/pdf"),
    (_png(), "image/png"),
    (JPEG, "image/jpeg"),
    (b"not a known signature", "application/pdf"),     # sent as before; the API decides
    (b"   %PDF-1.7 junk before the header", "application/pdf"),
])
def test_media_type_is_read_from_the_bytes(client, base_url, data, expected):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    client.extract_file(data, schema=SCHEMA)
    doc = _sent(route)["document"]
    assert doc["media_type"] == expected
    assert base64.b64decode(doc["data"]) == data


@respx.mock
def test_pdf_request_body_is_unchanged(client, base_url):
    """No media_type given: a PDF's body is exactly what earlier releases sent."""
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    client.extract_file(PDF, template_slug="finance.invoice")
    body = _sent(route)
    assert body == {
        "document": {"type": "base64", "media_type": "application/pdf",
                     "data": base64.b64encode(PDF).decode()},
        "template_slug": "finance.invoice",
    }
    assert list(body) == ["document", "template_slug"]
    assert list(body["document"]) == ["type", "media_type", "data"]


@respx.mock
@pytest.mark.parametrize("name, data, expected", [
    ("receipt.png", _png(), "image/png"),
    ("receipt.jpg", JPEG, "image/jpeg"),
    ("receipt.jpeg", JPEG, "image/jpeg"),
    ("scan.png", PDF, "application/pdf"),     # the name is not used: the bytes decide
    ("photo.pdf", JPEG, "image/jpeg"),
])
def test_paths_and_file_objects_use_the_bytes_not_the_name(client, base_url, tmp_path, name, data, expected):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    f = tmp_path / name
    f.write_bytes(data)
    client.extract_file(f, schema=SCHEMA)
    assert _sent(route)["document"]["media_type"] == expected
    with open(f, "rb") as fh:
        client.extract_file(fh, schema=SCHEMA)
    assert _sent(route)["document"]["media_type"] == expected


@respx.mock
def test_an_explicit_media_type_is_sent_as_given(client, base_url):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    client.extract_file(_png(), schema=SCHEMA, media_type="application/pdf")
    assert _sent(route)["document"]["media_type"] == "application/pdf"
    client.extract_file(JPEG, schema=SCHEMA, media_type="image/jpeg")
    assert _sent(route)["document"]["media_type"] == "image/jpeg"


def test_images_over_7_mb_are_refused_before_upload(client):
    big_png = _png(size=7 * 1024 * 1024 + 1)
    big_jpeg = JPEG + b"\x00" * (7 * 1024 * 1024)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(url__regex=r".*/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
        with pytest.raises(StructXError, match="larger than 7 MB"):
            client.extract_file(big_png, schema=SCHEMA)
        with pytest.raises(StructXError, match="larger than 7 MB"):
            client.extract_file(big_jpeg, schema=SCHEMA)
        # An explicit image type gets the image limit too (the API applies it by the declared type).
        with pytest.raises(StructXError, match="larger than 7 MB"):
            client.extract_file(b"x" * (7 * 1024 * 1024 + 1), schema=SCHEMA, media_type=" Image/PNG ")
        assert not route.called


@respx.mock
def test_a_7_mb_image_and_a_larger_pdf_are_sent(client, base_url):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    client.extract_file(_png(size=7 * 1024 * 1024), schema=SCHEMA)
    assert _sent(route)["document"]["media_type"] == "image/png"
    client.extract_file(PDF + b"\x00" * (8 * 1024 * 1024), schema=SCHEMA)   # PDFs keep the plan limit
    assert _sent(route)["document"]["media_type"] == "application/pdf"
    assert route.call_count == 2


def test_png_wider_or_taller_than_8000_px_is_refused_before_upload(client):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(url__regex=r".*/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
        with pytest.raises(StructXError, match=r"8001 x 600 px.*8000 px per side"):
            client.extract_file(_png(8001, 600), schema=SCHEMA)
        with pytest.raises(StructXError, match="8000 px per side"):
            client.extract_file(_png(600, 9000), schema=SCHEMA)
        assert not route.called


@respx.mock
def test_png_at_8000_px_and_unreadable_headers_are_left_to_the_api(client, base_url):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    client.extract_file(_png(8000, 8000), schema=SCHEMA)
    no_ihdr = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dXXXX" + (9000).to_bytes(4, "big") * 2
    client.extract_file(no_ihdr, schema=SCHEMA)           # no IHDR where expected: the API decides
    assert route.call_count == 2


@respx.mock
async def test_async_extract_file_sends_images(api_key, base_url, tmp_path):
    route = respx.post(f"{base_url}/v1/extract/document").mock(return_value=httpx.Response(200, json=OK))
    f = tmp_path / "receipt.jpg"
    f.write_bytes(JPEG)
    async with AsyncStructX(api_key=api_key, base_url=base_url) as c:
        await c.extract_file(f, schema=SCHEMA)
        assert _sent(route)["document"]["media_type"] == "image/jpeg"
        await c.extract_file(_png(), schema=SCHEMA)
        assert _sent(route)["document"]["media_type"] == "image/png"
        with pytest.raises(StructXError, match="8000 px per side"):
            await c.extract_file(_png(8001, 10), schema=SCHEMA)
    assert route.call_count == 2
