"""List new, unanswered questions in GitHub Discussions."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_STATE = Path.home() / ".local/state/gh-qa-watch/seen.json"
TIMEOUT = 15  # seconds for one repository
QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    discussions(first: 25, orderBy: {field: CREATED_AT, direction: DESC}) {
      nodes {
        title url bodyText createdAt closed locked isAnswered
        category { isAnswerable }
        comments { totalCount }
      }
    }
  }
}
"""


def fetch(repo: str) -> list[dict[str, Any]] | None:
    """Return the newest discussions of a repository, or None if they cannot be read."""
    owner, _, name = repo.partition("/")
    command = ["gh", "api", "graphql", "-f", f"query={QUERY}"]
    command += ["-f", f"owner={owner}", "-f", f"name={name}"]
    try:
        result = subprocess.run(
            command, check=False, capture_output=True, text=True, timeout=TIMEOUT
        )
        return json.loads(result.stdout)["data"]["repository"]["discussions"]["nodes"]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return None


def is_open_question(discussion: dict[str, Any], since: datetime, max_replies: int) -> bool:
    """Tell whether a discussion is a recent question that still needs an answer."""
    return (
        discussion["category"]["isAnswerable"]
        and not (discussion["isAnswered"] or discussion["closed"] or discussion["locked"])
        and discussion["comments"]["totalCount"] <= max_replies
        and datetime.fromisoformat(discussion["createdAt"]) >= since
    )


def summarize(question: dict[str, Any]) -> dict[str, Any]:
    return {
        "repo": question["repo"],
        "title": question["title"],
        "url": question["url"],
        "created_at": question["createdAt"],
        "replies": question["comments"]["totalCount"],
    }


def excerpt(text: str, length: int) -> str:
    """Return the start of a text on one line, without control characters."""
    line = "".join(char for char in " ".join(text.split()) if char.isprintable())
    return line if len(line) <= length else line[:length].rstrip() + "..."


def load_seen(path: Path) -> set[str]:
    """Read the URLs already shown. Raises ValueError if the file is not a list of URLs."""
    if not path.exists():
        return set()
    urls = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(urls, list) or not all(isinstance(url, str) for url in urls):
        raise ValueError("expected a JSON list of URLs")
    return set(urls)


def save_seen(path: Path, seen: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Replace the file in one step, so that an interrupted run cannot leave half of it.
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(sorted(seen), indent=0), encoding="utf-8")
    temporary.replace(path)


def read_repos(path: Path) -> list[str]:
    """Read one repository per line, ignoring blank lines and # comments."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [repo for line in lines if (repo := line.partition("#")[0].strip())]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gh-qa-watch", description=__doc__)
    parser.add_argument("repos", nargs="*", metavar="OWNER/NAME", help="repository to check")
    parser.add_argument("--days", type=float, default=3, help="maximum age (default: 3)")
    parser.add_argument("--max-replies", type=int, default=1, help="reply limit (default: 1)")
    parser.add_argument("--repos-file", type=Path, help="file with one repository per line")
    parser.add_argument("--json", action="store_true", help="print the questions as JSON")
    parser.add_argument("--all", action="store_true", help="include questions already shown")
    parser.add_argument(
        "--excerpt", type=int, default=0, metavar="N", help="show N characters of the question"
    )
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE, help="file of seen questions")
    args = parser.parse_args(argv)
    repos = args.repos
    if args.repos_file:
        try:
            repos = [*repos, *read_repos(args.repos_file)]
        except (OSError, UnicodeDecodeError) as exc:
            parser.error(f"cannot read {args.repos_file}: {exc}")
    repos = list(dict.fromkeys(repos))
    if not repos:
        parser.error("give at least one repository or --repos-file")

    since = datetime.now(UTC) - timedelta(days=args.days)
    try:
        seen = load_seen(args.state)
    except (OSError, ValueError) as exc:
        parser.error(f"cannot read {args.state}: {exc}")
    questions = []
    failed = []
    with ThreadPoolExecutor(4) as pool:
        for repo, discussions in zip(repos, pool.map(fetch, repos), strict=True):
            if discussions is None:
                failed.append(repo)
                continue
            for discussion in discussions:
                if discussion["url"] in seen and not args.all:
                    continue
                if not is_open_question(discussion, since, args.max_replies):
                    continue
                seen.add(discussion["url"])
                questions.append({"repo": repo, **discussion})

    questions.sort(key=lambda question: question["createdAt"], reverse=True)
    if args.json:
        print(json.dumps([summarize(question) for question in questions], indent=2))
    else:
        for question in questions:
            item = summarize(question)
            print(f"{item['repo']}: {item['title']} ({item['replies']} replies)\n  {item['url']}")
            if args.excerpt > 0 and (text := excerpt(question["bodyText"], args.excerpt)):
                print(f"  {text}")
        if not questions:
            print("No new questions.")
    for repo in failed:
        print(f"Could not read {repo}", file=sys.stderr)
    save_seen(args.state, seen)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
