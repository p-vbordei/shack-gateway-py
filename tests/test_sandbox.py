"""Tests for the workspace sandbox."""

import os
import tempfile
import pytest
from shack_gateway.sandbox import WorkspaceSandbox


def make_sandbox():
    root = tempfile.mkdtemp()
    return WorkspaceSandbox(root), root


def test_path_inside_root_is_allowed():
    sandbox, root = make_sandbox()
    inside = os.path.join(root, "allowed.txt")
    open(inside, "w").close()
    sandbox.validate_path(inside)  # must not raise


def test_path_outside_root_is_blocked():
    sandbox, root = make_sandbox()
    outside = os.path.join(os.path.dirname(root), "forbidden.txt")
    with pytest.raises(ValueError, match="directory traversal blocked"):
        sandbox.validate_path(outside)


def test_relative_path_inside_is_allowed():
    sandbox, _ = make_sandbox()
    sandbox.validate_path("relative/inside.txt")  # resolves to root/relative/inside.txt


def test_relative_path_traversal_is_blocked():
    sandbox, _ = make_sandbox()
    with pytest.raises(ValueError, match="directory traversal blocked"):
        sandbox.validate_path("../outside.txt")


def test_validate_tool_arguments_path_key():
    sandbox, root = make_sandbox()
    # path key inside root: ok
    sandbox.validate_tool_arguments({"file_path": "inside.txt"})
    # path key outside root: raises
    with pytest.raises(ValueError, match="directory traversal blocked"):
        sandbox.validate_tool_arguments({"path": "../escape.txt"})


def test_validate_tool_arguments_array():
    sandbox, root = make_sandbox()
    with pytest.raises(ValueError, match="directory traversal blocked"):
        sandbox.validate_tool_arguments({"paths": ["a.txt", "../escape.txt"]})


def test_validate_tool_arguments_no_path_key_always_ok():
    sandbox, _ = make_sandbox()
    sandbox.validate_tool_arguments({"query": "select 1"})


def test_non_dict_arguments_are_skipped():
    sandbox, _ = make_sandbox()
    sandbox.validate_tool_arguments("not a dict")
    sandbox.validate_tool_arguments(None)
    sandbox.validate_tool_arguments(42)
    sandbox.validate_tool_arguments(["a", "b"])


def test_sandbox_rejects_nonexistent_root():
    with pytest.raises(OSError, match="does not exist"):
        WorkspaceSandbox("/nonexistent/definitely/not/here_shack_test")


def test_path_equal_to_root_is_allowed():
    sandbox, root = make_sandbox()
    # Passing the root directory itself should not raise.
    sandbox.validate_path(root)


def test_deeply_nested_path_is_allowed():
    sandbox, root = make_sandbox()
    nested = os.path.join(root, "a", "b", "c", "file.txt")
    sandbox.validate_path(nested)  # does not exist yet — should still pass


def test_validate_tool_arguments_all_path_keys_checked():
    sandbox, _ = make_sandbox()
    for key in ("directory", "dir", "cwd", "source", "destination", "filePath", "notebookPath"):
        with pytest.raises(ValueError, match="directory traversal blocked"):
            sandbox.validate_tool_arguments({key: "../escape.txt"})


def test_validate_tool_arguments_array_skips_non_strings():
    sandbox, _ = make_sandbox()
    # Non-string items in an array should not cause a TypeError.
    sandbox.validate_tool_arguments({"paths": [1, None, True]})
