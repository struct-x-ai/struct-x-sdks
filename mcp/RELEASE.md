# Release runbook — structx-mcp + structx-sdk

This file is the **MCP registry** reference for the `structx-mcp` package (see "MCP server registries" below). For the release *pipeline* — publishing all three monorepo packages to PyPI/npm — **`docs/ops/release-checklist.md` is canonical.**

> ⚠️ **Publishing is CI-driven, not manual.** PyPI upload happens via GitHub Actions + PyPI Trusted Publishing (OIDC) on a version tag — there is no `twine upload` to run on your laptop. Do NOT run the manual-upload commands from earlier drafts of this doc; they bypass OIDC and can fail on credentials. See "Publish to PyPI (CI)" below.

> ⚠️ The MCP package depends on `structx-sdk>=0.5.0`. **Publish the SDK FIRST** (tag `sdk-python-v*` before `structx-mcp-v*`) so pip can resolve the dep when someone installs `structx-mcp` from a fresh environment.

## Publish to PyPI (CI)

Publishing is done by GitHub Actions on a version-tag push, via PyPI Trusted Publishing (OIDC). The workflows are `.github/workflows/sdk-python-publish.yml` and `.github/workflows/structx-mcp-publish.yml`. **SDK first, then MCP** (the MCP wheel depends on `structx-sdk>=0.5.0`).

> ⚠️ **Tag prefixes must match the workflow triggers exactly** — `sdk-python-v*` and `structx-mcp-v*`. Older drafts used `sdk-v*` / `mcp-v*`, which do NOT trigger the publish workflows.

```bash
# 1. Bump versions (two files each must match):
#    python/src/structx_sdk/_version.py
#    mcp/src/structx_mcp/_version.py + mcp/pyproject.toml + mcp/server.json
#    (scripts/release/bump_version.sh sets all of them)
#    (+ the CHANGELOG in each package)

# 2. SDK first — push the tag; CI builds + tests + publishes:
git tag sdk-python-v0.5.0 -m "structx-sdk 0.5.0 — extract_file (PDF documents)"
git push origin sdk-python-v0.5.0
curl -s https://pypi.org/pypi/structx-sdk/0.5.0/json | jq '.info.version'   # confirm live

# 3. Then MCP:
git tag structx-mcp-v0.4.0 -m "structx-mcp 0.4.0 — 26 tools, adds structx_extract_document"
git push origin structx-mcp-v0.4.0
curl -s https://pypi.org/pypi/structx-mcp/0.4.0/json | jq '.info.version'   # confirm live

# 4. The same workflow then lists the release in the official MCP registry.
#    The Claude plugin needs no change: it uses the hosted server, not this package.
```

Local build-verify (optional, before tagging — CI still owns the upload):

```bash
cd mcp && rm -rf dist/ build/ && python -m build && twine check dist/*
python -m venv /tmp/mcp-smoke
/tmp/mcp-smoke/bin/pip install dist/structx_mcp-0.4.0-py3-none-any.whl \
  --extra-index-url https://pypi.org/simple   # structx-sdk must already be live
/tmp/mcp-smoke/bin/python -c "from structx_mcp._tools import ALL_TOOLS; assert len(ALL_TOOLS) == 26, len(ALL_TOOLS); print(f'OK — {len(ALL_TOOLS)} tools')"
```

## MCP server registries

### Official MCP registry (automatic)

The `registry` job in `structx-mcp-publish.yml` publishes `mcp/server.json` to https://registry.modelcontextprotocol.io after each PyPI release. PulseMCP and other aggregators read from there. The job signs in with GitHub OIDC, so no token is stored. The build fails before the PyPI upload if `server.json` and `pyproject.toml` name different versions.

```bash
# Check the listing
curl -s "https://registry.modelcontextprotocol.io/v0/servers?search=io.github.struct-x-ai/structx-mcp"

# List the version on main without a new release (it must already be on PyPI)
gh workflow run structx-mcp-publish.yml --ref main -f publish_registry=true
```

- The registry checks that we own the PyPI package by looking for `<!-- mcp-name: io.github.struct-x-ai/structx-mcp -->` in the published README. It is at the top of `mcp/README.md`; keep it there.
- `mcp-publisher login github` (the interactive sign-in) can't publish under an organization name: it returns 403 because it can't read organization roles. Use the workflow.
- A version can be listed only once.

### mcp.so (optional, paid)

https://mcp.so/submit charged $69 (Standard) or $99 (Launch Boost), one time, when checked on 2026-12-26. It takes the repository URL and a name, and says it reads the description and install config from the README. If a form asks for more, use:

```
Name:               Struct-X (structx-mcp)
Description:        Structured-extraction MCP server. Turn raw HTML, markdown,
                    text, JSON, PDFs or images into validated typed JSON using JSON
                    schemas, with per-field confidence scores. 26 tools cover
                    extraction (incl. batch, PDFs and images), catalog
                    browsing + cost/version introspection, personal-schema
                    management, schema inference + augmentation,
                    canonical-framework projection, synthetic-dataset
                    lifecycle, and community publication.
GitHub repo URL:    https://github.com/struct-x-ai/struct-x-sdks/tree/main/mcp
Homepage / website: https://struct-x.ai
Transport:          stdio
Tool count:         26
Category / tags:    data, developer-tools, productivity, structured-extraction,
                    json-schema, llm, agents
Install command:    pip install structx-mcp
Client config (Claude Desktop / Cursor / Windsurf):
                    {
                      "mcpServers": {
                        "structx": {
                          "command": "structx-mcp",
                          "env": { "STRUCTX_API_KEY": "sx_..." }
                        }
                      }
                    }
API key:            Get one at https://app.struct-x.ai/keys
```

### Smithery (closed)

Smithery shut down its accounts, CLI and publishing on 2026-10-31 and is now a curated directory. There is nothing to submit.

## Claude plugin (Claude Code)

`claude-plugin/` connects Claude Code to the hosted MCP server at `https://api.struct-x.ai/mcp`, asks for the Struct-X API key when the plugin is enabled, and adds a `structured-extraction` skill. It does not run or pin the `structx-mcp` package, so a package release needs no plugin change. `.claude-plugin/marketplace.json` at the repo root makes this repository the plugin's marketplace:

```bash
claude plugin marketplace add struct-x-ai/struct-x-sdks
claude plugin install struct-x@struct-x
```

**Claude directory.** The plugin was submitted through the developer portal (claude.ai/directory/manage) on 2026-11-28; its status is under **Submissions**. The directory scans new commits on the tracked branch, so validate before merging any change under `claude-plugin/`, and raise the plugin `version` when users should receive the change:

```bash
claude plugin validate --strict ./claude-plugin
```

**Connector.** Listing the hosted server as a connector (claude.ai chat, the desktop and mobile apps, Cowork) is a separate submission and requires OAuth 2.0 sign-in.

## Rollback

If a release ships broken: PyPI doesn't allow re-uploading the same version, so bump the version (e.g. 0.4.0 → 0.4.1) in `_version.py` + `pyproject.toml`, update the CHANGELOG, and push a new `structx-mcp-v0.4.1` tag — CI republishes. A same-version re-tag will fail at the upload step.

For an emergency yank:

```bash
# Via the PyPI web UI: project → release → "Options" → "Yank release"
# This is reversible and is the right move for a release that has a
# bad bug but isn't actively malicious.
```
