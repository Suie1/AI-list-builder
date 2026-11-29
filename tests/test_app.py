"""Clicks through the Streamlit app with a fake Salesforce and a scripted model."""

from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

from tests.test_agent import FakeSF, ScriptedModel, block


def tool(id, tool_name, **args):
    return block(stop_reason="tool_use", content=[block(type="tool_use", id=id, name=tool_name, input=args)])


def text(t):
    return block(stop_reason="end_turn", content=[block(type="text", text=t)])


def test_preview_then_approve_with_button(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # keep test logs out of the project
    sf = FakeSF(n=3)
    model = ScriptedModel([
        tool("t1", "get_schema"),
        tool("t2", "preview_audience", where_clause="College__c = 'ILR'"),
        text("3 ILR contacts match."),
        tool("t3", "create_marketing_list", name="ILR list", description="ILR", where_clause="College__c = 'ILR'"),
        text("Review it and click Create list."),
    ])
    st.cache_resource.clear()
    with patch("agent.salesforce.connect", return_value=sf), \
         patch("agent.core.anthropic.Anthropic", return_value=model):
        import os
        app_path = os.path.join(os.path.dirname(__file__), "..", "app.py")
        at = AppTest.from_file(app_path, default_timeout=30).run()
        assert not at.exception

        at.chat_input[0].set_value("ILR folks").run()
        assert "3 ILR contacts match." in [m.markdown[0].value for m in at.chat_message]
        assert sf.created == []

        at.chat_input[0].set_value("make it a list").run()
        assert any(m.value == "3" for m in at.metric)  # approval card shows the count
        assert sf.created == []  # still nothing until the click

        [b for b in at.button if b.label == "Create list"][0].click().run()
        assert not at.exception
        assert sf.created[0]["Name"] == "ILR list" and len(sf.members) == 3
        assert "Created **ILR list** with 3 members" in at.chat_message[-1].markdown[0].value
        assert not [b for b in at.button if b.label == "Create list"]  # card is gone
