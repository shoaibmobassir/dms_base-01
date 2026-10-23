# 32a — The context API, and how a new source plugs in

For anyone building an agent on Precentis, and for whoever adds email, iManage or NetDocuments. Plan 32 has the reasons;
this is the reference. Code: `app/context/`, `app/api/routers/context.py`, `app/api/routers/mcp.py`,
`app/sources/registry.py`, migration `20261024b_context_items.sql`.

## 1. What an agent gets

An agent finds context by asking in plain words. Every item it gets back answers four questions:

| Question | Where in the item |
|---|---|
| Where did it come from? | `source` (`kind`, `system`, `ref`, `url`), `matter`, `client`, `version` |
| Why is it relevant? | `relevance` (`rank`, `score`, `matched_by`: keyword, semantic or filters) and `evidence` (passages, with page, section and version when known) |
| May the person use it? | `permitted_because` (matter team, named grant, team grant, firm-wide, shared document, author) |
| How far can it be trusted? | `authority` (executed, final, draft, superseded, reference, unspecified) and `cautions` (draft, superseded, earlier version, old, legal hold, no status) |

A key acts as the person who made it, never as more. Matter teams, document privacy, ethical walls and view-only matters
apply exactly as they do on screen. **Something the person cannot open is answered as if it did not exist**: a 404 that is
byte-for-byte the same as for a missing id, and no count or hint of what was left out.

## 2. Getting a key

Sign in, then Settings → Security → Keys → make a key with the scope **AI agent (context API)**. The secret is shown once.
Send it as `X-Api-Key: prc_…` (or `Authorization: Bearer prc_…`). The scope reaches `/api/context/*` and `/api/mcp` and nothing
else; the key cannot edit, list matters through other routes, or make more keys. Revoke it from the same page; it stops at once.
Production needs `AUTH_ENABLED=true`, and with more than one firm the server will not start without
`APP_DATABASE_URL` and `AUTH_DATABASE_URL` (row-level security).

## 3. HTTP

```
POST /api/context/search          {"query": "...", "limit": 8, "per_doc": 3, "matter": "00901-0004", "natural": true}
GET  /api/context/items/{id}      the item's card; ?text=true&offset=0 adds a part of its text (view-only readers get 403)
GET  /api/context/items/{id}/why  why the person may use it, what its authority means, what to be careful of
GET  /api/context/matters         ?q=status:open client:acme   the matters the person can open
GET  /api/context/matters/{m}/summary
GET  /api/context/sources         which kinds of source exist (live or planned)
```

`id` is a document id (`DOC-…`) or its number (`85423`, `85423.2`).

```json
POST /api/context/search  {"query": "final share purchase agreements for Northbridge from 2023"}
{
  "query": "...", "acting_as": "MEM-00005",
  "filters": [{"operator": "client", "value": "Northbridge Capital Ltd", "negated": false}, {"operator": "date", "value": "2023"}],
  "interpreted": {"applied": [{"operator": "client", "phrase": "Northbridge", "because": "the start of a client's name"}]},
  "words": "share purchase agreements",
  "items": [{
    "item_id": "DOC-…", "title": "Share Purchase Agreement.docx", "document_type": "Agreement", "date": "2023-05-11",
    "matter": {"matter_id": "MTR-…", "number": "00901-0004", "title": "…"}, "client": "Northbridge Capital Ltd",
    "source": {"kind": "upload", "system": null, "ref": null, "url": null},
    "authority": "executed", "version": {"version_id": "VER-…", "number": 3},
    "relevance": {"rank": 1, "score": 4.6, "matched_by": ["keyword", "semantic"]},
    "evidence": [{"chunk_id": "…", "text": "…", "page": 14, "section": "Indemnity", "version_id": "VER-…", "version_number": 3, "is_current_version": true}],
    "permitted_because": [{"code": "matter_team", "text": "You are on the matter team as Associate."}],
    "cautions": []
  }]
}
```

Plain words are read into filters (`natural: true`, the default) from the firm's own lists *as the person may see them*; pass
`natural: false` to filter only by typed operators (`type:`, `client:`, `after:` …). Quoted phrases are never reread.
Items whose best passage scores below −5 on the cross-encoder are dropped: an empty `items` means nothing relevant, not "no access".

Page, section and version appear on documents indexed since the version-chunk work; older legacy chunks return them as `null`.

## 4. MCP

`POST /api/mcp` (switch on with `FEATURE_MCP=true`). Tools: `search_context`, `get_item`, `explain_access`, `list_matters`,
`get_matter_summary`, and the plain `search` and `fetch`. The new tools return `structuredContent` (the same JSON as above)
and a readable summary for the model. Calls are in the audit trail (`mcp.*`, `context.*`) with the key used (`via_key`).

## 5. Adding a source: email, iManage, NetDocuments

Nothing above changes. The work is:

1. **Registry.** In `app/sources/registry.py` the kind already exists as *planned*. Register it again as `LIVE` with its
   `permission_model` (`own` if our matter teams decide, `mirrored` if the outside system's permissions are mirrored in and
   then narrowed by ours) and its connector.
2. **Connector.** A document system implements the `DocumentConnector` protocol in `app/sources/connectors/base.py`
   (list, get, download, changes, permissions) and is returned by `app/sources/factory.py`. `app/sources/process.py` then
   downloads, extracts, chunks, embeds and indexes it, and writes `source_kind`, `source_system` and `source_ref` on the document.
3. **Email is not a document system.** A message is a record with a thread, people and attachments. Give it its own table
   (firm-scoped, with row-level security, as every table is) and add a second `UNION ALL` branch to the `context_items` view so
   it appears as an item with `source_kind = 'email'`. Its chunks go into `chunks` like any other text, so the same search finds them.
4. **Permissions.** An item must resolve to a matter (or to a person's own mailbox) so `app.context.permits.explain` can give
   its reasons. If the outside system's access can be tighter than ours, mirror it into `visible_to` and let the existing
   document-privacy predicate narrow what we show.
5. **Authority.** Add the new source's states to the `authority` expression in the view (an executed email attachment, a
   NetDocuments "final" cabinet status), not to the API.
6. **Tests.** Copy the cross-firm and outsider cases in `tests/test_context_api.py`; they are the contract.

Do not turn the planned kinds on in the registry until step 4 is done, or an item will be returned that nobody can explain.
