import json

import pytest

from agent import parse_json_from_llm, merge_modules, ModuleSchema


def test_parse_json_from_llm_success():
    out = "Some preface text\n[{" + '"module": "A", "Description": "desc", "Submodules": {"s1": "d1"}' + "}]"
    # Adjust string so it's valid JSON array
    llm_out = 'intro\n[{"module": "A", "Description": "desc", "Submodules": {"s1": "d1"}}]'
    res = parse_json_from_llm(llm_out)
    assert len(res) == 1
    assert res[0].module == "A"
    assert res[0].Submodules["s1"] == "d1"


def test_merge_modules():
    m1 = ModuleSchema(module="Auth", Description="Manage authentication", Submodules={"login": "sign in"})
    m2 = ModuleSchema(module="Auth", Description="Authentication & security", Submodules={"logout": "sign out"})
    merged = merge_modules([m1, m2])
    assert len(merged) == 1
    mod = merged[0]
    assert mod["module"] == "Auth"
    # description should be the longer one
    assert mod["Description"] == "Authentication & security"
    assert "login" in mod["Submodules"] and "logout" in mod["Submodules"]
