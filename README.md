# gh-qa-watch

List new, unanswered questions in the GitHub Discussions of the repositories you follow.

A question is listed once, and only if it is less than 3 days old (`--days`), has at most one reply (`--max-replies`), and has no accepted answer. The newest questions come first. Nothing is ever posted.

## Usage

Requires Python 3.12+ and a logged-in [GitHub CLI](https://cli.github.com/).

```bash
pip install git+https://github.com/AnvitDevadiga/gh-qa-watch
gh-qa-watch pydantic/pydantic pytest-dev/pytest
```

To keep a list of repositories, put one per line in a file (`#` starts a comment):

```bash
gh-qa-watch --repos-file repos.txt
```

Add `--excerpt 200` to see the first 200 characters of each question, or `--json` for output that scripts can read.

Questions already shown are remembered in `~/.local/state/gh-qa-watch/seen.json`; use `--state` to keep that file elsewhere, or `--all` to list them again. The exit status is 1 if a repository could not be read, for example because GitHub did not reply within 15 seconds.
