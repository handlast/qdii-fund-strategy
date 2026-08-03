# Response-body retention rule

Retain the full bytes of a selected, host-checked response when the body is
the frozen evidence for a later identity, field-locus, coverage, or hash
review. A status code or a short extracted value cannot reproduce that proof.

Do not retain response bodies for:

- failed candidates and HTTP error pages;
- WAF, CAPTCHA, homepage, or generic error shells rejected as route bodies;
- redirects whose final host fails the declared allowlist;
- login, credential, cookie, or interactive-session responses.

For a selected public body, keep the raw bytes and metadata separately. The
body is still only transport evidence until a parser/reviewer identifies the
fund code, raw NAV labels, field semantics, date/as-of behavior, and source
identity. A full body does not prove adjusted NAV or licensing by itself.

If storage is a concern, first deduplicate exact bytes by SHA-256 while
retaining every target's source/URL provenance. Do not replace the only frozen
body with a hand-written excerpt unless an independently frozen raw artifact
and page/API locus remain available. Never retain an error body merely because
it is non-empty.
