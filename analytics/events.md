# Analytics events

- **App id:** `magpie`
- **Wrapper:** `magpie/analytics.py` (`track(event, props)`)
- **Key source:** none. Events go to a local JSON Lines file only
  (`~/Library/Application Support/Magpie/analytics/events.jsonl`, or
  `$MAGPIE_ANALYTICS_LOG`); nothing is sent anywhere.
- **Platform:** `macos`

Never the URL, path, title or note text.

| Event | Fires when | Properties | Question | Status |
|---|---|---|---|---|
| `ingest_started` | `magpie ingest` begins | `kind` article\|video\|unknown, `role` note\|baseline, `json` bool | How often is ingest used, and for what? | `live` |
| `ingest_finished` | the result line is emitted | `kind`, `status` ok\|failed, `error` reason or null, `duration_ms`, `warnings_count` | Do runs finish, and which reason makes them fail? | `live` |
| `settings_changed` | `magpie settings set` saves | `key` (a settings key name) | Which settings do people change? | `live` |
