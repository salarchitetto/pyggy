from pyggy.assistant.builtin import parse


def test_qwen_tool_calls_and_thinking_are_read():
    r = parse(
        "<think>let me look</think>\n"
        '<tool_call>\n{"name": "overview", "arguments": {}}\n</tool_call>\n'
        '<tool_call>{"name": "what_if", "arguments": {"market_move_pct": -20}}</tool_call>'
    )
    assert [c.name for c in r.calls] == ["overview", "what_if"]
    assert r.calls[1].args == {"market_move_pct": -20} and r.text == ""


def test_plain_answer_and_broken_calls():
    r = parse("Net worth is $355,646.")
    assert r.text == "Net worth is $355,646." and not r.calls
    assert not parse("<tool_call>{not json}</tool_call>").calls
