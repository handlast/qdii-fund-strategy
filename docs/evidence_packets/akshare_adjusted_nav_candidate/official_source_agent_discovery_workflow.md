# Official-Source Agent Discovery Workflow

## 1. Purpose And Provenance

This workflow turns official-source metadata discovery into a repeatable,
bounded multi-agent process. It is designed for users who provide fund codes
but should not have to search fund-company websites or interpret disclosure
documents themselves.

The first application used three agents:

1. one fund agent for `012922` and E Fund official pages;
2. one fund agent for `021842`, Franklin Templeton Sealand official pages, and
   the CSRC disclosure platform; and
3. one governance agent for shared evidence layers, reuse rules, and scale-out
   blockers.

This was **agent-led browser research and human-style verification**, not a
collector script, crawler, batch downloader, NAV fetcher, or reusable software
pipeline. The agents read allowed public pages, compared displayed metadata,
and wrote docs-only reports. No webpage/PDF content was retained and no NAV or
corporate-action interface was called.

## 2. Governing Boundary

Every run must begin by reading `docs/project_memory.md` and the active
authorization. The current workflow is subordinate to:

- approved assembly plan commit
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688`;
- authorization `AA-20260711-OFFICIAL-DISCOVERY-01`; and
- scope `official_source_metadata_discovery_only`.

If authorization, pilot scope, allowed domains, or the approved plan changes,
stop before browsing or writing. This workflow grants no authority by itself.

Under the current authorization, outputs are metadata references, not packet
`evidence_id` values. The workflow must not download content, call NAV/event
interfaces, create packet artifacts, infer missing semantics, approve a source,
or change a Gate.

## 3. Inputs

Freeze a small run manifest before delegation:

| Input | Required value |
| --- | --- |
| Authorization ID | Active, explicit authorization |
| Share-class codes | Exact fixed pilot codes |
| Official names | From memory or an allowed official page |
| Known parent codes | Only officially established values; otherwise `not_established` |
| Allowed domains | Exact regulator, fund-company, and directly referenced legal-publisher domains |
| Allowed fields | Title, displayed date, official URL, linked PDF URL, classification, applicability, stated gaps |
| Prohibited operations | Download, retain, NAV/event interface call, bulk search, packet/data/result writes, approval |
| Output paths | One fund report per pilot plus one shared-layer report |

Do not delegate an unbounded instruction such as "find everything about this
fund." Each fund agent receives one exact code, named official domains, one
output path, and the same fail-closed vocabulary.

## 4. Three-Agent Topology

### 4.1 Fund Discovery Agent A

Owns one share class and its fund-company pages. It records:

- official share-class identity and inception/effective date;
- parent-fund name and codes only when official pages establish them;
- fund detail, disclosure directory, and regulator directory metadata;
- selected contract, prospectus, custody agreement, product summary, and
  event-notice link metadata;
- the applicability level of every reference; and
- license, retention, schema, timing, completeness, no-event, FX, and
  provenance gaps.

It writes only its assigned fund report and does not commit.

### 4.2 Fund Discovery Agent B

Runs the same method for the second share class. Keeping fund agents separate
allows company-specific website structures to be investigated in parallel
without mixing identities or applying one company's rules to another.

It also writes only its assigned fund report and does not commit.

### 4.3 Shared Governance Agent

Does not duplicate fund-page discovery. It reads the approved plan and the two
fund findings, then produces:

- data-source, fund-company, parent-fund, share-class, and event layers;
- canonical reuse and supersession rules;
- a cross-pilot minimum metadata matrix;
- facts that are currently automatable, later-authorized, or never inferable;
- scale-out prerequisites; and
- the next shared-source blockers.

It writes only the shared-layer report and does not commit.

## 5. Per-Fund Discovery Procedure

For each fixed share-class code:

1. Open the fund company's official detail page and establish the exact code,
   name, class, currency, and effective date.
2. Locate the official disclosure directory. Record its discovery pattern but
   do not treat page counts as completeness.
3. Locate the regulator's official fund page. Establish parent/classification
   mappings only when every edge appears on an allowed official page.
4. Record selected legal-document and event-notice metadata. Prefer the
   current observed version plus an initial or material amendment reference;
   do not enumerate ordinary periodic reports without a specific claim need.
5. Assign each reference to exactly one primary level: `data_source`,
   `fund_company`, `parent_fund`, `share_class`, or `event`.
6. Record what the reference may be reused for and what it cannot prove.
7. Mark unsupported fields `not_established`; never fill them from adjacent
   codes, title similarity, URL structure, current page state, or third-party
   data.
8. End with the preserved formal state and an explicit non-action statement.

## 6. Standard Output Record

Each discovered item should use the same fields:

```text
metadata_reference_id:
page_title:
document_title:
displayed_publication_date:
official_url:
linked_pdf_url:
classification:
applicability_level:
applicability_key:
version_identity:
content_retained: false
sha256: not_available_not_downloaded
limitations:
authorization_id:
```

Use displayed dates only as displayed publication metadata. Never copy them to
`first_visible_datetime`.

## 7. Shared-Layer Deduplication

After both fund reports exist, deduplicate by claim scope rather than file
name:

| Level | Reuse rule | Usually collected again when |
| --- | --- | --- |
| Data source | Once per component, source version, method, and effective interval | Schema, terms, endpoint, timestamp, archive, or revision semantics change |
| Fund company | Once per explicit company-wide rule/version and listed scope | Year, rule version, listed funds, or applicability changes |
| Parent fund | Once per legal parent document/version | Contract, prospectus, custody agreement, or parent rule changes |
| Share class | Once per exact code/class/currency/effective interval | Class is added, terminated, converted, repriced, or renamed |
| Event | Never shared by similarity | Every actual event/version requires its own reference |

One parent-fund contract must not be registered separately for every A/C or
currency share class. Conversely, a product summary or class-establishment
notice must not be promoted to the parent level.

## 8. Cross-Checks

The root reviewer performs these checks before committing:

1. Identity consistency across fund-company and regulator pages.
2. Every parent/classification mapping edge has an official citation.
3. Current page counts, record counts, and "no data" messages are labelled as
   observations, not completeness or no-event proof.
4. PDF titles are not treated as verified PDF content.
5. Publication dates are not treated as historical first visibility.
6. Public access is not treated as download, retention, processing, or
   redistribution permission.
7. Metadata references are not called evidence IDs.
8. Formal flags remain false/blocked where required.
9. Each agent changed only its assigned file; the root owns index, README,
   memory, staging, commits, and push.
10. The approved plan blob remains unchanged.

## 9. Stop Conditions

Stop the route and record a gap when:

- the page is outside allowed domains;
- a parent/classification mapping would require inference;
- terms do not grant or clearly describe the proposed method;
- source schema, version, revision, error, or empty-result semantics are
  unavailable;
- historical first visibility cannot be proved;
- a current empty list is the only no-event indication;
- complete coverage would be inferred from counts or samples; or
- the next action requires download, retention, interface access, packet
  creation, validation, or a broader universe.

Do not solve a stop condition by silently widening the task.

## 10. Efficient Reuse For Future Funds

Before starting new agents, consult the shared-reference registry/report:

1. If the data source and fund company are already covered at the required
   version, reuse those references and dispatch only a parent/share-class delta
   agent.
2. If another share class belongs to an already covered parent fund, reuse the
   parent documents and inspect only class identity, product summary, and
   class-specific events.
3. If only a new event occurred, dispatch an event-only agent.
4. If a new fund company or data source appears, dispatch a new source/company
   agent once, then reuse its approved scope.
5. Send only exceptions, ambiguous mappings, unusual FX, and complex company
   actions to human review.

This reduces repeat work from "one legal-document set per share class" to
"one shared source/company/parent record plus share-class and event deltas."

## 11. Script Transition Rule

Do not describe this workflow as automated software until a script exists and
has been separately reviewed. A future script should be considered only after
the actual access and retention method is authorized. Its first scope should be
metadata normalization and deduplication, not downloading documents or
collecting NAV.

A script candidate must preserve the same fail-closed rules, deterministic
fields, domain allowlist, budgets, source-level versioning, exception queue,
and non-promotion boundary used by the agents. Agent-reviewed pilot outputs
serve as fixtures for that later script; they are not permission to build or
run it.

## 12. Delivery And Commit Discipline

The root reviewer:

1. reviews all agent files;
2. updates `packet_index.md` and the packet `README.md`;
3. runs static diff checks;
4. stages only the reports and index files for the first commit;
5. updates `docs/project_memory.md` in a separate commit;
6. verifies the approved-plan blob and remote synchronization; and
7. reports exactly what agents did, what scripts did not do, and what remains
   unauthorized.

No agent independently stages, commits, pushes, changes formal approval, or
marks a source passed.

## 13. Current Result

The first run produced:

- `official_source_metadata_012922.md`;
- `official_source_metadata_021842.md`; and
- `official_source_shared_evidence_layers.md`.

It proved that official metadata discovery and parent-level reuse are
practical. It did not prove source qualification. The remaining shared blockers
are access/retention rights, schema and revision semantics, historical first
visibility, authoritative no-event and completeness semantics, FX basis, and
frozen provenance.

(End of workflow)
