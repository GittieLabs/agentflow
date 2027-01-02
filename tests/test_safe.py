"""What every tool that calls something shares: hiding keys, and staying out of the log."""
from __future__ import annotations

import asyncio
import json
import logging

import pytest

from agentflow.tools import _safe

KEY = "abc/DEF+123<xyz"


@pytest.mark.parametrize("written", [
    KEY, json.dumps(KEY)[1:-1], "abc%2FDEF%2B123%3Cxyz", "abc/DEF+123&lt;xyz",
    "".join(f"\\u{ord(each):04x}" for each in KEY),
])
def test_keys_are_hidden_however_they_are_written(written):
    assert _safe.Hider([KEY]).text(f"a {written} b") == "a [hidden] b"


def test_keys_are_hidden_everywhere_in_an_answer():
    hider = _safe.Hider([KEY, ""])
    assert hider.within({KEY: [KEY, 1, None, {"a": f"-{KEY}-"}]}) == {
        "[hidden]": ["[hidden]", 1, None, {"a": "-[hidden]-"}]}
    assert _safe.Hider([""]).text("nothing to hide") == "nothing to hide"


def test_names_that_lead_somewhere_that_isnt_allowed():
    async def leads_to(*found):
        async def resolve(name, port):
            return list(found)
        return await _safe.allowed("a.example", 443, private_only, resolve)

    private_only = False
    assert asyncio.run(leads_to("93.184.216.34", "93.184.216.34")) == ["93.184.216.34"]
    with pytest.raises(_safe.ToolFailed, match="may not call"):
        asyncio.run(leads_to("93.184.216.34", "169.254.169.254"))
    private_only = True
    with pytest.raises(_safe.ToolFailed, match="only sent to it over https"):
        asyncio.run(leads_to("93.184.216.34"))


def test_loggers_that_are_silenced(caplog):
    _safe.silence("a.noisy.one")
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("a.noisy.one").info("before")
        with _safe.quiet():
            logging.getLogger("a.noisy.one").info("during")
            logging.getLogger("another").info("other")
    assert [record.message for record in caplog.records] == ["before", "other"]


def test_cutting_what_a_model_reads():
    assert _safe.cut("a" * 20_000) == ("a" * 20_000, 0)
    text, left_out = _safe.cut("a" * 20_003)
    assert left_out == 3 and text == "a" * 20_000 + "\n\n[3 more characters aren't shown]"
