"""The model's tools: the read-only check, paths and permissions, and running things."""

import shlex
import json
import os
import shutil
import subprocess

import pytest

from maia.permissions import Permissions
from maia.tools import (
    CommandError,
    Workspace,
    call,
    line_kinds,
    read_file,
    run_command,
    split_command,
    why_not_read_only,
)


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("def main():\n    return 1\n")
    (root / "src" / "b.py").write_text("import a\n")
    (root / "data.json").write_text('{"name": "maia", "tags": ["tui"]}\n')
    (root / "big.txt").write_text("".join(f"line {i}\n" for i in range(1, 1001)))
    (root / "blob.bin").write_bytes(b"\0\1\2")
    return root


@pytest.fixture
def outside(tmp_path):
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "secret.txt").write_text("hidden\n")
    return folder


class Asker:
    """Answers permission questions the way a test says, and records them."""

    def __init__(self, answer="deny"):
        self.answer = answer
        self.asked = []

    async def __call__(self, folder, purpose):
        self.asked.append(folder)
        return self.answer


def workspace(root, tmp_path, answer="deny"):
    asker = Asker(answer)
    return Workspace(root, Permissions(tmp_path / "permissions.json"), asker), asker


# ---- the read-only check -------------------------------------------------------------
@pytest.mark.parametrize("argv", [
    ["cat", "a"], ["rg", "-n", "x"], ["jq", ".name", "f.json"], ["sed", "-n", "1,5p", "f"],
    ["sed", "s/a/b/g", "f"], ["find", ".", "-name", "*.py"], ["fd", "-e", "py"],
    ["sort", "-u", "f"], ["uniq", "-c"], ["git", "log", "--oneline"], ["git", "-C", "x", "status"],
    ["git", "branch", "-a"], ["tree", "-L", "2"], ["head", "-n", "5", "f"],
    ["git", "rev-list", "--count", "HEAD"], ["git", "ls-files"], ["git", "shortlog", "-sn"],
    ["git", "diff", "--text"],
    ["uniq", "--", "f"], ["uniq", "-"], ["pwd"], ["echo", "-n", "hi"], ["which", "python"], ["ps", "aux"], ["ps", "-ef"],
    ["ps", "-o", "pid,user", "-C", "sleep"], ["date"], ["date", "-d", "yesterday", "+%F"],
    ["date", "-Iseconds"], ["date", "-r", "f"], ["hostname", "-f"], ["sha256sum", "f"],
    ["git", "tag"], ["git", "tag", "-l", "v*"], ["git", "tag", "-n5", "--sort=-creatordate"],
    ["git", "remote"], ["git", "remote", "-v"], ["git", "remote", "get-url", "origin"],
    ["git", "remote", "show", "-n", "origin"], ["git", "config", "--get", "user.name"],
    ["git", "config", "--global", "--list"], ["git", "config", "get", "user.name"],
    ["git", "stash", "list"], ["git", "stash", "show", "-p"], ["git", "reflog"],
    ["git", "worktree", "list"], ["git", "grep", "-n", "main"], ["git", "cat-file", "-p", "HEAD"],
    ["git", "rev-list", "--filter=blob:none", "HEAD"],
])
def test_read_only_commands_are_allowed(argv):
    assert why_not_read_only(argv) is None


@pytest.mark.parametrize("argv", [
    ["rm", "-rf", "x"], ["awk", "{print}"], ["tee", "f"], ["python", "-c", "1"],
    ["/bin/cat", "f"],  # only the plain name is on the list
    ["sed", "-i", "s/a/b/", "f"], ["sed", "-ni", "p", "f"], ["sed", "--in-place=.bak", "p", "f"],
    ["sed", "--in-pl", "p", "f"], ["sed", "-f", "script.sed", "f"],
    ["sort", "--outp=f"], ["tree", "-Co", "f"], ["tree", "-R", "-H", "."],
    ["rg", "--hostname-bin=sh", "x"], ["git", "diff", "--outp=f"],
    ["uniq", "-", "out"], ["uniq", "in", "--", "-out"], ["strings", "@args"], ["xargs", "rm"], ["env"], ["printenv"], ["ps", "auxe"], ["ps", "e"], ["ps", "aux", "-e"],
    ["date", "-s", "now"], ["date", "-us", "now"], ["date", "--se=now"], ["date", "010100002030"],
    ["hostname", "newname"], ["hostname", "-F", "f"], ["sort", "--files0-from=f"],
    ["wc", "--files0-from=f"], ["git", "tag", "v1"], ["git", "tag", "-d", "v1"],
    ["git", "tag", "-l", "-d", "v1"], ["git", "remote", "add", "x", "url"],
    ["git", "remote", "show", "origin"], ["git", "config", "user.name", "me"],
    ["git", "config", "--unset", "user.name"], ["git", "config", "--get", "--add", "a.b", "c"],
    ["git", "config", "set", "a.b", "c"], ["git", "stash"], ["git", "stash", "pop"],
    ["git", "reflog", "expire", "--all"], ["git", "worktree", "add", "x"],
    ["git", "grep", "-Ovim", "x"], ["git", "grep", "--open-files-in-pager=vim", "x"],
    ["git", "cat-file", "--filters", "HEAD:f"],
    ["find", ".", "-delete"], ["find", ".", "-exec", "rm", "{}", ";"], ["find", ".", "-fprint", "x"],
    ["fd", "-x", "rm"], ["fd", "--exec=rm"], ["rg", "--pre", "sh", "x"], ["sort", "-o", "f", "f"],
    ["sort", "-uo", "f"], ["sort", "--output=f"], ["tree", "-o", "f"], ["file", "-C"],
    ["uniq", "in", "out"], ["git", "push"], ["git", "commit"], ["git", "branch", "-D", "x"],
    ["git", "branch", "new"], ["git", "-c", "core.pager=sh", "log"], ["git", "diff", "--output=f"],
    ["git", "log", "--ext-diff"],
])
def test_commands_that_could_change_something_are_not(argv):
    assert why_not_read_only(argv)


# ---- parsing ---------------------------------------------------------------------------
def words(command):
    return [(p.op, [[w.text for w in s.words] for s in p.stages]) for p in split_command(command)]


def test_split_command_keeps_quotes_and_splits_on_operators():
    assert words("cat 'a b.json' | jq '.x | .y' && ls; pwd || ls") == [
        (";", [["cat", "a b.json"], ["jq", ".x | .y"]]), ("&&", [["ls"]]),
        (";", [["pwd"]]), ("||", [["ls"]]),
    ]
    stage = split_command("cat 'a b.json'")[0].stages[0]
    assert stage.words[1].quoted and not stage.words[0].quoted


@pytest.mark.parametrize("command, expected", [
    ('git log --format="%h %s"', ["git", "log", "--format=%h %s"]),
    (r"find . \( -name a\ b \)", ["find", ".", "(", "-name", "a b", ")"]),
    (r"""grep "say \"hi\"" 'a\b' """, ["grep", 'say "hi"', "a\\b"]),
    ("rg 'foo$' # a comment", ["rg", "foo$"]),
    ('rg "foo$" a#b', ["rg", "foo$", "a#b"]),
    ("head -n 2 \\\n f2", ["head", "-n", "2", "f2"]),
])
def test_words_are_unquoted_like_a_shell_would(command, expected):
    assert words(command) == [(";", [expected])]


def test_lines_are_separate_commands():
    assert words("ls\n\npwd;\ncat a |\n head &&\n ls\n") == [
        (";", [["ls"]]), (";", [["pwd"]]), (";", [["cat", "a"], ["head"]]), ("&&", [["ls"]]),
    ]


@pytest.mark.parametrize("command, out, err", [
    ("ls 2>/dev/null", "out", "null"), ("ls >/dev/null", "null", "err"),
    ("ls 1> /dev/null", "null", "err"), ("ls &>/dev/null", "null", "null"),
    ("ls 2>&1", "out", "out"), ("ls >&2", "err", "err"),
    ("ls >/dev/null 2>&1", "null", "null"), ("ls 2>&1 >/dev/null", "null", "out"),
])
def test_redirects_that_write_nothing(command, out, err):
    stage = split_command(command)[0].stages[0]
    assert (stage.out, stage.err) == (out, err)
    assert [w.text for w in stage.words] == ["ls"]


@pytest.mark.parametrize("command", [
    "cat a > b", "cat a >> b", "ls 2>errors", "ls &> all", "ls >& all", "ls > /dev/null/x",
    "ls >| b", "cat <> a", "cat << end", "ls 3>&1", "ls >&-", "(ls)", "ls &", "ls ;; ls", "",
    "# only a comment", "cat 'open", 'cat "open', "ls |", "| ls", "ls &&", "; ls", "ls >",
    "> /dev/null", "echo $HOME", 'cat "$HOME/x"', "ls $(pwd)", "ls `pwd`", "cat ${X}",
    "cat $'a'", 'cat $"a"',
])
def test_other_shell_syntax_is_refused(command):
    with pytest.raises(CommandError):
        split_command(command)


# ---- running commands -----------------------------------------------------------------
async def test_runs_a_command_in_the_workspace(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "rg -n 'def main' src")
    assert r.ok and r.output == "src/a.py:1:def main():"
    assert r.summary == "ran rg -n 'def main' src (1 line)"


async def test_pipes_connect_commands(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "cat data.json | jq -r .name")
    assert r.output == "maia"


async def test_unquoted_globs_expand_and_quoted_ones_do_not(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    assert (await run_command(ws, "ls src/*.py")).output == "src/a.py\nsrc/b.py"
    r = await run_command(ws, "find src -name '*.py'")
    assert sorted(r.output.splitlines()) == ["src/a.py", "src/b.py"]


async def test_shell_tricks_are_just_text(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "rg '$(touch pwned)' src")  # no shell: nothing runs
    assert not (root / "pwned").exists() and r.output.endswith("[exit code 1]")


async def test_refusals_explain_themselves(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "sed -i s/1/2/ src/a.py")
    assert not r.ok and "sed -i edits files in place" in r.output and "read-only" in r.output
    assert (root / "src" / "a.py").read_text().endswith("return 1\n")
    r = await run_command(ws, "ls && rm data.json")
    assert not r.ok and "rm is not on the read-only list" in r.output
    r = await run_command(ws, "cat data.json > copy")
    assert not r.ok and "nothing can be written" in r.output and not (root / "copy").exists()
    assert (root / "data.json").exists()


@pytest.mark.parametrize("command, output", [
    ("head -n 1 src/a.py && head -n 1 src/b.py", "def main():\nimport a"),
    ("cat nope 2>/dev/null || head -n 1 src/b.py", "import a"),
    ("cat src/b.py || head -n 1 data.json", "import a"),
    ("cat nope 2>/dev/null; head -n 1 src/b.py", "import a"),
    ("cd src && ls", "a.py\nb.py"),
    ("cd src; cat b.py; cd ..; head -n 1 big.txt", "import a\nline 1"),
    ("cd src | cat; ls blob.bin", "blob.bin"),
    ("cd src && ls *.py | head -n 1", "a.py"),
    ("wc -l < big.txt", "1000"),
    ("cat nope 2>&1 | wc -l", "1"),
    ("cat nope |& wc -l", "1"),
    ("cat src/b.py >/dev/null", "(no output)"),
])
async def test_commands_follow_each_other_like_in_a_shell(root, tmp_path, command, output):
    ws, asker = workspace(root, tmp_path)
    r = await run_command(ws, command)
    assert r.ok and r.output == output and asker.asked == []


async def test_a_failed_chain_stops_and_says_so(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "cd nope && cat data.json")
    assert not r.ok and "cd: nope: No such file or directory" in r.output
    assert "maia" not in r.output
    r = await run_command(ws, "wc -l < nope")
    assert not r.ok and "nope: No such file" in r.output
    r = await run_command(ws, "cd src && cat ../dat.json")
    assert not r.ok and "[dat.json was not found. Similar names: data.json" in r.output


@pytest.mark.parametrize("command", [
    "cd {} && cat secret.txt", "cd {}; ls", "cat data.json; cat {}/secret.txt",
    "cat < {}/secret.txt", "cd src && cat ../../elsewhere/secret.txt",
])
async def test_chains_cd_and_input_files_cannot_leave_unasked(root, outside, tmp_path, command):
    ws, asker = workspace(root, tmp_path, "deny")
    r = await run_command(ws, command.format(outside))
    assert asker.asked == [outside] and not r.ok and "hidden" not in r.output


async def test_allowing_cd_once_covers_the_rest_of_the_line(root, outside, tmp_path):
    ws, asker = workspace(root, tmp_path, "once")
    r = await run_command(ws, f"cd {outside} && cat secret.txt && ls")
    assert r.output == "hidden\nsecret.txt" and asker.asked == [outside]
    assert (await run_command(ws, "ls")).output.startswith("big.txt")  # back in the project


async def test_commands_that_read_no_files_never_ask(root, tmp_path):
    ws, asker = workspace(root, tmp_path, "deny")
    r = await run_command(ws, "echo /etc/hosts && basename /etc/hosts && pwd")
    assert r.output == f"/etc/hosts\nhosts\n{root}" and asker.asked == []


async def test_a_home_path_is_expanded(root, tmp_path, monkeypatch):
    ws, asker = workspace(root, tmp_path, "once")
    monkeypatch.setenv("HOME", str(root))
    assert (await run_command(ws, "head -n 1 ~/src/b.py")).output == "import a"
    assert (await run_command(ws, "echo '~'")).output == "~"


@pytest.mark.parametrize("command", [
    "git log --oneline", "git diff", "git show HEAD", "git blame f", "git grep one",
    "git stash list", "git stash show -p", "git reflog", "git reflog show -n 1",
    "git tag -l", "git remote -v", "git config --get user.name", "git ls-tree HEAD",
    "git worktree list", "git for-each-ref", "git cat-file -p HEAD",
])
async def test_each_git_command_runs_with_the_added_options(root, tmp_path, command):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                        *args], cwd=repo, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.name", "t")
    (repo / "f").write_text("one\n")
    git("add", "f")
    git("commit", "-qm", "first")
    (repo / "f").write_text("one\ntwo\n")
    git("stash", "-q")
    ws, _ = workspace(repo, tmp_path)
    r = await run_command(ws, command)
    assert r.ok, r.output


async def test_a_glob_cannot_smuggle_in_a_flag(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    (root / "src" / "-delete").write_text("")
    r = await run_command(ws, "cd src && find . *")
    assert not r.ok and "find -delete" in r.output and (root / "src" / "a.py").exists()


@pytest.mark.parametrize("command", [
    "sed -n 'wmade' data.json", "sed -n 'w made' data.json", "sed -e'wmade' data.json",
    "sed 's/a/b/w made' data.json", "sed 's/.*/touch made/;e' data.json",
    "sed '1e touch made' data.json", "sed '1r big.txt' data.json",
])
async def test_sed_scripts_cannot_write_run_or_read_other_files(root, tmp_path, command):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, command)
    assert not r.ok and "read-only mode" in r.output
    assert not (root / "made").exists()


@pytest.mark.parametrize("option", ["-f{}", "-nf{}", "--file={}"])
async def test_a_path_joined_to_an_option_asks_too(root, outside, tmp_path, option):
    ws, asker = workspace(root, tmp_path, "deny")
    r = await run_command(ws, f"grep {option.format(outside / 'secret.txt')} data.json")
    assert asker.asked == [outside] and not r.ok


async def test_errors_and_exit_codes_reach_the_model(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "cat nope.txt")
    assert not r.ok and "[stderr]" in r.output and "[exit code 1]" in r.output
    assert r.summary.endswith("(exit 1)")


async def test_long_output_is_capped(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    (root / "huge.txt").write_text("x" * 50 + "\n" * 1 + ("y" * 99 + "\n") * 2000)
    r = await run_command(ws, "cat huge.txt")
    assert len(r.output) < 13000 and "more characters not shown" in r.output


async def test_a_slow_command_is_stopped(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "tail -f data.json", timeout=0.5)
    assert not r.ok and "took longer than" in r.output


async def test_a_missing_program_is_reported(root, tmp_path, monkeypatch):
    ws, _ = workspace(root, tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    r = await run_command(ws, "jq . data.json")
    assert not r.ok and "not installed" in r.output


async def test_git_never_pages_or_runs_diff_programs(root, tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    ws, _ = workspace(root, tmp_path)
    r = await run_command(ws, "git status")
    assert "not a git repository" in r.output  # ran, without a pager hanging


# ---- reaching outside the workspace -----------------------------------------------------
async def test_outside_paths_ask_and_a_denial_reaches_the_model(root, outside, tmp_path):
    ws, asker = workspace(root, tmp_path, "deny")
    r = await run_command(ws, f"cat {outside}/secret.txt")
    assert asker.asked == [outside] and not r.ok and "did not allow" in r.output
    r = await read_file(ws, str(outside / "secret.txt"))
    assert not r.ok and "hidden" not in r.output


async def test_allowing_once_asks_again_next_time(root, outside, tmp_path):
    ws, asker = workspace(root, tmp_path, "once")
    assert (await run_command(ws, f"cat {outside}/secret.txt")).output == "hidden"
    await run_command(ws, f"cat {outside}/secret.txt")
    assert len(asker.asked) == 2
    assert ws.permissions.folders() == []


async def test_always_is_remembered_across_sessions(root, outside, tmp_path):
    ws, asker = workspace(root, tmp_path, "always")
    assert (await read_file(ws, str(outside / "secret.txt"))).ok
    later, asker2 = workspace(root, tmp_path, "deny")  # a new session, same file
    assert (await run_command(later, f"cat {outside}/secret.txt")).output == "hidden"
    assert asker2.asked == []
    assert json.loads((tmp_path / "permissions.json").read_text()) == {"read_folders": [str(outside)]}


async def test_dot_dot_and_symlinks_cannot_sneak_out(root, outside, tmp_path):
    ws, asker = workspace(root, tmp_path, "deny")
    os.symlink(outside / "secret.txt", root / "link.txt")
    for command in ("cat link.txt", "cat src/../../elsewhere/secret.txt", "cat ~/../../etc/hostname"):
        r = await run_command(ws, command)
        assert not r.ok and "did not allow" in r.output, command
    assert not (await read_file(ws, "link.txt")).ok


async def test_search_patterns_are_not_mistaken_for_paths(root, tmp_path):
    ws, asker = workspace(root, tmp_path, "deny")
    await run_command(ws, "rg -n 'return' src")
    await run_command(ws, "cat data.json | jq '.tags[0]'")
    assert asker.asked == []


# ---- read_file -------------------------------------------------------------------------
async def test_read_file_numbers_lines_and_comes_in_parts(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await read_file(ws, "big.txt")
    assert r.output.startswith("big.txt (lines 1-400 of 1000)\n  1| line 1\n")
    assert r.output.endswith("[600 more lines: read from line 401]")
    r = await read_file(ws, "big.txt", 998)
    assert r.output == "big.txt (lines 998-1000 of 1000)\n 998| line 998\n 999| line 999\n1000| line 1000"
    assert r.summary == "read big.txt (lines 998-1000 of 1000)"


async def test_read_file_refuses_what_it_cannot_show(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    assert "binary" in (await read_file(ws, "blob.bin")).output
    assert "folder" in (await read_file(ws, "src")).output
    assert "not found" in (await read_file(ws, "nope.py")).output
    assert "only 1000 lines" in (await read_file(ws, "big.txt", 2000)).output


# ---- dispatch --------------------------------------------------------------------------
async def test_call_dispatches_and_checks_arguments(root, tmp_path):
    ws, _ = workspace(root, tmp_path)
    r = await call(ws, "read_file", json.dumps({"path": "src/b.py"}))
    assert r.output == "src/b.py (lines 1-1 of 1)\n1| import a"
    assert "not a JSON object" in (await call(ws, "read_file", "{oops")).output
    assert "no tool called" in (await call(ws, "write_file", "{}")).output
    assert "bad arguments" in (await call(ws, "read_file", '{"path": "big.txt", "start_line": "x"}')).summary


# ---- when a name doesn't match --------------------------------------------------------
@pytest.fixture
def notes(root):
    (root / "personal" / "notes").mkdir(parents=True)
    (root / "personal" / "book-club-member-list.md").write_text("# Book club\n- Sam\n")
    (root / "personal" / "food.md").write_text("pasta\n")
    (root / "personal" / "notes" / "Garden_Plan.txt").write_text("go\n")
    (root / ".git").mkdir()
    (root / ".git" / "book-club-member-list.md").write_text("not this one\n")
    return root


@pytest.mark.parametrize("asked", [
    "personal/book club member list", "personal/Book Club Member List.md", "personal/book_club_member_list",
    "personal/bookclub memberlist", "book club member list",
])
async def test_a_name_that_is_close_suggests_the_real_file(notes, tmp_path, asked):
    ws, _ = workspace(notes, tmp_path)
    r = await read_file(ws, asked)
    assert not r.ok and "Similar names: personal/book-club-member-list.md" in r.output
    assert ".git" not in r.output


async def test_a_missing_file_in_a_command_gets_suggestions_too(notes, tmp_path):
    ws, _ = workspace(notes, tmp_path)
    r = await run_command(ws, "cat personal/notes/garden-plan.txt")
    assert "Similar names: personal/notes/Garden_Plan.txt" in r.output


async def test_nothing_similar_says_how_to_search(notes, tmp_path):
    ws, _ = workspace(notes, tmp_path)
    r = await read_file(ws, "personal/tax return 2025")
    assert "Nothing with a similar name nearby" in r.output and "fd -i" in r.output


def test_the_model_is_told_to_search_before_giving_up(root):
    from maia.tools import system_prompt

    text = system_prompt(root)
    assert "don't give up" in text and "fd -i" in text and "find" in text


@pytest.mark.parametrize("line", [
    "gh pr list --state open --json number,title,createdAt,url --limit 100", "gh issue list --repo me/app",
    "gh issue view 3 -R me/app --comments", "gh pr checks 5", "gh search prs --author @me", "gh project item-list 4 --owner me",
    "gh pr view https://github.com/me/app/pull/5", "gh issue list --search 'assignee:@me is:open'"])
def test_gh_commands_that_read_are_allowed(line):
    assert why_not_read_only(shlex.split(line)) is None


@pytest.mark.parametrize("line", [
    "gh", "gh pr", "gh pr merge 5", "gh pr close 5", "gh issue create -t x", "gh issue delete 3", "gh repo delete me/app",
    "gh pr --repo me/app merge 5", "gh -R me/app pr list", "gh auth token", "gh auth status --show-token",
    "gh api repos/me/app -X DELETE", "gh api user", "gh release download v1", "gh run rerun 1", "gh secret list",
    "gh alias set x y", "gh extension install a/b", "gh project item-delete 4", "gh pr view 5 --web", "gh pr view 5 -cw",
    "gh pr list -R evil.example/a/b", "gh pr list --repo=evil.example/a/b", "gh pr list -Revil.example/a/b",
    "gh pr view https://evil.example/a/b/pull/1", "gh pr list -R git@evil.example:a/b", "gh repo view evil.example/a/b"])
def test_other_gh_commands_ask(line):
    assert why_not_read_only(shlex.split(line))


@pytest.mark.parametrize("line, kinds", [
    ("gh issue comment 3 -R me/app --body 'See https://x.org/a and me@x.org: ok'", {"comment"}), ("gh pr comment 5 -b hi", {"comment"}),
    ("gh issue close 3 --reason 'not planned'", {"close"}), ("gh issue reopen 3 --repo=me/app", {"close"}), ("gh pr close 5", {"close"}),
    ("gh issue close 3 -c Done", {"close", "comment"}), ("gh issue close 3 && gh issue view 3 | head -5", {"close"}),
    ("gh issue close 3 && gh issue comment 4 -b x", {"close", "comment"}),
    # anything else is asked about as before
    ("gh issue comment 3 -F ~/.ssh/id_rsa", set()), ("gh issue comment 3 --body-file x", set()), ("gh issue comment 3 --delete-last --yes", set()),
    ("gh issue comment 3 --edit-last -b x", set()), ("gh issue comment 3", set()), ("gh pr close 5 --delete-branch", set()), ("gh pr close 5 -d", set()),
    ("gh issue comment 3 -b x -R evil.example/a/b", set()), ("gh issue comment https://evil.example/a/b/issues/1 -b x", set()),
    ("gh issue comment 3 -b \"$(cat key)\"", set()), ("gh issue close 3; rm x", set()), ("gh issue close 3 > out", set()),
    ("gh issue close 3 4", set()), ("gh issue delete 3", set()), ("gh pr merge 5", set()), ("gh issue view 3", set())])
def test_what_always_covers_for_gh(line, kinds):
    assert line_kinds(line) == kinds


async def test_always_covers_the_next_comment_too(root, tmp_path, monkeypatch):
    seen, asked = tmp_path / "seen", []
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "gh"
    fake.write_text(f'#!/bin/sh\necho "$@" >> {seen}\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")

    async def approve(command, danger):
        asked.append(command)
        return "always", command
    ws = Workspace(root, Permissions(tmp_path / "kinds.json"), approve=approve)
    ws.run_any = True
    for line in ("gh issue comment 3 -b 'first one'", "gh pr comment 8 -R me/app --body 'something else'"):
        assert (await run_command(ws, line)).ok
    assert len(asked) == 1 and seen.read_text().count("\n") == 2 and ws.permissions.commands() == []
    await run_command(ws, "gh issue comment 3 -F secret.txt")
    assert len(asked) == 2
    assert ws.permissions.revoke_kind("comment")
    await run_command(ws, "gh issue comment 3 -b again")
    assert len(asked) == 3
