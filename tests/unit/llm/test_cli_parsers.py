import pytest
from dualai.llm.cli_parsers import estimate_tokens, extract_json_block


def test_estimate_tokens_rough_ratio():
    assert estimate_tokens("") == 1      # floor at 1
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 400) == 100


def test_extract_json_block_raw_object():
    assert extract_json_block('{"x": 1}') == '{"x": 1}'


def test_extract_json_block_with_prose_prefix():
    text = 'Sure, here you go:\n{"x": 1, "y": "hi"}'
    assert extract_json_block(text) == '{"x": 1, "y": "hi"}'


def test_extract_json_block_with_prose_suffix():
    text = '{"x": 1}\n\nLet me know if you need more!'
    assert extract_json_block(text) == '{"x": 1}'


def test_extract_json_block_markdown_fence_with_lang():
    text = "```json\n{\"x\": 1}\n```"
    assert extract_json_block(text) == '{"x": 1}'


def test_extract_json_block_markdown_fence_without_lang():
    text = "```\n{\"x\": 1}\n```"
    assert extract_json_block(text) == '{"x": 1}'


def test_extract_json_block_handles_nested_braces():
    text = 'prefix {"outer": {"inner": 1}} suffix'
    assert extract_json_block(text) == '{"outer": {"inner": 1}}'


def test_extract_json_block_handles_string_with_braces():
    """Braces inside a JSON string value mustn't confuse the scanner."""
    text = '{"msg": "a } in a string", "x": 1}'
    assert extract_json_block(text) == text


def test_extract_json_block_escaped_quote():
    text = r'{"msg": "she said \"hi\"", "x": 1}'
    assert extract_json_block(text) == text


def test_extract_json_block_empty_input():
    with pytest.raises(ValueError, match="empty"):
        extract_json_block("")


def test_extract_json_block_no_json():
    with pytest.raises(ValueError, match="no '{'"):
        extract_json_block("just prose with no braces")


def test_extract_json_block_unbalanced():
    with pytest.raises(ValueError, match="unbalanced"):
        extract_json_block('{"x": 1')
