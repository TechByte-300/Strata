"""GitHub-backed Skills Library for Strata (SSRF-safe, traversal-safe, size-bounded SKILL.md packs)."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

GITHUB_API = "https://api.github.com"
RAW_GITHUB = "https://raw.githubusercontent.com"
MAX_SKILL_BYTES = 256 * 1024  # 256 KB max per SKILL.md

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9_./-]+$")
_SKILL_ID_RE = re.compile(r"^[a-zA-Z0-9._-]{1,96}$")

# Curated open-source GitHub repositories containing real SKILL.md developer/agent skills
CURATED_REPOS: list[dict[str, Any]] = [
    {
        "repo": "anthropics/skills",
        "name": "Anthropic Official Skills",
        "description": "Official collection of SKILL.md workflows for software engineering, documents, testing, and automation.",
        "tags": ["official", "engineering", "workflows"],
        "url": "https://github.com/anthropics/skills",
    },
    {
        "repo": "vercel-labs/agent-skills",
        "name": "Vercel Labs Agent Skills",
        "description": "React, Next.js, TypeScript, Web UI guidelines, and production deployment best-practice skills.",
        "tags": ["frontend", "react", "typescript"],
        "url": "https://github.com/vercel-labs/agent-skills",
    },
    {
        "repo": "huggingface/skills",
        "name": "Hugging Face ML Skills",
        "description": "Machine learning, Transformers, datasets, evaluation, and model training SKILL.md packs.",
        "tags": ["ml", "python", "huggingface"],
        "url": "https://github.com/huggingface/skills",
    },
    {
        "repo": "obra/superpowers",
        "name": "Superpowers Dev Skills",
        "description": "Battle-tested engineering skills: systematic debugging, TDD, architecture planning, and verification.",
        "tags": ["debugging", "tdd", "architecture"],
        "url": "https://github.com/obra/superpowers",
    },
    {
        "repo": "openai/skills",
        "name": "OpenAI Codex Skills",
        "description": "Reusable developer skills for code generation, refactoring, CI diagnostics, and repo operations.",
        "tags": ["coding", "devops", "codex"],
        "url": "https://github.com/openai/skills",
    },
    {
        "repo": "ComposioHQ/awesome-claude-skills",
        "name": "Awesome Agent Skills",
        "description": "Community-curated directory of developer, DevOps, security, and productivity SKILL.md repositories.",
        "tags": ["community", "directory", "devops"],
        "url": "https://github.com/ComposioHQ/awesome-claude-skills",
    },
]


def get_skills_dir(skills_dir: str | Path | None = None) -> Path:
    if skills_dir is not None:
        return Path(skills_dir).expanduser().resolve()
    env_dir = os.environ.get("STRATA_SKILLS_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.home() / ".strata" / "skills").resolve()


def _resolve_skill_dir(root: Path, skill_id: str) -> Path:
    """Strictly resolve a skill directory inside `root`, blocking any path traversal."""
    sid = str(skill_id or "").strip()
    if not sid or sid in (".", "..") or ".." in sid or not _SKILL_ID_RE.match(sid):
        raise ValueError(f"Invalid skill_id: {skill_id!r}")
    target = (root / sid).resolve()
    if root not in target.parents:
        raise ValueError(f"Skill path escapes skills directory: {skill_id!r}")
    return target


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Strata-Desktop/1.0",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip().lower()).strip("-._")
    slug = slug.replace("..", "-")
    return slug[:72] or f"skill-{int(time.time())}"


def parse_skill_markdown(raw_text: str, fallback_name: str = "Untitled Skill") -> dict[str, Any]:
    """Parse SKILL.md optional YAML frontmatter and return {name, description, tags, body}."""
    text = raw_text.lstrip("\ufeff")
    meta: dict[str, Any] = {}
    body = text

    if text.startswith("---"):
        lines = text.splitlines()
        end_idx = None
        for idx in range(1, min(len(lines), 80)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is not None:
            fm_lines = lines[1:end_idx]
            body = "\n".join(lines[end_idx + 1 :]).strip()
            for line in fm_lines:
                if ":" not in line or line.startswith(" ") or line.startswith("\t"):
                    continue
                k, v = line.split(":", 1)
                key = k.strip().lower()
                val = v.strip().strip('"').strip("'")
                if key == "tags":
                    cleaned = val.strip("[]")
                    meta["tags"] = [t.strip().strip('"').strip("'") for t in cleaned.split(",") if t.strip()]
                elif val:
                    meta[key] = val

    name = str(meta.get("name") or "").strip()
    if not name:
        for line in body.splitlines():
            s = line.strip()
            if s.startswith("# "):
                name = s[2:].strip()
                break
    if not name:
        name = fallback_name

    description = str(meta.get("description") or "").strip()
    if not description:
        for line in body.splitlines():
            s = line.strip()
            if s and not s.startswith("#") and not s.startswith("```"):
                description = s[:220]
                break

    tags = meta.get("tags") if isinstance(meta.get("tags"), list) else []
    return {
        "name": name,
        "description": description or "Imported SKILL.md instructions",
        "tags": [str(t) for t in tags[:6]],
        "body": body.strip() or text.strip(),
    }


def parse_github_target(source: str) -> dict[str, Any]:
    """Parse owner/repo, GitHub repo/tree/blob URL, or raw.githubusercontent.com URL."""
    src = source.strip()
    if not src:
        raise ValueError("GitHub URL or owner/repo is required")

    # Shorthand: owner/repo or owner/repo/path/to/skill
    if not src.startswith("http://") and not src.startswith("https://"):
        parts = [p for p in src.strip("/").split("/") if p]
        if len(parts) < 2:
            raise ValueError("Expected 'owner/repo' or full GitHub URL")
        owner, repo = parts[0], parts[1].removesuffix(".git")
        if not _REPO_RE.match(f"{owner}/{repo}"):
            raise ValueError("Invalid GitHub owner/repo identifier")
        subpath = "/".join(parts[2:]) if len(parts) > 2 else ""
        if ".." in subpath.split("/"):
            raise ValueError("Path traversal is not allowed in skill subpath")
        return {
            "kind": "file" if subpath.lower().endswith(".md") else "repo",
            "owner": owner,
            "repo": repo,
            "branch": None,
            "subpath": subpath,
            "raw_url": None,
        }

    parsed = urlparse(src)
    if parsed.scheme != "https":
        raise ValueError("Only https:// GitHub URLs are supported")
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if any(p == ".." for p in parts):
        raise ValueError("Path traversal is not allowed in GitHub URL")

    if host == "raw.githubusercontent.com":
        if len(parts) < 4:
            raise ValueError("Invalid raw.githubusercontent.com URL")
        owner, repo, branch = parts[0], parts[1], parts[2]
        if not _REPO_RE.match(f"{owner}/{repo}") or not _BRANCH_RE.match(branch):
            raise ValueError("Invalid raw.githubusercontent.com repository or branch")
        subpath = "/".join(parts[3:])
        return {
            "kind": "file",
            "owner": owner,
            "repo": repo,
            "branch": branch,
            "subpath": subpath,
            "raw_url": f"{RAW_GITHUB}/{owner}/{repo}/{branch}/{subpath}",
        }

    if host not in ("github.com", "www.github.com"):
        raise ValueError("Only github.com and raw.githubusercontent.com URLs are supported")

    if len(parts) < 2:
        raise ValueError("GitHub URL must include owner/repo")

    owner = parts[0]
    repo = parts[1].removesuffix(".git")
    if not _REPO_RE.match(f"{owner}/{repo}"):
        raise ValueError("Invalid GitHub owner/repo identifier")
    branch: str | None = None
    subpath = ""
    kind = "repo"

    if len(parts) >= 4 and parts[2] in ("blob", "tree"):
        branch = parts[3]
        if not _BRANCH_RE.match(branch):
            raise ValueError("Invalid GitHub branch name")
        subpath = "/".join(parts[4:])
        if parts[2] == "blob" or subpath.lower().endswith(".md"):
            kind = "file"

    return {
        "kind": kind,
        "owner": owner,
        "repo": repo,
        "branch": branch,
        "subpath": subpath,
        "raw_url": None,
    }


def list_installed_skills(skills_dir: str | Path | None = None) -> list[dict[str, Any]]:
    root = get_skills_dir(skills_dir)
    if not root.exists():
        return []

    items: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        skill_md = entry / "SKILL.md"
        meta_path = entry / "meta.json"
        if not skill_md.exists():
            continue
        try:
            raw_content = skill_md.read_text(encoding="utf-8")
        except OSError:
            continue

        meta: dict[str, Any] = {}
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}

        parsed = parse_skill_markdown(raw_content, fallback_name=entry.name)
        items.append(
            {
                "id": meta.get("id") or entry.name,
                "name": meta.get("name") or parsed["name"],
                "description": meta.get("description") or parsed["description"],
                "tags": meta.get("tags") or parsed["tags"],
                "enabled": bool(meta.get("enabled", True)),
                "source_repo": meta.get("source_repo"),
                "source_path": meta.get("source_path"),
                "source_url": meta.get("source_url"),
                "raw_url": meta.get("raw_url"),
                "branch": meta.get("branch"),
                "stars": meta.get("stars"),
                "installed_at": meta.get("installed_at", 0),
                "updated_at": meta.get("updated_at", 0),
                "content": raw_content,
                "body": parsed["body"],
                "local_path": str(skill_md),
            }
        )

    items.sort(key=lambda x: x.get("installed_at", 0), reverse=True)
    return items


def _save_skill_files(
    *,
    skills_dir: Path,
    skill_id: str,
    raw_content: str,
    meta: dict[str, Any],
) -> dict[str, Any]:
    target_dir = _resolve_skill_dir(skills_dir, skill_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "SKILL.md").write_text(raw_content, encoding="utf-8")
    (target_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    parsed = parse_skill_markdown(raw_content, fallback_name=meta.get("name") or skill_id)
    return {
        **meta,
        "content": raw_content,
        "body": parsed["body"],
        "local_path": str(target_dir / "SKILL.md"),
    }


def create_local_skill(
    *,
    name: str,
    description: str,
    content: str,
    tags: list[str] | None = None,
    skills_dir: str | Path | None = None,
) -> dict[str, Any]:
    root = get_skills_dir(skills_dir)
    root.mkdir(parents=True, exist_ok=True)

    clean_name = name.strip()
    clean_body = content.strip()
    if not clean_name or not clean_body:
        raise ValueError("Skill name and markdown content are required")
    if len(clean_body.encode("utf-8")) > MAX_SKILL_BYTES:
        raise ValueError(f"Skill content exceeds {MAX_SKILL_BYTES // 1024} KB limit")

    skill_id = _slugify(clean_name)
    if (root / skill_id).exists():
        skill_id = f"{skill_id}-{int(time.time()) % 10000}"

    if not clean_body.startswith("---"):
        tag_str = ", ".join(tags or ["local"])
        raw_md = (
            f"---\n"
            f"name: {clean_name}\n"
            f"description: {(description or clean_name).strip()}\n"
            f"tags: [{tag_str}]\n"
            f"---\n\n"
            f"{clean_body}\n"
        )
    else:
        raw_md = clean_body

    now = time.time()
    meta = {
        "id": skill_id,
        "name": clean_name,
        "description": (description or parse_skill_markdown(raw_md, clean_name)["description"]).strip(),
        "tags": tags or ["local"],
        "enabled": True,
        "source_repo": None,
        "source_path": None,
        "source_url": None,
        "raw_url": None,
        "branch": None,
        "stars": None,
        "installed_at": now,
        "updated_at": now,
    }
    return _save_skill_files(skills_dir=root, skill_id=skill_id, raw_content=raw_md, meta=meta)


def toggle_installed_skill(
    skill_id: str,
    enabled: bool,
    skills_dir: str | Path | None = None,
) -> dict[str, Any]:
    root = get_skills_dir(skills_dir)
    try:
        entry = _resolve_skill_dir(root, skill_id)
    except ValueError as exc:
        raise FileNotFoundError(f"Skill not found: {skill_id}") from exc
    meta_path = entry / "meta.json"
    skill_md = entry / "SKILL.md"
    if not skill_md.exists():
        raise FileNotFoundError(f"Skill not found: {skill_id}")

    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"id": skill_id}
    meta["enabled"] = bool(enabled)
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    raw_content = skill_md.read_text(encoding="utf-8")
    parsed = parse_skill_markdown(raw_content, fallback_name=skill_id)
    return {
        "id": skill_id,
        "name": meta.get("name") or parsed["name"],
        "description": meta.get("description") or parsed["description"],
        "tags": meta.get("tags") or parsed["tags"],
        "enabled": bool(meta["enabled"]),
        "source_repo": meta.get("source_repo"),
        "source_path": meta.get("source_path"),
        "source_url": meta.get("source_url"),
        "raw_url": meta.get("raw_url"),
        "content": raw_content,
        "body": parsed["body"],
    }


def delete_installed_skill(skill_id: str, skills_dir: str | Path | None = None) -> bool:
    root = get_skills_dir(skills_dir)
    try:
        target = _resolve_skill_dir(root, skill_id)
    except ValueError:
        return False
    if not target.exists():
        return False
    shutil.rmtree(target, ignore_errors=True)
    return True


async def search_github_skills(
    query: str = "",
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Search curated library + live GitHub repositories for SKILL.md skill packs."""
    q = query.strip()
    q_low = q.lower()

    curated_matches = [
        {**item, "curated": True}
        for item in CURATED_REPOS
        if not q_low
        or q_low in item["repo"].lower()
        or q_low in item["name"].lower()
        or q_low in item["description"].lower()
        or any(q_low in tag.lower() for tag in item["tags"])
    ]

    github_results: list[dict[str, Any]] = []
    github_error: str | None = None
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=12.0, follow_redirects=False)

    try:
        if q:
            search_q = f"{q} skill OR skills OR SKILL.md in:name,description,topics"
        else:
            search_q = "agent-skills OR claude-skills OR SKILL.md in:name,description,topics stars:>50"
        resp = await client.get(
            f"{GITHUB_API}/search/repositories",
            params={"q": search_q, "sort": "stars", "order": "desc", "per_page": 18},
            headers=_github_headers(),
        )
        if resp.status_code == 200:
            payload = resp.json()
            seen = {c["repo"].lower() for c in curated_matches}
            for repo in payload.get("items", []):
                full_name = repo.get("full_name") or ""
                if not full_name or not _REPO_RE.match(full_name):
                    continue
                if full_name.lower() in seen:
                    for c in curated_matches:
                        if c["repo"].lower() == full_name.lower():
                            c["stars"] = repo.get("stargazers_count")
                            c["default_branch"] = repo.get("default_branch") or "main"
                    continue
                seen.add(full_name.lower())
                github_results.append(
                    {
                        "repo": full_name,
                        "name": repo.get("name") or full_name,
                        "description": repo.get("description") or "GitHub skill repository",
                        "tags": (repo.get("topics") or [])[:5],
                        "stars": repo.get("stargazers_count", 0),
                        "default_branch": repo.get("default_branch") or "main",
                        "url": f"https://github.com/{full_name}",
                        "curated": False,
                    }
                )
        else:
            github_error = f"GitHub API returned {resp.status_code}"
    except Exception as exc:
        github_error = str(exc)
    finally:
        if own_client:
            await client.aclose()

    return {
        "query": q,
        "curated": curated_matches,
        "github": github_results,
        "error": github_error,
    }


async def inspect_github_source(
    source: str,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Inspect a GitHub repo or SKILL.md URL and list all installable skills found inside."""
    target = parse_github_target(source)
    owner = target["owner"]
    repo = target["repo"]
    branch = target["branch"]
    subpath = target["subpath"].strip("/")
    full_repo = f"{owner}/{repo}"

    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=15.0, follow_redirects=False)

    try:
        repo_meta: dict[str, Any] = {
            "repo": full_repo,
            "description": "",
            "stars": None,
            "default_branch": branch or "main",
            "url": f"https://github.com/{full_repo}",
        }

        if target["kind"] == "file":
            if not branch:
                r_meta = await client.get(f"{GITHUB_API}/repos/{full_repo}", headers=_github_headers())
                if r_meta.status_code == 200:
                    rj = r_meta.json()
                    branch = rj.get("default_branch") or "main"
                    repo_meta["description"] = rj.get("description") or ""
                    repo_meta["stars"] = rj.get("stargazers_count")
                    repo_meta["default_branch"] = branch
                else:
                    branch = "main"
            raw_url = f"{RAW_GITHUB}/{full_repo}/{branch}/{subpath}"
            r_file = await client.get(raw_url, headers={"User-Agent": "Strata-Desktop/1.0"})
            r_file.raise_for_status()
            if len(r_file.content) > MAX_SKILL_BYTES:
                raise ValueError(f"Skill file exceeds {MAX_SKILL_BYTES // 1024} KB limit")
            parsed = parse_skill_markdown(r_file.text, fallback_name=Path(subpath).parent.name or repo)
            return {
                "repo": repo_meta,
                "skills": [
                    {
                        "name": parsed["name"],
                        "description": parsed["description"],
                        "tags": parsed["tags"],
                        "path": subpath,
                        "branch": branch,
                        "raw_url": raw_url,
                        "source_url": f"https://github.com/{full_repo}/blob/{branch}/{subpath}",
                        "preview": r_file.text[:1800],
                    }
                ],
            }

        # Repo or directory: fetch repo info + recursive git tree in one call
        r_meta = await client.get(f"{GITHUB_API}/repos/{full_repo}", headers=_github_headers())
        if r_meta.status_code == 200:
            rj = r_meta.json()
            branch = branch or rj.get("default_branch") or "main"
            repo_meta["description"] = rj.get("description") or ""
            repo_meta["stars"] = rj.get("stargazers_count")
            repo_meta["default_branch"] = branch
        else:
            branch = branch or "main"

        r_tree = await client.get(
            f"{GITHUB_API}/repos/{full_repo}/git/trees/{branch}",
            params={"recursive": "1"},
            headers=_github_headers(),
        )
        r_tree.raise_for_status()
        tree = r_tree.json().get("tree", [])

        skill_paths: list[str] = []
        fallback_md: list[str] = []
        for node in tree:
            if node.get("type") != "blob":
                continue
            p = str(node.get("path") or "")
            if ".." in p.split("/"):
                continue
            if subpath and not (p == subpath or p.startswith(subpath + "/")):
                continue
            fname = Path(p).name.lower()
            if fname == "skill.md":
                skill_paths.append(p)
            elif fname.endswith(".md") and (
                p.lower().startswith("skills/")
                or "/skills/" in p.lower()
                or p.lower().startswith("prompts/")
                or p.lower().startswith(".cursor/rules/")
            ):
                if fname != "readme.md":
                    fallback_md.append(p)

        chosen = skill_paths if skill_paths else fallback_md[:40]
        if not chosen:
            raise ValueError(
                f"No SKILL.md files found in {full_repo}" + (f"/{subpath}" if subpath else "")
            )

        discovered: list[dict[str, Any]] = []
        for p in chosen[:80]:
            parts = p.split("/")
            inferred_name = parts[-2] if (len(parts) >= 2 and Path(p).name.lower() == "skill.md") else Path(p).stem
            inferred_name = inferred_name.replace("-", " ").replace("_", " ").strip().title() or repo
            discovered.append(
                {
                    "name": inferred_name,
                    "description": f"{full_repo} · {p}",
                    "tags": [owner],
                    "path": p,
                    "branch": branch,
                    "raw_url": f"{RAW_GITHUB}/{full_repo}/{branch}/{p}",
                    "source_url": f"https://github.com/{full_repo}/blob/{branch}/{p}",
                }
            )

        return {"repo": repo_meta, "skills": discovered}
    finally:
        if own_client:
            await client.aclose()


async def install_github_skill(
    *,
    source_repo: str,
    source_path: str,
    branch: str = "main",
    raw_url: str | None = None,
    stars: int | None = None,
    skills_dir: str | Path | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Download a SKILL.md file strictly from raw.githubusercontent.com (SSRF-proof & size-bounded)."""
    root = get_skills_dir(skills_dir)
    root.mkdir(parents=True, exist_ok=True)

    clean_repo = source_repo.strip().strip("/")
    clean_branch = branch.strip().strip("/") or "main"
    clean_path = source_path.strip().lstrip("/")

    if not _REPO_RE.match(clean_repo):
        raise ValueError("Invalid GitHub repository format (expected 'owner/repo')")
    if not _BRANCH_RE.match(clean_branch) or ".." in clean_branch.split("/"):
        raise ValueError("Invalid GitHub branch name")
    if not clean_path or ".." in clean_path.split("/") or not clean_path.lower().endswith(".md"):
        raise ValueError("Invalid skill markdown path")

    canonical_url = f"{RAW_GITHUB}/{clean_repo}/{clean_branch}/{clean_path}"
    if raw_url is not None and raw_url.strip():
        parsed = urlparse(raw_url.strip())
        if (
            parsed.scheme != "https"
            or (parsed.hostname or "").lower() != "raw.githubusercontent.com"
            or parsed.path.lstrip("/") != f"{clean_repo}/{clean_branch}/{clean_path}"
        ):
            raise ValueError("Untrusted raw_url — only canonical raw.githubusercontent.com URLs are permitted")

    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=15.0, follow_redirects=False)
    try:
        resp = await client.get(canonical_url, headers={"User-Agent": "Strata-Desktop/1.0"})
        resp.raise_for_status()
        if len(resp.content) > MAX_SKILL_BYTES:
            raise ValueError(f"Skill file exceeds maximum allowed size ({MAX_SKILL_BYTES // 1024} KB)")
        raw_content = resp.text
    finally:
        if own_client:
            await client.aclose()

    parts = clean_path.split("/")
    fallback = parts[-2] if (len(parts) >= 2 and Path(clean_path).name.lower() == "skill.md") else Path(clean_path).stem
    parsed = parse_skill_markdown(raw_content, fallback_name=fallback or clean_repo.split("/")[-1])

    skill_id = _slugify(f"{clean_repo.replace('/', '-')}-{fallback or parsed['name']}")
    now = time.time()
    existing_meta_path = _resolve_skill_dir(root, skill_id) / "meta.json"
    installed_at = now
    enabled = True
    if existing_meta_path.exists():
        try:
            old = json.loads(existing_meta_path.read_text(encoding="utf-8"))
            installed_at = old.get("installed_at", now)
            enabled = bool(old.get("enabled", True))
        except Exception:
            pass

    meta = {
        "id": skill_id,
        "name": parsed["name"],
        "description": parsed["description"],
        "tags": parsed["tags"] or [clean_repo.split("/")[0]],
        "enabled": enabled,
        "source_repo": clean_repo,
        "source_path": clean_path,
        "source_url": f"https://github.com/{clean_repo}/blob/{clean_branch}/{clean_path}",
        "raw_url": canonical_url,
        "branch": clean_branch,
        "stars": stars,
        "installed_at": installed_at,
        "updated_at": now,
    }
    return _save_skill_files(skills_dir=root, skill_id=skill_id, raw_content=raw_content, meta=meta)


async def update_installed_skill(
    skill_id: str,
    skills_dir: str | Path | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Pull the latest SKILL.md from GitHub for an installed skill."""
    root = get_skills_dir(skills_dir)
    try:
        target = _resolve_skill_dir(root, skill_id)
    except ValueError as exc:
        raise FileNotFoundError(f"Skill not found: {skill_id}") from exc
    meta_path = target / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"Skill not found: {skill_id}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if not meta.get("raw_url") or not meta.get("source_repo"):
        raise ValueError("This skill is local-only and has no GitHub source URL")
    return await install_github_skill(
        source_repo=meta["source_repo"],
        source_path=meta.get("source_path") or "SKILL.md",
        branch=meta.get("branch") or "main",
        raw_url=meta["raw_url"],
        stars=meta.get("stars"),
        skills_dir=root,
        http_client=http_client,
    )
