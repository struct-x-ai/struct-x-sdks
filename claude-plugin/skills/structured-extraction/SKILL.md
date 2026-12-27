---
name: structured-extraction
description: Extract validated, typed JSON from web pages, HTML, text, JSON API responses, emails, PDFs or images with the Struct-X tools. Use when the user wants fields pulled out of content into a fixed shape, wants a JSON Schema drafted from a sample, or wants records normalized to a framework such as OpenTelemetry or OCSF.
---

# Structured extraction with Struct-X

Use the `structx_*` tools to turn content into JSON that matches a schema. Every call that runs a model spends the user's Struct-X credits, so pick the cheapest path that answers the request.

## 1. Choose the schema

Reuse before you write.

1. If the content is a common format (a webhook payload, a log line, a product page, an article, an invoice), call `structx_recommend_templates` with a short sample of the content. If a result fits, use its slug as `template_slug`.
2. If the user names a vendor or format, search the catalog with `structx_list_templates`. Filter with `q` (tag words such as `stripe payments`) or `category` (a code such as `PAYMENTS` from `structx_list_categories`). Results come 25 per page by default, at most 50; send `next_offset` as `offset` for the next page. Listed templates carry no schema, so read a match with `structx_get_template`.
3. Only when nothing fits, call `structx_infer_schema` on one representative sample (at least 200 characters). It costs more than an extraction, so run it once, not per item. Show the user the drafted fields before extracting at scale, and refine with `structx_augment_schema` when they want changes: give it the `event_id` from the infer call and the same sample as `content` (the API rejects different content).

When you write or edit a schema yourself:

- The root `type` must be `object` or `array`.
- Give every array an `items` schema. A bare `{"type": "array"}` lets each run choose a different item shape.
- Use the user's field names, and add a `description` to any field whose meaning isn't obvious from its name.

## 2. Pick the tool for the source

| Source | Tool |
| --- | --- |
| Text, HTML, markdown or JSON already in the conversation | `structx_extract` with `content` |
| A public web page | `structx_extract_from_url` (HTTPS only; the Struct-X servers fetch it and follow no redirects, so give it the final URL). If the tool isn't listed, URL fetching isn't enabled |
| A PDF, or a PNG or JPEG image | `structx_extract_document` with the file's bytes as `document_base64` (up to about 3 MB); set `max_credits` for large files. If the tool isn't listed, document extraction isn't enabled for this account |
| Many items with the same shape | `structx_extract_batch` (up to 100 items per call, 500 KB each) instead of looping `structx_extract` |

With a template, `tier` controls how many fields come back: start with `required` and raise it to `recommended`, `optional` or `extended` only when the user needs more fields.

## 3. Check size and credits before large jobs

- `structx_template_cost_estimate` estimates a template's field count at every tier, and its token use at the `tier` you pass, without running a model. It does not predict the credit cost: its `estimated_credits` is always 1, and the real charge depends on the size of the content and of the result.
- `structx_usage` shows credits used and the daily limit. Check it before a batch, and after a rate-limit error to tell a spent quota from a brief throttle.

Tell the user before a job that is likely to use a large share of their remaining credits.

## 4. Report results honestly

- Each extraction returns per-field confidence. Call out low-confidence fields when you report results, and don't present them as certain.
- Set `options: {"confidence_threshold": 0.8}` (or the user's threshold) to have weak fields flagged, and `options: {"include_citations": true}` when the user needs the source snippet behind each value.
- If a field is missing from the content, leave it empty and say so. Don't fill it from your own knowledge.

## 5. Normalize to a framework (optional)

To map an extracted record onto a standard framework, call `structx_canonical_frameworks` for the valid names, then `structx_canonical_project` with the record, the framework names and the same template slug or schema used for extraction. Projection is deterministic and never re-runs the model, and fields it can't map are listed in `coverage` rather than guessed.

## 6. Account changes need the user's go-ahead

- Save a schema with `structx_save_my_schema` only when the user asks to keep it. These tools change only the user's personal schemas; sharing a schema with an organization or offering it to the public community catalog is done in the Struct-X dashboard.
- Before calling `structx_update_my_schema`, `structx_delete_my_schema` or `structx_delete_dataset`, confirm with the user. These change or remove data on their account.
