# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Validation-Error Handler and JSON Boundary Middleware Tests
"""Unit tests for safe 422 serialisation and JSON lone-surrogate boundary refusal.

FastAPI's default handler echoes the offending value in the error detail;
``json.dumps(..., allow_nan=False)`` then crashed on a NaN/Infinity echo, and
UTF-8 encoding crashed on a lone surrogate echo, so the 422 surfaced as a 500.
In addition, unconstrained ``str`` and ``dict[str, Any]`` fields bypassed UTF-8
checking in Pydantic v2 altogether unless refused at the ASGI request boundary.

These tests pin every branch of :func:`json_safe`,
:func:`validation_error_response`, :func:`lone_surrogate_validation_errors`, and
:class:`JsonUnicodeBoundaryMiddleware` — including receive-replay handover to
the underlying ASGI ``receive`` callable so ``StreamingResponse`` and
``Request.is_disconnected()`` still observe ``http.disconnect``.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, field_validator
from starlette.requests import ClientDisconnect
from starlette.types import Message, Receive, Scope, Send

from fluctara.middleware.input_validator import MAX_BODY_BYTES
from fluctara.middleware.validation_errors import (
    CYCLE_MARKER,
    LONE_SURROGATE_MESSAGE,
    MAX_DEPTH_MARKER,
    MAX_ECHO_DEPTH,
    MAX_ECHO_NODES,
    MAX_NODES_MARKER,
    JsonUnicodeBoundaryMiddleware,
    json_safe,
    lone_surrogate_validation_errors,
    validation_error_response,
)
from tests.json_depth_support import (
    BYTES_PER_REFUSED_LEVEL,
    DECODED_DEPTHS,
    DECODER_LIMIT,
    REFUSED_DEPTHS,
    assert_parse_refusal,
)

NAN = float("nan")
INF = float("inf")
LONE = chr(0xD800)
REPLACEMENT = chr(0xFFFD)
JSON_LONE_ESCAPE = chr(92) + "ud800"
JSON_UPPER_LONE_ESCAPE = chr(92) + "uDFFF"
JSON_PAIR_ESCAPE = chr(92) + "ud83d" + chr(92) + "ude00"


class Bounded(BaseModel):
    """Module-level so the route's stringified annotation resolves."""

    rr_ms: float = Field(..., ge=200.0, le=2500.0)


class Named(BaseModel):
    """Module-level so the route's stringified annotation resolves."""

    name: str = Field(..., max_length=8)


class UnconstrainedPayload(BaseModel):
    """Unconstrained string and mapping fields exercising the boundary middleware."""

    email: str
    meta: dict[str, Any] = Field(default_factory=dict)


class CheckedCode(BaseModel):
    """Module-level model with a custom validator raising ValueError."""

    code: str

    @field_validator("code")
    @classmethod
    def _reject_bad(cls, value: str) -> str:
        """Refuse the sentinel value to generate a ValueError ctx entry."""
        if value == "bad":
            raise ValueError("refused sentinel")
        return value


class TestJsonSafe:
    """Verify recursive sanitisation of non-finite floats and lone surrogates."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(NAN, "nan"), (INF, "inf"), (float("-inf"), "-inf")],
    )
    def test_non_finite_floats_become_strings(self, value: float, expected: str) -> None:
        """Convert NaN and positive/negative infinity into JSON-safe strings."""
        assert json_safe(value) == expected

    def test_finite_float_and_scalars_pass_through(self) -> None:
        """Leave finite floats, strings, ints, booleans, and None unchanged."""
        assert json_safe(2.5) == 2.5
        assert json_safe("x") == "x"
        assert json_safe(7) == 7
        assert json_safe(None) is None
        assert json_safe(True) is True

    def test_containers_are_walked(self) -> None:
        """Sanitise nested dicts, lists, and tuples recursively."""
        value = {"a": [1.0, NAN, {"b": INF}], "c": (NAN, "keep")}
        assert json_safe(value) == {"a": [1.0, "nan", {"b": "inf"}], "c": ["nan", "keep"]}

    def test_lone_surrogates_in_strings_and_keys_become_replacement_characters(self) -> None:
        """Replace unpaired surrogates in both dictionary keys and string values."""
        value = {f"key{LONE}": [f"a{LONE}b", (chr(0xDFFF),)], "plain": "caf\u00e9"}
        assert json_safe(value) == {
            f"key{REPLACEMENT}": [f"a{REPLACEMENT}b", [REPLACEMENT]],
            "plain": "caf\u00e9",
        }
        json.dumps(json_safe(value), ensure_ascii=False).encode("utf-8")

    def test_characters_outside_the_basic_plane_are_kept(self) -> None:
        """Preserve valid non-BMP scalar characters such as emoji."""
        emoji = chr(0x1F600)
        assert json_safe(f"ok {emoji}") == f"ok {emoji}"

    def test_depth_bounds_truncate_without_recursion_error(self) -> None:
        """Truncate containers beyond max_depth iteratively, including depth 5000."""
        exact_dict: Any = 1
        for _ in range(MAX_ECHO_DEPTH):
            exact_dict = {"a": exact_dict}
        assert json_safe(exact_dict) == exact_dict

        deep_dict: Any = 1
        for _ in range(5000):
            deep_dict = {"a": deep_dict}
        safe_dict = json_safe(deep_dict)
        cursor: Any = safe_dict
        for _ in range(MAX_ECHO_DEPTH):
            assert isinstance(cursor, dict)
            cursor = cursor["a"]
        assert cursor == MAX_DEPTH_MARKER

        deep_list: Any = 1
        for _ in range(5000):
            deep_list = [deep_list]
        safe_list = json_safe(deep_list)
        list_cursor: Any = safe_list
        for _ in range(MAX_ECHO_DEPTH):
            assert isinstance(list_cursor, list)
            list_cursor = list_cursor[0]
        assert list_cursor == MAX_DEPTH_MARKER

        assert json_safe({"a": 1}, max_depth=0) == MAX_DEPTH_MARKER
        assert json_safe([1], max_depth=0) == MAX_DEPTH_MARKER
        assert json_safe(42, max_depth=0) == 42
        with pytest.raises(ValueError, match="non-negative"):
            json_safe({}, max_depth=-1)

    def test_cycles_shared_siblings_bytes_sets_and_non_scalar_keys(self) -> None:
        """Stop on circular containers while preserving shared DAG siblings and sanitising keys."""
        shared = {"k": 1}
        assert json_safe([shared, shared]) == [{"k": 1}, {"k": 1}]

        cyclic_dict: dict[str, Any] = {}
        cyclic_dict["self"] = cyclic_dict
        assert json_safe(cyclic_dict) == {"self": CYCLE_MARKER}

        cyclic_list: list[Any] = []
        cyclic_list.append(cyclic_list)
        assert json_safe(cyclic_list) == [CYCLE_MARKER]

        class _Marker:
            """Custom object preserved by json_safe and stringified when used as a key."""

            def __str__(self) -> str:
                """Return a string containing a lone surrogate for key-sanitisation coverage."""
                return f"key-{LONE}"

        marker = _Marker()
        payload = {
            b"\xff\xfe": bytearray(b"\xff"),
            ("a", 1): memoryview(b"ok"),
            marker: marker,
            "tags": frozenset({"only"}),
        }
        result = json_safe(payload)
        assert result[f"{REPLACEMENT}{REPLACEMENT}"] == REPLACEMENT
        assert result["('a', 1)"] == "ok"
        assert result[f"key-{REPLACEMENT}"] is marker
        assert result["tags"] == ["only"]


class TestHandlerEndToEnd:
    """Verify the 422 exception handler on bounded float and string models."""

    @pytest.fixture(scope="class")
    @classmethod
    def client(cls) -> TestClient:
        """Build a minimal FastAPI app with the custom 422 exception handler.

        A class method, because a class-scoped fixture runs once per class and pytest
        deprecates class-scoped fixtures defined as instance methods.
        """
        app = FastAPI()
        app.add_exception_handler(RequestValidationError, validation_error_response)

        @app.post("/echo")
        def echo(req: Bounded) -> dict[str, float]:
            return {"rr_ms": req.rr_ms}

        @app.post("/named")
        def named(req: Named) -> dict[str, str]:
            return {"name": req.name}

        return TestClient(app, raise_server_exceptions=False)

    def test_nan_against_bounded_field_is_422_not_500(self, client: TestClient) -> None:
        """Answer 422 with stringified NaN when a bounded float rejects NaN."""
        response = client.post(
            "/echo",
            content=json.dumps({"rr_ms": NAN}, allow_nan=True).encode(),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail[0]["input"] == "nan"

    def test_infinity_echo_is_stringified(self, client: TestClient) -> None:
        """Answer 422 with stringified Infinity when a bounded float rejects it."""
        response = client.post(
            "/echo",
            content=json.dumps({"rr_ms": INF}, allow_nan=True).encode(),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["input"] == "inf"

    def test_ordinary_validation_error_shape_unchanged(self, client: TestClient) -> None:
        """Preserve FastAPI's standard 422 error structure for finite inputs."""
        response = client.post("/echo", json={"rr_ms": 10.0})
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail[0]["type"] == "greater_than_equal"
        assert detail[0]["loc"] == ["body", "rr_ms"]
        assert detail[0]["input"] == 10.0

    def test_valid_request_untouched(self, client: TestClient) -> None:
        """Pass valid finite payloads straight through to the route."""
        response = client.post("/echo", json={"rr_ms": 800.0})
        assert response.status_code == 200
        assert math.isclose(response.json()["rr_ms"], 800.0)

    def test_lone_surrogate_echo_is_422_not_500(self, client: TestClient) -> None:
        """Sanitise lone surrogates echoed by Pydantic on max_length fields."""
        body = '{"name": "ab' + JSON_LONE_ESCAPE + '"}'
        response = client.post(
            "/named",
            content=body.encode("ascii"),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        response.content.decode("utf-8")
        detail = response.json()["detail"]
        assert detail[0]["loc"] == ["body", "name"]
        assert detail[0]["input"] == f"ab{REPLACEMENT}"

    def test_lone_surrogate_in_an_echoed_key_is_422_not_500(self, client: TestClient) -> None:
        """Sanitise lone surrogates inside echoed dictionary keys on missing-field 422s."""
        lone_key = '{"x' + JSON_LONE_ESCAPE + '": 1}'
        missing = client.post(
            "/named",
            content=lone_key.encode("ascii"),
            headers={"content-type": "application/json"},
        )
        assert missing.status_code == 422
        assert missing.json()["detail"][0]["input"] == {f"x{REPLACEMENT}": 1}

    @pytest.mark.parametrize("depth", DECODED_DEPTHS)
    def test_a_deep_body_the_decoder_takes_is_a_bounded_422(
        self, client: TestClient, depth: int
    ) -> None:
        """A decoded deep object is a 422 whose echo is cut at ``MAX_ECHO_DEPTH``, not a 500."""
        deep_body = ('{"name":' + '{"a":' * depth + "1" + "}" * depth + "}").encode("ascii")
        deep_res = client.post(
            "/named",
            content=deep_body,
            headers={"content-type": "application/json"},
        )
        assert deep_res.status_code == 422
        deep_detail = deep_res.json()["detail"]
        assert deep_detail[0]["loc"] == ["body", "name"]
        assert MAX_DEPTH_MARKER in json.dumps(deep_detail[0]["input"])

    @pytest.mark.parametrize("depth", REFUSED_DEPTHS)
    def test_a_body_deeper_than_the_decoder_takes_is_a_fixed_400(
        self, client: TestClient, depth: int
    ) -> None:
        """A body beyond this interpreter's ``json`` decoder gets FastAPI's fixed 400, not a 500."""
        deep_body = ('{"name":' + '{"a":' * depth + "1" + "}" * depth + "}").encode("ascii")
        assert_parse_refusal(
            client.post("/named", content=deep_body, headers={"content-type": "application/json"})
        )

    def test_the_decoder_depth_premise_holds_on_this_interpreter(self) -> None:
        """This interpreter's decoder takes every ``DECODED_DEPTHS`` and refuses every other.

        The refused depth must also fit every refused test body under the request ceiling,
        or the size check, not the decoder, would answer.
        """
        for depth in DECODED_DEPTHS:
            json.loads("[" * depth + "]" * depth)
        for depth in REFUSED_DEPTHS:
            with pytest.raises(RecursionError):
                json.loads("[" * depth + "]" * depth)
            assert depth * BYTES_PER_REFUSED_LEVEL < MAX_BODY_BYTES, (
                f"decoder limit {DECODER_LIMIT}: a refused body of depth {depth} "
                f"would exceed the {MAX_BODY_BYTES}-byte request ceiling"
            )

    def test_wide_and_non_utf8_bodies_are_422_not_500(self, client: TestClient) -> None:
        """Return bounded 422 JSON for huge arrays and non-UTF-8 bytes."""
        wide_body = json.dumps({"extra": list(range(MAX_ECHO_NODES + 50))}).encode("ascii")
        wide_res = client.post(
            "/named",
            content=wide_body,
            headers={"content-type": "application/json"},
        )
        assert wide_res.status_code == 422
        assert wide_res.json()["detail"][0]["input"] == MAX_NODES_MARKER

        binary_res = client.post(
            "/named",
            content=b"\xff\xfe\x80",
            headers={"content-type": "text/plain"},
        )
        assert binary_res.status_code == 422
        binary_res.content.decode("utf-8")
        assert binary_res.json()["detail"][0]["input"] == REPLACEMENT * 3

    async def test_handler_bounds_nodes_and_encodes_non_json_leaves_and_raw_entries(self) -> None:
        """Cover node limits, non-Mapping errors, validator ValueError, and unencodable leaves."""

        class _SlotOnly:
            """Object without __dict__ so jsonable_encoder raises ValueError."""

            __slots__ = ()

        class _CyclicObject:
            """Object with a self-referential __dict__ so jsonable_encoder raises RecursionError."""

            def __init__(self) -> None:
                """Create a direct attribute cycle."""
                self.self_ref = self

        # Build a branching tree whose root and sublists individually fit within
        # visited + len(node) <= MAX_ECHO_NODES, so total visited nodes cross
        # MAX_ECHO_NODES while popping trailing sibling leaves.
        branch_payload: list[Any] = [[i] for i in range(MAX_ECHO_NODES // 2 - 1)] + [0, 1]
        wide_dict: dict[str, int] = {f"k{i}": i for i in range(MAX_ECHO_NODES)}
        exact_list: list[int] = list(range(MAX_ECHO_NODES - 1))
        deep_loc = ("body", *("a",) * (MAX_ECHO_NODES + 20))

        raw_errors: list[Any] = [
            "non-mapping-entry",
            {
                "type": "value_error",
                "loc": deep_loc,
                "msg": "custom",
                "input": {
                    "dec_nan": Decimal("NaN"),
                    "uid": UUID("12345678-1234-5678-1234-567812345678"),
                    "slot": _SlotOnly(),
                    "cyclic_obj": _CyclicObject(),
                    "err": ValueError("custom"),
                },
            },
            {"type": "branch", "loc": ("body",), "msg": "branch", "input": branch_payload},
            {"type": "wide_dict", "loc": ("body",), "msg": "dict", "input": wide_dict},
            {"type": "exact", "loc": ("body",), "msg": "exact", "input": exact_list},
        ]
        scope: Scope = {
            "type": "http",
            "method": "POST",
            "path": "/x",
            "headers": [],
            "query_string": b"",
        }
        response = await validation_error_response(
            Request(scope), RequestValidationError(raw_errors)
        )
        assert response.status_code == 422
        payload = json.loads(bytes(response.body).decode("utf-8"))["detail"]
        assert payload[0] == "non-mapping-entry"
        assert len(payload[1]["loc"]) == len(deep_loc)
        assert payload[1]["input"] == {
            "dec_nan": "nan",
            "uid": "12345678-1234-5678-1234-567812345678",
            "slot": "<_SlotOnly>",
            "cyclic_obj": MAX_DEPTH_MARKER,
            "err": {},
        }
        assert payload[2]["input"] == MAX_NODES_MARKER
        assert payload[3]["input"] == MAX_NODES_MARKER
        assert payload[4]["input"] == exact_list

        # End-to-end custom field_validator raising ValueError still yields 422 cleanly.
        app = FastAPI()
        app.add_exception_handler(RequestValidationError, validation_error_response)

        @app.post("/checked")
        def checked(req: CheckedCode) -> dict[str, str]:
            """Echo validated code."""
            return {"code": req.code}

        val_client = TestClient(app, raise_server_exceptions=False)
        val_res = val_client.post("/checked", json={"code": "bad"})
        assert val_res.status_code == 422
        assert val_res.json()["detail"][0]["type"] == "value_error"


class TestLoneSurrogateValidationErrors:
    """Verify byte-level linear scan and JSON structural surrogate inspection."""

    def test_empty_and_clean_bodies_skip_or_pass_cleanly(self) -> None:
        """Return no errors for empty bytes, plain ASCII, BMP UTF-8, Hangul, and emoji pairs."""
        assert lone_surrogate_validation_errors(b"") == []
        assert lone_surrogate_validation_errors(b'{"email": "ada@example.com", "n": 3}') == []
        # U+D55C (Hangul syllable HAN) encodes to 0xED 0x95 0x9C in UTF-8: exercises the
        # 0xED byte-scan trigger followed by a clean JSON parse with zero lone surrogates.
        assert lone_surrogate_validation_errors('{"word": "\ud55c\uae00"}'.encode()) == []
        pair_body = ('{"emoji": "' + JSON_PAIR_ESCAPE + '"}').encode("ascii")
        assert lone_surrogate_validation_errors(pair_body) == []

    def test_malformed_json_yields_no_surrogate_error_so_fastapi_handles_it(self) -> None:
        """Defer broken JSON syntax to FastAPI's json_invalid handler."""
        broken = ('{"email": "' + JSON_LONE_ESCAPE).encode("ascii")
        assert lone_surrogate_validation_errors(broken) == []

    def test_detects_values_arrays_duplicate_keys_wtf8_and_utf16_payloads(self) -> None:
        """Catch lone surrogates in values, arrays, shadowed duplicate keys, WTF-8, and UTF-16."""
        raw = (
            '{"a": ["ok", "v'
            + JSON_UPPER_LONE_ESCAPE
            + '"], "dup'
            + JSON_LONE_ESCAPE
            + '": 1, "dup": "first'
            + JSON_LONE_ESCAPE
            + '", "dup": "second"}'
        ).encode("ascii")
        errors = lone_surrogate_validation_errors(raw)
        assert [err["loc"] for err in errors] == [
            ("body", "a", 1),
            ("body", f"dup{LONE}"),
            ("body", "dup"),
        ]
        assert all(err["type"] == "string_unicode" for err in errors)
        assert all(err["msg"] == LONE_SURROGATE_MESSAGE for err in errors)

        # Raw WTF-8 / CESU-8 3-byte surrogate (0xED 0xA0 0x80) decoded by json.loads:
        wtf8_body = b'{"raw": "x\xed\xa0\x80y"}'
        wtf8_errors = lone_surrogate_validation_errors(wtf8_body)
        assert len(wtf8_errors) == 1
        assert wtf8_errors[0]["loc"] == ("body", "raw")

        # UTF-16LE encoded JSON body containing an escaped lone surrogate:
        utf16_body = ('{"u16": "z' + JSON_LONE_ESCAPE + '"}').encode("utf-16-le")
        utf16_errors = lone_surrogate_validation_errors(utf16_body)
        assert len(utf16_errors) == 1
        assert utf16_errors[0]["loc"] == ("body", "u16")

        # Truncated UTF-16LE bytes defer to downstream JSON decoding:
        assert lone_surrogate_validation_errors(b"\x00\xd8\x00") == []


class TestJsonUnicodeBoundaryMiddleware:
    """Verify ASGI boundary enforcement, ceilings, exclusions, and receive handover."""

    def test_vendor_json_exempt_methods_raw_routes_and_content_length_guards(self) -> None:
        """Check +json media types, non-JSON passthrough, raw exclusions, and Content-Length."""
        app = FastAPI()
        app.add_exception_handler(RequestValidationError, validation_error_response)
        app.add_middleware(
            JsonUnicodeBoundaryMiddleware,
            max_body_bytes=128,
            raw_body_routes={("POST", "/raw-webhook")},
        )

        @app.get("/items")
        def get_items() -> dict[str, bool]:
            return {"ok": True}

        @app.post("/submit")
        def submit(payload: UnconstrainedPayload) -> dict[str, Any]:
            return {"email": payload.email, "meta": payload.meta}

        @app.post("/raw-webhook")
        async def raw_webhook(request: Request) -> dict[str, int]:
            raw = await request.body()
            return {"len": len(raw)}

        @app.post("/plain")
        async def plain_text(request: Request) -> dict[str, str]:
            raw = await request.body()
            return {"text": raw.decode("utf-8")}

        client = TestClient(app, raise_server_exceptions=False)

        # GET bypasses body inspection even if a client sends a JSON Content-Type header.
        assert client.get("/items", headers={"content-type": "application/json"}).status_code == 200

        # Non-JSON and missing Content-Type pass straight through.
        assert client.post(
            "/plain", content=b"hello", headers={"content-type": "text/plain"}
        ).json() == {"text": "hello"}
        assert client.post("/plain", content=b"bare").json() == {"text": "bare"}

        # Structured +json media type is inspected and refused on lone surrogates.
        vendor_bad = ('{"email": "a' + JSON_LONE_ESCAPE + '@b.com"}').encode("ascii")
        vendor_res = client.post(
            "/submit",
            content=vendor_bad,
            headers={"content-type": "application/problem+json; charset=utf-8"},
        )
        assert vendor_res.status_code == 422
        assert vendor_res.json()["detail"][0]["loc"] == ["body", "email"]

        # Clean JSON passes through replay_receive into Pydantic model binding.
        clean_res = client.post(
            "/submit",
            json={"email": "clean@example.com", "meta": {"k": "v"}},
        )
        assert clean_res.status_code == 200
        assert clean_res.json() == {"email": "clean@example.com", "meta": {"k": "v"}}

        # Raw-body route receives exact bytes untouched even with a lone surrogate escape.
        raw_res = client.post(
            "/raw-webhook",
            content=vendor_bad,
            headers={"content-type": "application/json"},
        )
        assert raw_res.status_code == 200
        assert raw_res.json() == {"len": len(vendor_bad)}

        # Declared Content-Length > max_body_bytes answers 413 immediately.
        too_big = b'{"email": "' + (b"a" * 200) + b'@example.com"}'
        assert (
            client.post(
                "/submit",
                content=too_big,
                headers={"content-type": "application/json"},
            ).status_code
            == 413
        )

    async def test_asgi_non_http_and_invalid_or_chunked_content_length_edges(self) -> None:
        """Exercise non-HTTP passthrough, malformed/negative Content-Length, and chunk ceilings."""
        seen_scopes: list[str] = []

        async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
            seen_scopes.append(scope["type"])
            if scope["type"] == "http":
                msg = await receive()
                body = msg.get("body", b"")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send(
                    {
                        "type": "http.response.body",
                        "body": json.dumps({"size": len(body)}).encode("utf-8"),
                    }
                )

        mw = JsonUnicodeBoundaryMiddleware(downstream, max_body_bytes=16)

        # 1. Non-HTTP scope (e.g. websocket) passes straight through untouched.
        async def noop_receive() -> Message:
            return {"type": "websocket.connect"}

        async def noop_send(message: Message) -> None:
            pass

        await mw({"type": "websocket", "path": "/ws"}, noop_receive, noop_send)
        assert seen_scopes == ["websocket"]

        async def run_http(
            headers: list[tuple[bytes, bytes]], messages: list[Message]
        ) -> tuple[int, dict[str, Any]]:
            queue = list(messages)
            sent: list[Message] = []

            async def recv() -> Message:
                return queue.pop(0)

            async def snd(msg: Message) -> None:
                sent.append(msg)

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "DELETE",
                "scheme": "http",
                "path": "/resource",
                "raw_path": b"/resource",
                "query_string": b"",
                "headers": headers,
            }
            await mw(scope, recv, snd)
            status = int(sent[0]["status"])
            payload = json.loads(b"".join(m.get("body", b"") for m in sent[1:]))
            return status, payload

        # 2. Non-numeric Content-Length -> 400.
        status_nan, body_nan = await run_http(
            [(b"content-type", b"application/json"), (b"content-length", b"not-an-int")],
            [{"type": "http.request", "body": b"{}", "more_body": False}],
        )
        assert (status_nan, body_nan) == (400, {"detail": "Invalid Content-Length header"})

        # 3. Negative Content-Length -> 400.
        status_neg, body_neg = await run_http(
            [(b"content-type", b"application/json"), (b"content-length", b"-5")],
            [{"type": "http.request", "body": b"{}", "more_body": False}],
        )
        assert (status_neg, body_neg) == (400, {"detail": "Invalid Content-Length header"})

        # 4. Chunked upload (no Content-Length) exceeding max_body_bytes -> 413 mid-stream.
        status_chunk_over, body_chunk_over = await run_http(
            [(b"content-type", b"application/json")],
            [
                {"type": "http.request", "body": b'{"a":"0123', "more_body": True},
                {"type": "http.request", "body": b'456789abcdef"}', "more_body": False},
            ],
        )
        assert (status_chunk_over, body_chunk_over) == (413, {"detail": "Request body too large"})

        # 5. Multi-chunk upload within limit with trailing empty chunk replays full joined body.
        status_multi, body_multi = await run_http(
            [(b"content-type", b"application/json")],
            [
                {"type": "http.request", "body": b'{"ok":', "more_body": True},
                {"type": "http.request", "body": b"true}", "more_body": True},
                {"type": "http.request", "body": b"", "more_body": False},
            ],
        )
        assert (status_multi, body_multi) == (200, {"size": 11})

    async def test_streaming_response_and_is_disconnected_observe_http_disconnect(self) -> None:
        """Prove replay_receive hands over to real receive so StreamingResponse sees disconnects."""
        app = FastAPI()
        app.add_middleware(JsonUnicodeBoundaryMiddleware)

        first_chunk_sent = asyncio.Event()
        stream_cancelled = asyncio.Event()
        disconnect_checks: list[bool] = []

        @app.post("/stream")
        async def stream_endpoint(request: Request) -> StreamingResponse:
            payload = await request.json()
            assert payload == {"prompt": "steady"}

            async def generate() -> AsyncIterator[bytes]:
                try:
                    yield b"chunk-1\n"
                    first_chunk_sent.set()
                    while True:
                        await asyncio.sleep(0.01)
                        yield b"tick\n"
                finally:
                    stream_cancelled.set()

            return StreamingResponse(generate(), media_type="text/plain")

        @app.post("/check-disconnect")
        async def check_disconnect(request: Request) -> dict[str, bool]:
            payload = await request.json()
            assert payload == {"watch": True}
            disconnected = await request.is_disconnected()
            disconnect_checks.append(disconnected)
            return {"disconnected": disconnected}

        @app.post("/mid-body-disconnect")
        async def mid_body_disconnect(request: Request) -> dict[str, str]:
            try:
                await request.body()
            except ClientDisconnect:
                return {"state": "client_disconnected"}
            return {"state": "unexpected"}

        # Case A: StreamingResponse cancels promptly when the underlying receive sends disconnect
        # after the buffered request body has already been replayed once.
        receive_calls = 0

        async def streaming_receive() -> Message:
            nonlocal receive_calls
            receive_calls += 1
            if receive_calls == 1:
                return {
                    "type": "http.request",
                    "body": b'{"prompt": "steady"}',
                    "more_body": False,
                }
            await first_chunk_sent.wait()
            return {"type": "http.disconnect"}

        sent_messages: list[Message] = []

        async def capture_send(message: Message) -> None:
            sent_messages.append(message)

        base_scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/stream",
            "raw_path": b"/stream",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
        }
        await asyncio.wait_for(app(base_scope, streaming_receive, capture_send), timeout=2.0)
        assert stream_cancelled.is_set()
        assert receive_calls == 2
        assert sent_messages[0]["status"] == 200

        # Case B: Request.is_disconnected() observes http.disconnect after reading request.json().
        disc_step = 0

        async def disconnect_after_body_receive() -> Message:
            nonlocal disc_step
            disc_step += 1
            if disc_step == 1:
                return {"type": "http.request", "body": b'{"watch": true}', "more_body": False}
            return {"type": "http.disconnect"}

        check_sent: list[Message] = []

        async def capture_check_send(message: Message) -> None:
            check_sent.append(message)

        check_scope = {**base_scope, "path": "/check-disconnect", "raw_path": b"/check-disconnect"}
        await asyncio.wait_for(
            app(check_scope, disconnect_after_body_receive, capture_check_send),
            timeout=2.0,
        )
        assert disconnect_checks == [True]
        assert disc_step == 2

        # Case C: Client disconnect mid-request-body forwards http.disconnect cleanly.
        mid_step = 0

        async def mid_disconnect_receive() -> Message:
            nonlocal mid_step
            mid_step += 1
            if mid_step == 1:
                return {"type": "http.request", "body": b'{"partial":', "more_body": True}
            return {"type": "http.disconnect"}

        mid_sent: list[Message] = []

        async def capture_mid_send(message: Message) -> None:
            mid_sent.append(message)

        mid_scope = {
            **base_scope,
            "path": "/mid-body-disconnect",
            "raw_path": b"/mid-body-disconnect",
        }
        await asyncio.wait_for(
            app(mid_scope, mid_disconnect_receive, capture_mid_send),
            timeout=2.0,
        )
        mid_body = json.loads(b"".join(m.get("body", b"") for m in mid_sent[1:]))
        assert mid_body == {"state": "client_disconnected"}
