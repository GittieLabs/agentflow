"""Calling a web service: what it is sent, and what a model is told."""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import shutil
import ssl
import subprocess
import time
from urllib.parse import quote, quote_plus

import pytest

import agentflow
from agentflow.tools import _call, _safe
from agentflow.tools._call import ToolFailed, WebServiceTool
from agentflow.tools.web_service import read_tool
from tests.service import Service, running, service  # noqa: F401

KEY = 'demo/key+1234"x'
KEYED = [{"variable": "A_KEY", "header": "X-Key", "before": "Bearer "}]


def made(service, path="", *, host="127.0.0.1", resolve=None, scheme="http", key=KEY, **settings):
    settings = {"address": f"{scheme}://{host}:{service.port}{path}", **settings}
    tool = read_tool("find", settings, "Finds it.")
    return WebServiceTool(tool, {"A_KEY": key}, resolve)


def to(*addresses):
    """Look up every name as these addresses, and keep what was looked up."""
    async def resolve(name, port):
        resolve.asked.append(name)
        return list(addresses)
    resolve.asked = []
    return resolve


async def failed(tool, **values):
    with pytest.raises(ToolFailed) as caught:
        await tool.call(**values)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    return str(caught.value)


# ── What is sent ─────────────────────────────────────────────────────────────


INPUTS = {
    "place": "text", "day": {"kind": "number", "optional": True, "as": "n"},
    "unit": {"kind": "choice", "choices": ["C", "F"], "optional": True},
    "all": {"kind": "yes or no", "optional": True}, "tags": {"kind": "list", "optional": True},
}
GIVEN = {"place": "a b", "day": "3", "unit": "C", "all": True, "tags": ["x", "y"]}


def test_how_it_is_described_to_a_model(service):
    definition = made(service, "/{place}", inputs=INPUTS).definition
    assert (definition["name"], definition["description"]) == ("find", "Finds it.")
    assert definition["input_schema"]["required"] == ["place"]
    assert definition["input_schema"]["properties"]["tags"] == {
        "type": "array", "items": {"type": "string"}}


async def test_after_the_question_mark(service):
    tool = made(service, "/v1/{place}", inputs=INPUTS, always={"query": {"u": "m", "v": [1, True]}})
    await tool.call(**GIVEN)
    assert service.last.method == "GET"
    assert service.last.path.startswith("/v1/a%20b?")
    assert service.last.query == [
        ("u", "m"), ("v", "1"), ("v", "true"), ("n", "3"), ("unit", "C"), ("all", "true"),
        ("tags", "x"), ("tags", "y")]
    assert service.last.body == b""


async def test_as_json(service):
    inputs = {**INPUTS, "near": {"kind": "text", "as": "filter.city", "optional": True},
              "rows": {"kind": "list", "optional": True,
                       "each": {"a": "text", "b": {"kind": "number", "optional": True}}}}
    tool = made(service, "/{place}", method="POST", inputs=inputs,
                always={"body": {"filter": {"country": "NO"}, "x": None}})
    await tool.call(**GIVEN, near="Oslo", rows=[{"a": "é"}])
    assert service.last.json == {
        "filter": {"country": "NO", "city": "Oslo"}, "x": None, "n": 3, "unit": "C", "all": True,
        "tags": ["x", "y"], "rows": [{"a": "é"}]}
    assert service.last.headers["content-type"] == "application/json"
    await tool.call(place="a", day=None)
    assert service.last.json == {"filter": {"country": "NO"}, "x": None}


async def test_as_a_form(service):
    await made(service, "/{place}", method="POST", send="form", inputs=INPUTS,
               always={"body": {"u": "é"}}).call(**GIVEN)
    assert service.last.headers["content-type"] == "application/x-www-form-urlencoded"
    assert service.last.body.decode() == "u=%C3%A9&n=3&unit=C&all=true&tags=x&tags=y"


async def test_a_message_only_when_the_tool_has_one(service):
    await made(service, method="POST").call()
    assert service.last.body == b"" and "content-type" not in service.last.headers
    await made(service, method="POST", inputs={"a": {"kind": "text", "optional": True}}).call()
    assert service.last.json == {}


async def test_headers_and_keys(service):
    await made(service, always={"headers": {"X-A": "1", "accept": "text/csv"}},
               keys=[*KEYED, {"variable": "A_KEY", "query": "key"}]).call()
    sent = service.last.headers
    assert (sent["x-a"], sent["accept"], sent["x-key"]) == ("1", "text/csv", f"Bearer {KEY}")
    assert service.last.query == [("key", KEY)]
    assert sent["user-agent"] == f"AgentFlow/{agentflow.__version__}"
    assert sent["accept-encoding"] == "identity"
    assert sent["host"] == f"127.0.0.1:{service.port}"


@pytest.mark.parametrize("value", [
    "Zürich", "a/b", "a?x=1#y", "%2e%2e", "../admin", "..;", "a\\..\\b", "a\nb", "...", "{place}"])
async def test_an_input_stays_one_part_of_the_address(value, service):
    await made(service, "/v1/{place}/end", inputs={"place": "text"}).call(place=value)
    assert service.last.path == f"/v1/{quote(value, safe='')}/end"


@pytest.mark.parametrize("value, message", [
    ("..", "`place` can't be '..' in an address."), (".", "`place` can't be '.' in an address."),
    ("", "`place` can't be empty in an address."),
])
async def test_what_would_change_the_address(value, message, service):
    assert await failed(made(service, "/v1/{place}/x", inputs={"place": "text"}), place=value) == message
    assert service.received == []


async def test_inputs_that_together_would_change_the_address(service):
    tool = made(service, "/v1/{a}{b}/x", inputs={"a": "text", "b": "text"})
    assert await failed(tool, a=".", b=".") == "`a` and `b` can't be '..' in an address."
    assert await failed(made(service, "/{a}.", inputs={"a": "text"}), a=".") == (
        "`a` can't be '..' in an address.")
    assert service.received == []


@pytest.mark.parametrize("values, message", [
    ({}, "`place` is missing."),
    ({"place": "a", "day": "soon"}, "`day` was 'soon'. It has to be a number."),
    ({"place": "a", "town": "b"},
     "`town` isn't one of its inputs. It takes place, day, unit, all and tags."),
])
async def test_wrong_inputs(values, message, service):
    assert await failed(made(service, "/{place}", inputs=INPUTS), **values) == message
    assert service.received == []


async def test_a_tool_without_inputs(service):
    assert await failed(made(service), a=1) == "`a` isn't one of its inputs. It takes none."


async def test_an_input_can_have_any_name(service):
    await made(service, inputs={"self": "text", "values": "text"}).call(self="a", values="b")
    assert service.last.query == [("self", "a"), ("values", "b")]


# ── Where it may go ──────────────────────────────────────────────────────────


NEVER = "metadata.test leads to an address that tools may not call."


@pytest.mark.parametrize("address", [
    "169.254.169.254", "169.254.0.1", "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe", "fe80::1",
    "fe80::1%en0", "2002:a9fe:a9fe::1", "::169.254.169.254", "fd00:ec2::254", "fd20:ce::254",
    "100.100.100.200", "192.0.0.192", "168.63.129.16", "0.0.0.0", "0.1.2.3", "::", "224.0.0.1",
    "255.255.255.255", "ff02::1",
])
async def test_addresses_that_are_never_called(address, service):
    for found in (to(address), to("127.0.0.1", address)):
        assert await failed(made(service, host="metadata.test", resolve=found)) == NEVER
    assert service.received == []


@pytest.mark.parametrize("host", ["2852039166", "0xA9FEA9FE", "169.254.43518", "[::ffff:a9fe:a9fe]"])
async def test_other_ways_to_write_one(host, service):
    assert "leads to an address that tools may not call" in await failed(made(service, host=host))


async def test_the_address_that_was_checked_is_the_one_called(service):
    async def resolve(name, port):
        seen.append(name)
        return ["127.0.0.1"] if len(seen) == 1 else ["169.254.169.254"]
    seen = []
    await made(service, host="changes.test", resolve=resolve).call()
    assert seen == ["changes.test"]
    assert service.last.headers["host"] == f"changes.test:{service.port}"


async def test_the_next_address_if_one_doesnt_connect(service):
    await made(service, host="two.test", resolve=to("::1", "127.0.0.1")).call()
    assert len(service.received) == 1


@pytest.mark.parametrize("address", ["93.184.216.34", "100.64.0.1", "2606:4700::1111"])
async def test_a_key_isnt_sent_where_others_could_read_it(address, service):
    tool = made(service, host="open.test", resolve=to("127.0.0.1", address), keys=KEYED)
    assert await failed(tool) == (
        "open.test isn't on this computer or a private network, so a key is only sent to it over "
        "https. Start the address with https://.")
    assert service.received == []


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "::1", "fd12::1"])
def test_private_addresses(address):
    assert _safe.is_private(address)


async def test_a_name_that_leads_nowhere(service):
    async def resolve(name, port):
        raise OSError("nope")
    assert await failed(made(service, host="no.test", resolve=resolve)) == (
        "Couldn't find no.test. Check the address.")


@pytest.fixture
def secure(tmp_path, monkeypatch):
    """A service with a certificate for ``right.test``, which is trusted."""
    if not shutil.which("openssl"):
        pytest.skip("openssl isn't installed")
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout",
        tmp_path / "k.pem", "-out", tmp_path / "c.pem", "-subj", "/CN=right.test",
        "-addext", "subjectAltName=DNS:right.test"], check=True, capture_output=True)
    served = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    served.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    monkeypatch.setattr(_call, "_certificates", lambda: ssl.create_default_context(
        cafile=tmp_path / "c.pem"))
    found = Service()
    server = running(found, served)
    yield found
    server.shutdown()
    server.server_close()


async def test_over_https(secure):
    tool = made(secure, scheme="https", host="right.test", resolve=to("127.0.0.1"), keys=KEYED)
    assert json.loads(await tool.call()) == {"ok": True}


async def test_a_certificate_for_another_name(secure):
    tool = made(secure, scheme="https", host="weather.test", resolve=to("127.0.0.1"), keys=KEYED)
    assert await failed(tool) == (
        f"The service couldn't prove that it is weather.test:{secure.port}, so nothing was sent.")
    assert secure.received == []


# ── What it answers ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("answer, text", [
    ({"a": [1]}, '{"a": [1]}'), ("Just text", "Just text"), ((201, {}, "Made"), "Made"),
    ((204, {}, b""), "It worked. The service sent nothing back."),
    ("", "It worked. The service sent nothing back."),
    ((200, {"Content-Type": "text/plain; charset=iso-8859-1"}, "Zürich".encode("latin-1")), "Zürich"),
    ((200, {"Content-Type": "text/plain"}, "Zürich".encode("latin-1")), "Zürich"),
    ((200, {"Content-Type": "text/plain; charset=nope"}, "Zürich".encode()), "Zürich"),
    ((200, {"Content-Encoding": "gzip"}, gzip.compress(b"small")), "small"),
])
async def test_the_whole_answer(answer, text, service):
    service.answer = answer
    assert await made(service).call() == text


async def test_parts_of_an_answer(service):
    service.answer = {"current": {"temp_c": 3, "wind": None}}
    tool = made(service, take={"temperature": "current.temp_c", "wind": "current.wind"})
    assert await tool.call() == "temperature: 3\n\nwind: empty"


@pytest.mark.parametrize("answer, message", [
    ({"a": 1}, "The answer has no `current.temp_c`."),
    ("<html>Sorry</html>", "The answer isn't JSON, so nothing can be taken from it."),
    ("", "The service sent nothing back, so nothing can be taken from it."),
])
async def test_an_answer_without_the_part(answer, message, service):
    service.answer = answer
    assert await failed(made(service, take="current.temp_c")) == message


@pytest.mark.parametrize("answer, message", [
    ((401, {}, "No such key"), "{} answered 401 (Unauthorized): No such key"),
    ((500, {}, b""), "{} answered 500 (Internal Server Error)."),
    ((599, {}, {"why": "x"}), '{} answered 599: {{"why": "x"}}'),
    ((404, {"Content-Type": "image/png"}, b"\x89PNG\0"), "{} answered 404 (Not Found)."),
    ((302, {"Location": "https://new.example/v2?key=abc#x"}, b""),
     "It has moved to https://new.example/v2. Put that address in the tool."),
    ((301, {"Location": "/v2/"}, b""),
     "It has moved to http://{}/v2/. Put that address in the tool."),
    ((302, {"Location": "https://x.example:bad/"}, b""), "{} has moved, and didn't say where."),
    ((304, {}, b""), "{} answered 304 (Not Modified)."),
    ((200, {"Content-Type": "image/png"}, b"\x89PNG\0\1"),
     "{} answered with a file, which tools can't use yet."),
    ((200, {}, b"\x89PNG\0\1"), "{} answered with a file, which tools can't use yet."),
    ((200, {"Content-Encoding": "br"}, b"abc"), "{} answered with a file, which tools can't use yet."),
    ((200, {"Content-Length": "5000000"}, b"x"), "The answer is over 1 MB."),
    ((200, {"Content-Encoding": "gzip"}, gzip.compress(b"0" * 30_000_000)), "The answer is over 1 MB."),
])
async def test_answers_that_fail(answer, message, service):
    service.answer = answer
    assert await failed(made(service)) == message.format(f"127.0.0.1:{service.port}")


async def test_a_long_error_is_cut(service):
    service.answer = (400, {}, "x" * 5000)
    assert (await failed(made(service))).count("x") == 2000


async def test_a_huge_answer_is_stopped(service):
    sent = []

    def pieces():
        for _ in range(300):
            sent.append(1)
            yield b"x" * 100_000

    service.answer = (200, {}, pieces())
    assert await failed(made(service)) == "The answer is over 1 MB."
    await asyncio.sleep(0.1)
    assert len(sent) < 300, "It stops listening"


async def test_a_long_answer_is_cut(service):
    service.answer = "é" * 50_000
    called = await made(service).try_it({})
    assert called.text == "é" * 20_000 + "\n\n[30,000 more characters aren't shown]"
    assert (called.cut, called.failed, called.status) == (30_000, False, 200)
    assert called.answer == "é" * 50_000


async def test_a_slow_answer(service):
    def pieces():
        for _ in range(40):
            time.sleep(0.1)
            yield b"x"

    service.answer = (200, {}, pieces())
    began = time.monotonic()
    assert await failed(made(service, seconds=1)) == (
        f"127.0.0.1:{service.port} took longer than 1 second.")
    assert time.monotonic() - began < 1.5


async def test_no_one_there(service):
    port, service.port = service.port, 1
    assert await failed(made(service)) == "Couldn't reach 127.0.0.1:1. Check that it is running."
    service.port = port
    service.answer = (None, {}, b"")
    assert await failed(made(service)) == f"127.0.0.1:{port} stopped before it had answered."
    assert await failed(made(service, method="POST")) == (
        f"127.0.0.1:{port} stopped before it had answered. What was asked may have been done.")
    assert len(service.received) == 2, "Nothing is tried again"


async def test_what_a_try_says(service):
    service.answer = {"a": 1}
    good = await made(service, take="a").try_it({})
    assert (good.status, good.answer, good.text, good.failed) == (200, {"a": 1}, "1", False)
    assert 0 < good.seconds < 5
    bad = await made(service, take="b").try_it({})
    assert (bad.status, bad.answer, bad.failed) == (200, {"a": 1}, True), "So it can be corrected"
    assert (await made(service, "/{x}", inputs={"x": "text"}).try_it({})).status is None


# ── Keys ─────────────────────────────────────────────────────────────────────


REPEATED = {
    "as it is": lambda key: key, "JSON": lambda key: {"a": [{key: key}]},
    "in an address": lambda key: f"{quote(key, safe='')} {quote_plus(key)} {quote(key)}",
    "small codes": lambda key: quote(key, safe="").lower(),
    "JSON with codes": lambda key: (200, {}, ('{"a": "' + "".join(
        f"\\u{ord(char):04x}" for char in key) + '"}').encode()),
    "JSON inside text": lambda key: json.dumps(json.dumps({"a": key})),
    "HTML": lambda key: key.replace('"', "&quot;"),
    "an error": lambda key: (403, {}, f"{key} isn't right"),
    "a header": lambda key: (200, {"X-Seen": key}, "fine"),
    "a redirect": lambda key: (302, {"Location": f"https://x.example/{quote(key, safe='')}?k={key}"}, b""),
}


@pytest.mark.parametrize("how", REPEATED)
@pytest.mark.parametrize("keys", [KEYED, [{"variable": "A_KEY", "query": "key"}]])
async def test_a_key_is_never_shown(how, keys, service, caplog):
    caplog.set_level(logging.DEBUG)
    service.answer = REPEATED[how](KEY)
    called = await made(service, keys=keys).try_it({})
    shown = json.dumps(called.__dict__, ensure_ascii=False) + repr(called) + caplog.text + "".join(
        str(record.__dict__) for record in caplog.records)
    for form in (KEY, KEY[:10], quote(KEY, safe=""), quote(KEY, safe="").lower(), "demo\\u002fkey"):
        assert form not in shown
    assert called.status is not None


async def test_a_key_made_of_digits(service):
    service.answer = {"id": 1234567890, "n": 5}
    assert (await made(service, keys=KEYED, key="1234567890").try_it({})).answer == {
        "id": "[hidden]", "n": 5}


async def test_a_key_across_the_cut(service):
    service.answer = "x" * 19_995 + KEY
    assert "demo" not in (await made(service, keys=KEYED).try_it({})).text


@pytest.mark.parametrize("status", [200, 401])
@pytest.mark.parametrize("coded", ["\\u002B", "\\u002b", "\\\\u002B", "&#43;", "&#x2B;", "&#x2b;", "%2b"])
async def test_a_key_with_only_some_of_it_in_codes(coded, status, service):
    service.answer = (status, {}, '{"error": "Invalid key abcDEF%s123/xyz=="}' % coded)
    called = await made(service, keys=KEYED, key="abcDEF+123/xyz==").try_it({})
    assert "abcDEF" not in json.dumps(called.__dict__) and "[hidden]" in called.text


@pytest.mark.parametrize("key, message", [
    (KEY + "\n", "A_KEY has a space or line break at its start or end. Correct it in .env, then restart."),
    ("", "A_KEY isn't set. Add it to .env, then restart."),
    ("abc", "A_KEY is too short to hide safely. A key needs at least 8 characters."),
])
async def test_a_key_that_cant_be_used_stops_the_call(key, message, service):
    assert await failed(made(service, keys=KEYED, key=key)) == message
    assert service.received == []


async def test_other_logs_go_on(service, caplog):
    caplog.set_level(logging.DEBUG)
    await made(service).call()
    logging.getLogger("httpcore.http11").debug("someone else")
    assert [record.message for record in caplog.records if record.name.startswith("http")] == [
        "someone else"]


async def test_stopping_a_run_stops_the_call(service):
    service.answer = lambda request: time.sleep(1) or "late"
    calling = asyncio.create_task(made(service).call())
    await asyncio.sleep(0.1)
    calling.cancel()
    with pytest.raises(asyncio.CancelledError):
        await calling


def test_this_computer_can_be_called_from_a_container_in_orbstack():
    """It is in a range that no one else uses, and that tools otherwise may not call."""
    assert _safe.may_be_called("0.250.250.254") and _safe.is_private("0.250.250.254")
    assert not _safe.may_be_called("0.250.250.253")
    assert not _safe.may_be_called("0.0.0.0")


def test_hiding_keys_in_a_long_answer_is_quick():
    forms = _safe._forms(["abcDEF+123/xyz==", "\\\\aaaa9999"])
    began = time.monotonic()
    for text in ("\\" * 200_000, "a" * 200_000, "abcDEF" * 32_000):
        assert forms.sub("", text) == text
    assert time.monotonic() - began < 5
