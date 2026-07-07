import httpx

from config import get_settings

_API_BASE = "https://api.github.com"
_TIMEOUT_SECONDS = 10
_MAX_BODY_CHARS = 1500

_NOT_CONFIGURED = (
    "GitHub is not configured. Set GITHUB_TOKEN in .env (a personal access token with repo "
    "read + issues write, from https://github.com/settings/tokens)."
)


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _resolve_repo(repo: str) -> str:
    return repo or get_settings().github_default_repo


def _truncate(text: str) -> str:
    text = text or ""
    if len(text) > _MAX_BODY_CHARS:
        return text[:_MAX_BODY_CHARS] + "\n[truncated]"
    return text


async def _request(method: str, path: str, token: str, **kwargs) -> httpx.Response:
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        resp = await client.request(method, f"{_API_BASE}{path}", headers=_headers(token), **kwargs)
    resp.raise_for_status()
    return resp


async def github_list_prs(repo: str = "") -> str:
    settings = get_settings()
    if not settings.github_token:
        return _NOT_CONFIGURED
    repo = _resolve_repo(repo)
    if not repo:
        return "No repo given and no GITHUB_DEFAULT_REPO configured — pass owner/name."
    try:
        resp = await _request("GET", f"/repos/{repo}/pulls?state=open", settings.github_token)
    except httpx.HTTPError as e:
        return f"GitHub error: {e}"
    prs = resp.json()
    if not prs:
        return f"No open pull requests in {repo}."
    return "\n".join(
        f"#{p['number']} {p['title']} — by {p['user']['login']}, {p['head']['ref']} → {p['base']['ref']}"
        for p in prs
    )


async def github_get_pr(repo: str = "", number: int = 0) -> str:
    settings = get_settings()
    if not settings.github_token:
        return _NOT_CONFIGURED
    repo = _resolve_repo(repo)
    if not repo:
        return "No repo given and no GITHUB_DEFAULT_REPO configured — pass owner/name."
    try:
        resp = await _request("GET", f"/repos/{repo}/pulls/{number}", settings.github_token)
    except httpx.HTTPError as e:
        return f"GitHub error: {e}"
    p = resp.json()
    lines = [
        f"PR #{p['number']}: {p['title']}",
        f"Author: {p['user']['login']}  State: {p['state']}"
        + ("  (merged)" if p.get("merged") else "")
        + ("  (draft)" if p.get("draft") else ""),
        f"Branch: {p['head']['ref']} → {p['base']['ref']}",
        f"Changes: +{p['additions']} −{p['deletions']} across {p['changed_files']} files",
    ]
    if p.get("body"):
        lines.append(f"\n{_truncate(p['body'])}")
    return "\n".join(lines)


async def github_list_issues(repo: str = "", state: str = "open") -> str:
    settings = get_settings()
    if not settings.github_token:
        return _NOT_CONFIGURED
    repo = _resolve_repo(repo)
    if not repo:
        return "No repo given and no GITHUB_DEFAULT_REPO configured — pass owner/name."
    try:
        resp = await _request("GET", f"/repos/{repo}/issues?state={state}", settings.github_token)
    except httpx.HTTPError as e:
        return f"GitHub error: {e}"
    # The issues endpoint returns PRs too — filter them out.
    issues = [i for i in resp.json() if "pull_request" not in i]
    if not issues:
        return f"No {state} issues in {repo}."
    return "\n".join(f"#{i['number']} [{i['state']}] {i['title']} — by {i['user']['login']}" for i in issues)


async def github_create_issue(title: str, body: str = "", repo: str = "") -> str:
    settings = get_settings()
    if not settings.github_token:
        return _NOT_CONFIGURED
    repo = _resolve_repo(repo)
    if not repo:
        return "No repo given and no GITHUB_DEFAULT_REPO configured — pass owner/name."
    try:
        resp = await _request(
            "POST", f"/repos/{repo}/issues", settings.github_token,
            json={"title": title, "body": body},
        )
    except httpx.HTTPError as e:
        return f"GitHub error: {e}"
    issue = resp.json()
    return f"Issue #{issue['number']} created in {repo}: {issue['html_url']}"
