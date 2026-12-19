<!-- BEGIN DARK ARMY PACK — managed, edits here are overwritten -->
# Review profile — magpie

Read by the `/review` skill. Names this project's reviewer and what "risky"
means here, so a review is about *this* codebase rather than generic.

```yaml
reviewer_agent: magpie-app-reviewer
gitnexus_repo: magpie
```

**`gitnexus_repo` is the name GitNexus indexed this project under** — the git
remote's name, which is often not the folder name. A GitNexus call made
against the wrong name finds nothing and looks exactly like a clean review.
`npx gitnexus analyze` prints the name it used; `list_repos` confirms it.

## Risk domains

These are the project's own conventions (`docs/context.md`). A change that
weakens one is a finding even when the tests pass.

- **Money is never a `Double`.** Amounts go through the money module to
  `Decimal`. **Lead with this one**: the damage is silent and cumulative.
  Plain-language framing: "the numbers would be slightly wrong in a way
  nobody notices until they do not add up."
- **Entitlements and plists in pairs.** Debug and Release twins that drift ship
  a distribution build quietly missing a capability — the widget stops seeing
  the keychain, a passkey ceremony fails, with no error anywhere.
- **Privacy strings.** An undeclared, reachable TCC gate is an app that
  vanishes mid-typing.
- **ATS exceptions.** Cleartext in a shipping plist is a rejected review or a
  silent downgrade.
- **Persisted state, both directions.** A new key without a default, a
  keychain shape changed without migration — one absent field blanks the
  screen.
- **Background work.** An unregistered task never runs; a handler that never
  completes gets the app throttled.
- **Push.** The sandbox APNs entitlement in a distribution build uploads fine
  and silently receives nothing.
- **Main-actor discipline.** A blocking wait on the main actor is a frozen
  screen that reads as an ignored tap.


## Notes for the reviewer

- `never_ship_without`: a test that fails before the fix, for anything in the
  hermetic half; a stated manual check, written as steps, for the rest.
- The house style is **fail closed**: ambiguity refuses rather than guesses. A
  change that makes an ambiguous case resolve to "first match" is a finding.
<!-- END DARK ARMY PACK -->
