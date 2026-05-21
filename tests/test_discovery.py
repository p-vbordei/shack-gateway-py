"""Tests for tool catalog and meta-tool definitions."""

from shack_gateway.discovery import (
    ToolCatalog,
    is_meta_tool,
    meta_tool_schemas,
    META_LIST_TOOLS,
    META_DESCRIBE_TOOL,
    META_CALL_TOOL,
    META_LIST_SERVERS,
)


def sample_tool(name: str, desc: str) -> dict:
    return {
        "name": name,
        "description": desc,
        "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}},
    }


def test_registration_namespaces_and_summarizes():
    catalog = ToolCatalog()
    ns = catalog.register("filesystem", sample_tool("read_file", "Read a file. Extra detail here."))
    assert ns == "filesystem__read_file"
    entry = catalog.get("filesystem__read_file")
    assert entry is not None
    assert entry.original_name == "read_file"
    assert entry.server_name == "filesystem"
    assert entry.summary == "Read a file"


def test_same_tool_name_on_two_servers_does_not_collide():
    catalog = ToolCatalog()
    catalog.register("fs_a", sample_tool("read", "Read from A"))
    catalog.register("fs_b", sample_tool("read", "Read from B"))
    assert catalog.tool_count() == 2
    assert catalog.get("fs_a__read") is not None
    assert catalog.get("fs_b__read") is not None


def test_search_filters_by_server_and_keyword():
    catalog = ToolCatalog()
    catalog.register("fs", sample_tool("read_file", "Read a file"))
    catalog.register("fs", sample_tool("write_file", "Write a file"))
    catalog.register("db", sample_tool("query", "Run a query"))

    assert len(catalog.search(None, "fs")) == 2
    assert len(catalog.search("query", None)) == 1
    assert len(catalog.search("write", "fs")) == 1
    assert len(catalog.search("nonexistent", None)) == 0


def test_meta_tools_are_recognized():
    assert is_meta_tool("shack_list_tools")
    assert is_meta_tool("shack_describe_tool")
    assert not is_meta_tool("filesystem__read_file")
    assert len(meta_tool_schemas()) == 4


def test_empty_description_gets_placeholder_summary():
    catalog = ToolCatalog()
    catalog.register("s", {"name": "t"})
    assert catalog.get("s__t").summary == "(no description provided)"


def test_meta_tool_names_are_correct():
    schemas = meta_tool_schemas()
    names = {s["name"] for s in schemas}
    assert META_LIST_TOOLS in names
    assert META_DESCRIBE_TOOL in names
    assert META_CALL_TOOL in names
    assert META_LIST_SERVERS in names


def test_server_summaries():
    catalog = ToolCatalog()
    catalog.register("fs", sample_tool("read", "Read"))
    catalog.register("fs", sample_tool("write", "Write"))
    catalog.register("db", sample_tool("query", "Query"))
    summaries = catalog.server_summaries()
    assert len(summaries) == 2
    db_summary = next(s for s in summaries if s["server"] == "db")
    assert db_summary["tool_count"] == 1
    fs_summary = next(s for s in summaries if s["server"] == "fs")
    assert fs_summary["tool_count"] == 2


def test_tool_missing_name_returns_none():
    catalog = ToolCatalog()
    result = catalog.register("fs", {"description": "no name"})
    assert result is None
    assert catalog.tool_count() == 0


def test_full_tool_list_includes_schema():
    catalog = ToolCatalog()
    catalog.register("srv", sample_tool("do_thing", "Does a thing"))
    lst = catalog.full_tool_list()
    assert len(lst) == 1
    assert lst[0]["name"] == "srv__do_thing"
    assert lst[0]["description"] == "Does a thing"
    assert "inputSchema" in lst[0]


def test_full_tool_list_sorted_alphabetically():
    catalog = ToolCatalog()
    catalog.register("z", sample_tool("alpha", "First"))
    catalog.register("a", sample_tool("zebra", "Second"))
    names = [t["name"] for t in catalog.full_tool_list()]
    assert names == sorted(names), "full_tool_list should be sorted"


def test_names_returns_sorted_list():
    catalog = ToolCatalog()
    catalog.register("b", sample_tool("tool", "T"))
    catalog.register("a", sample_tool("tool", "T"))
    assert catalog.names() == ["a__tool", "b__tool"]


def test_long_description_clipped_with_ellipsis():
    long_desc = "a" * 200
    catalog = ToolCatalog()
    catalog.register("s", {"name": "t", "description": long_desc})
    summary = catalog.get("s__t").summary
    assert summary.endswith("..."), f"expected '...', got: {summary}"
    assert len(summary) <= 140


def test_description_split_on_period():
    # The summarizer cuts at the first sentence-ending period.
    catalog = ToolCatalog()
    catalog.register("s", {"name": "t", "description": "First sentence. More detail."})
    assert catalog.get("s__t").summary == "First sentence"


def test_description_newline_only_no_period():
    # When there is no period the summarizer should split on newline.
    catalog = ToolCatalog()
    catalog.register("s", {"name": "t", "description": "First line\nSecond line here"})
    assert catalog.get("s__t").summary == "First line"


def test_search_case_insensitive_keyword():
    catalog = ToolCatalog()
    catalog.register("fs", sample_tool("read_file", "Read a FILE from disk"))
    assert len(catalog.search("FILE", None)) == 1
    assert len(catalog.search("file", None)) == 1


def test_meta_tool_prefix_edge_cases():
    assert is_meta_tool("shack_")
    assert is_meta_tool("shack_anything")
    # "shack" alone has no underscore suffix — not a meta tool.
    assert not is_meta_tool("shack")
    assert not is_meta_tool("")


def test_tool_without_input_schema_gets_default():
    catalog = ToolCatalog()
    catalog.register("s", {"name": "t", "description": "desc"})
    entry = catalog.get("s__t")
    assert entry.input_schema == {"type": "object"}


def test_server_summaries_empty_catalog():
    catalog = ToolCatalog()
    assert catalog.server_summaries() == []
