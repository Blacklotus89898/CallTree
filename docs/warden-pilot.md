# CallTree work for the Warden pilot

Proposed work from [Warden PR #34](https://github.com/Blacklotus89898/Warden/pull/34). Use the [pinned backlog](https://github.com/Blacklotus89898/Warden/blob/70ac42b62741ab32a8f7ae278e6d22006749973a/docs/product/BACKLOG.md) for dependencies outside this repository. Check current main and the shared tracker before claiming a ticket.

Start with a compatibility test around `calltree/render.py` and `calltree/model.py`. Preserve the existing `--json` and `--kb` interfaces. Keep release provenance in a separate manifest so documentation generation stays deterministic. Warden owns the reader. Homelab owns the delivery fixture.

| ID | Needs | Work | Acceptance |
|---|---|---|---|
| C01 | — | CallTree, add serializer compatibility tests and document versioned export in calltree/render.py and action examples. Keep existing JSON working. | Generate Go, Python and TS fixtures twice. Compare normalized definitions and edge kinds. Markdown-only jobs remain unchanged. |

## Handoff

Follow the repository's current contributor instructions and [handoff guide](https://github.com/Blacklotus89898/Warden/blob/70ac42b62741ab32a8f7ae278e6d22006749973a/docs/product/README.md). Claim one ticket, record the base revision and attach a failing fixture before implementing. Include test results, remaining risks and rollback instructions in the implementation PR. Keep real customer data out of version control.

See the [code map contract](https://github.com/Blacklotus89898/Warden/blob/70ac42b62741ab32a8f7ae278e6d22006749973a/docs/product/CALLTREE.md) and [pilot gates](https://github.com/Blacklotus89898/Warden/blob/70ac42b62741ab32a8f7ae278e6d22006749973a/docs/product/RELEASE.md). This document does not authorize a deployment.
