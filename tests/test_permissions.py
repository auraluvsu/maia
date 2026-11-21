"""The permissions store: folders to read and commands to run without asking."""

import json

from aurora.permissions import Permissions


def test_commands_are_remembered_exactly_and_kept_beside_folders(tmp_path):
    path = tmp_path / "permissions.json"
    perms = Permissions(path)
    perms.grant(tmp_path / "docs")
    perms.grant_command("  pytest -q ")
    perms.grant_command("pytest -q")  # once is enough
    perms.grant_command("npm test")
    assert perms.commands() == ["pytest -q", "npm test"]
    assert perms.allows_command("pytest -q") and not perms.allows_command("pytest")
    assert json.loads(path.read_text()) == {
        "read_folders": [str(tmp_path / "docs")], "commands": ["pytest -q", "npm test"],
    }
    assert perms.revoke_command("pytest -q") and not perms.revoke_command("pytest -q")
    assert perms.commands() == ["npm test"] and perms.folders() == [str(tmp_path / "docs")]


def test_a_broken_or_odd_file_allows_nothing(tmp_path):
    path = tmp_path / "permissions.json"
    path.write_text('{"commands": "rm -rf /"}')
    assert Permissions(path).commands() == []
    path.write_text("not json")
    assert Permissions(path).commands() == [] and not Permissions(path).allows_command("ls")
