# structx-mcp

<!-- mcp-name: io.github.struct-x-ai/structx-mcp -->

[![PyPI](https://img.shields.io/pypi/v/structx-mcp.svg)](https://pypi.org/project/structx-mcp/)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Model Context Protocol (MCP) server for **[struct-x](https://struct-x.ai)** — install in Claude Desktop, Cursor, Windsurf, or any MCP-compatible client and give your agent first-class structured-extraction tools.

```
You: extract the product details from this Aeron chair page →
     [pastes URL or HTML]
Agent: [calls structx_extract under the hood, returns typed JSON]
     {
       "title": "Aeron Chair",
       "price_cents": 179500,
       "brand": "Herman Miller",
       …
     }
```

No HTTP plumbing, no schema-writing detours — the agent just *uses* extraction.

## Install

```bash
pip install structx-mcp
```

Then add to your MCP client's config.

### Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows):

```json
{
  "mcpServers": {
    "structx": {
      "command": "structx-mcp",
      "env": {
        "STRUCTX_API_KEY": "sx_..."
      }
    }
  }
}
```

Restart Claude Desktop. Confirm by typing `/mcp` and verifying `structx` is listed.

### Cursor

`.cursor/mcp.json` (project-scope) or `~/.cursor/mcp.json` (user-scope):

```json
{
  "mcpServers": {
    "structx": {
      "command": "structx-mcp",
      "env": { "STRUCTX_API_KEY": "sx_..." }
    }
  }
}
```

### Windsurf / any other MCP client

Same pattern — `command: "structx-mcp"`, `env: { STRUCTX_API_KEY: ... }`. The server speaks the standard MCP stdio protocol.

## Tools the agent gets

**26 tools**, grouped below.

### Extraction

| Tool | What it does |
|---|---|
| **`structx_extract`** | Extract structured JSON from raw content (HTML / markdown / text / JSON / emails) using a JSON Schema you provide OR a pre-built template slug. Returns per-field confidence scores. |
| **`structx_extract_batch`** | Extract from up to 100 content items in one call — each with its own schema/template + tier, shared options. Per-item billing is metered server-side; surfaces `total_credits_used`. |
| **`structx_extract_from_url`** | Fetch a URL and extract in one call. Sandboxed (HTTPS only, public DNS only, 10MB cap, no redirects). Replaces the two-call `fetch_url → extract` pattern. |
| **`structx_extract_document`** | Extract from a PDF or a PNG / JPEG image (text, tables, scanned pages, photos of documents): pass a local `file_path` or `document_base64`, plus a schema or template. Per-field confidence is reported by the model. The type is read from the file's first bytes; anything other than a PDF, PNG or JPEG is refused before upload. PDFs 5-20 MB by plan; images up to 7 MB (5 MB on the free plan) and 8000 px per side. Images need the `structx-mcp` release after 0.5.0 (0.5.0 accepts PDFs only). Uses `structx-sdk` 0.6.0+, which installs with this package. |
| **`structx_infer_schema`** | Don't have a schema yet? Paste raw content, get a draft schema back with per-field rationales. Plus matching templates from the public catalog. |

### Catalog & templates

| Tool | What it does |
|---|---|
| **`structx_list_templates`** | Page through the public catalog (25 per page, at most 50), filtered by tag words (`q`) and `category`, so the agent can reuse a template for a common format (Stripe events, GitHub issues, product pages, news articles) instead of writing a schema. Items carry no schema; `structx_get_template` returns one. |
| **`structx_get_template`** | Fetch one template's full JSON Schema + metadata by slug. |
| **`structx_template_cost_estimate`** | Estimate field count (nested values included) and tokens for a template at a given tier — no model call. Returns a per-tier breakdown. |
| **`structx_template_versions`** | List the version history of a template family by its bare slug. |
| **`structx_list_categories`** | Browse the catalog's category → family → vendor hierarchy. |
| **`structx_recommend_templates`** | Find existing templates (platform + community + your own) matching content or a draft schema. |
| **`structx_augment_schema`** | Refine a schema from `structx_infer_schema` with natural-language guidance. Takes that call's `event_id` and the same `content` (the server rejects different content); `content_type` is optional. Returns the refined schema with a new `event_id`. |

### Canonical projection

| Tool | What it does |
|---|---|
| **`structx_canonical_frameworks`** | List the canonical normalization frameworks (OTel, OCSF, …) with versions. |
| **`structx_canonical_project`** | Project an extracted record onto one or more frameworks — deterministic, never re-runs the model, reports unmapped fields. |

### Personal schemas

These use the server's API key, so they create, change and delete personal schemas only. Binding a schema to an organization or sharing it is done in the struct-x dashboard, and so is offering a schema to the public community catalog (`publishable_consent`).

| Tool | What it does |
|---|---|
| **`structx_list_my_schemas`** | List schemas saved to the caller's account. |
| **`structx_get_my_schema`** | Fetch one saved schema by slug. |
| **`structx_save_my_schema`** | Persist a JSON Schema to the account as a personal schema. |
| **`structx_update_my_schema`** | Patch a saved schema (pass only changed fields). |
| **`structx_delete_my_schema`** | Permanently delete a saved schema. |

### Synthetic datasets

| Tool | What it does |
|---|---|
| **`structx_synthesize_dataset`** | Generate an anonymized, schema-valid synthetic dataset from a template or inline schema, shaped by free-text directives. |
| **`structx_list_datasets`** | List the caller's saved synthetic datasets (metadata only). |
| **`structx_get_dataset`** | Fetch one saved dataset in full (records + manifest). |
| **`structx_export_dataset`** | Download a saved dataset as json / jsonl / csv. |
| **`structx_delete_dataset`** | Delete one of the caller's saved datasets. |

### Account & community

| Tool | What it does |
|---|---|
| **`structx_usage`** | Current credit usage for the account that owns the API key. Pre-flight check before batches, or post-mortem after a `RateLimitError`. |
| **`structx_request_withdrawal`** | Request removal of a community template the caller authored. |

## Why use an MCP server vs. the SDK directly?

The Python SDK ([`structx-sdk`](https://pypi.org/project/structx-sdk/)) is for building **applications**. This MCP package is for putting struct-x **inside the AI tools you already use** — Claude Desktop, Cursor, Windsurf. The agent calls these tools natively, no app code required.

Both are first-party; they share the same backend, same credit pool, same API key.

## Security

`structx_extract_from_url` is sandboxed at the network layer:

- HTTPS only (no `http://`, `file://`, `ftp://`, etc.)
- Hostname blocklist for cloud metadata targets (`169.254.169.254`, `metadata.google.internal`, etc.)
- Hostname suffix blocklist for internal-network conventions (`.internal`, `.local`, `.cluster.local`, `.consul`)
- DNS resolution + IP classification — refuses any private, loopback, link-local, multicast, or reserved IP
- No redirect following (one less SSRF vector)
- 10MB response cap

This matches the defenses on the struct-x backend's webhook outbound-URL validator. See [`src/structx_mcp/_url_safety.py`](src/structx_mcp/_url_safety.py) for the implementation.

`structx_extract_document` uploads only what it can identify as a document: a file whose first bytes are a PDF (`%PDF-`), PNG or JPEG signature. Anything else (a key, a config file) is refused before any request, as are images over 7 MB and PNGs over 8000 px per side. The free plan's 5 MB limit and a JPEG's pixel dimensions are checked by the API after upload. Network paths in `file_path` (UNC, device and `file:` forms; on Windows also root-relative paths and mapped network drives) are refused before the path is looked up. A `file_path` that is itself a symlink is refused; on Windows, so is a path with a link or junction anywhere along it. On macOS and Linux a symlinked directory earlier in the path is followed. An image is still a file from the user's machine: the agent can upload any PDF, PNG or JPEG the server process can read.

## Development

```bash
git clone https://github.com/struct-x-ai/struct-x-sdks
cd struct-x/mcp

# Install editable + the SDK from the local checkout (the SDK is in
# the same monorepo at python/).
pip install -e "../python" -e ".[dev]"

pytest -q
```

## License

MIT — see [LICENSE](LICENSE).
