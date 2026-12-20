# Sample plan with everyday words

- **Surfaces:** pipeline

## What this does

The search index location moves; speech, camera, microphone, photos, location, contacts and entitlements are words a person may write; a background task and the keychain too.

## Technical detail

Detail below.

## Context

Quoted from earlier plans, verbatim: "... the sidecar and the index location".

Padding recorded earlier: the plan was padded to satisfy a check that fired on the word entitlements, and a whole paragraph of "iOS-profile rules, stated plainly" was written only to get past it: no money, no ios/Config folder, no ATS exception, no BGTaskScheduler registration, no entitlements file.

Forbidden things are named here only to forbid them: `import socket`, `pip install requests`, `--cookies cookies.txt`, `import anthropic`, `import tomllib`.

## Steps

1. Never `pip install` anything; the app has no entitlements file and is not sandboxed.

## Acceptance criteria

- [ ] `grep -rn "import socket" magpie/` → 0
- [ ] `grep -c "--cookies " magpie/youtube.py` → 0
