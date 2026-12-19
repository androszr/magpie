# Analytics events

- **App id:** `magpie`
- **Wrapper:** `magpie/analytics.py` (`track(event, props)`); the menu-bar app's is `app/Sources/MagpieCore/Analytics.swift` (`Analytics.track(event, props)`), which writes `app-events.jsonl` in the same folder (`$MAGPIE_ANALYTICS_FILE` overrides), local only
- **Key source:** none. Events go to a local JSON Lines file only
  (`~/Library/Application Support/Magpie/analytics/events.jsonl`, or
  `$MAGPIE_ANALYTICS_LOG`); nothing is sent anywhere.
- **Platform:** `macos`

Never the URL, path, title or note text.

| Event | Fires when | Properties | Question | Status |
|---|---|---|---|---|
| `ingest_started` | `magpie ingest` begins | `kind` article\|video\|unknown, `role` note\|baseline, `json` bool | How often is ingest used, and for what? | `live` |
| `ingest_finished` | the result line is emitted | `kind`, `status` ok\|failed, `error` reason or null, `duration_ms`, `warnings_count`, `base_builtin` bool (filed into AI Corporate rather than an added knowledge base) | Do runs finish, and which reason makes them fail? | `live` |
| `settings_changed` | `magpie settings set` saves | `key` (a settings key name) | Which settings do people change? | `live` |
| `doctor_ran` | `magpie doctor` runs | `required_missing` count, `recommended_missing` count, `exit_code` 0\|1 | How often is a required tool missing, and does it drop to zero after the bootstrap? | `live` |
| `ytdlp_updated` | the weekly yt-dlp update succeeded | `method` brew\|self, `duration_ms` | Does the weekly update keep working? | `live` |
| `ytdlp_update_failed` | the weekly yt-dlp update failed | `method` brew\|self\|none, `reason` not_found\|brew_missing\|timeout\|exit_nonzero\|error | How often does the update fail, and why? | `live` |
| `article_ingested` | an article note is filed | `duration_ms`, `text_chars_bucket` lt5k\|5k_20k\|20k_100k\|100k_300k\|gt300k, `extractor` trafilatura\|fallback, `truncated` bool, `topics_count`, `claude_retried` bool, `key_points_count`, `sections_count` | Does article ingest succeed on the pages that get scouted, and is the extractor installed? | `live` |
| `article_ingest_failed` | an article ingest ends failed | `reason` (an error reason), `stage` fetching\|extracting\|understanding\|filing, `duration_ms` | At which stage and for what reason does article ingest break? | `live` |
| `note_enriched` | a note is filed (article or video) | `kind` article\|video, `vendors_count`, `models_count`, `tools_count`, `tags_count`, `summary_line_from` claude\|derived, `baseline_relation` new\|confirms\|extends\|contradicts\|unrelated\|none, `source_saved` bool (an article's full text file, or a video's transcript file) | Does the assistant actually return the extra facts, and does the full text get saved? | `live` |
| `video_downloaded` | `youtube.download` ends `video` or `captions_only` | `outcome` video\|captions_only, `reason` (Reason or `none`), `cookies_read` bool, `premium_format` bool, `height_bucket` le_480\|720\|1080\|none, `duration_ms`, `fell_back` bool, `captions_refused` bool | How often does a link download signed in, and how often does it fall back to captions? | `live` |
| `video_download_failed` | `youtube.download` ends `failed` | `reason` (Reason), `duration_ms` | Why do downloads fail outright? | `live` |
| `video_ingested` | a local video note is filed | `duration_s`, `elapsed_ms`, `frames_count`, `visual_notes_count`, `thumbnails_count`, `transcript_chunks`, `transcript_source` mw\|captions\|none, `truncated` bool, `frames_cut` (count before the cap), `frame_cap`, `slide_calls`, `slides_missing` (frames not written down), `slides_truncated` bool | Do local video ingests finish, and how long do they take? | `live` |
| `video_ingest_failed` | a local video ingest ends failed | `reason` (an error reason), `stage` transcribing\|cutting_frames\|understanding\|filing | At which stage and why does a video ingest break? | `live` |
| `youtube_ingest_finished` | a YouTube ingest returns ok | `outcome` full\|captions_fallback\|duplicate, `refusal_reason` (a `youtube.Reason` value, or `none`), `duration_bucket` lt5m\|5to20m\|20to60m\|gt60m\|unknown, `had_captions` bool, `tools_updated` bool, `title_source` oembed\|download\|none (where the early title shown on the running job came from), `elapsed_ms` | How often does a pasted YouTube link get the full signed-in video read, and when not, why not? | `live` |
| `youtube_ingest_failed` | a YouTube ingest ends failed | `reason` (an error reason), `stage` (the fixed stage it failed in), `elapsed_ms` | Why do YouTube ingests fail outright? | `live` |
| `menubar_opened` | the menu-bar panel is shown | `prefilled` bool (the clipboard filled the box) | Is the panel used? | `live` |
| `input_dropped` | a link or a video file is dragged onto the panel's drop area | `kind` file\|link | Do people drag videos and links in, or only paste? | `live` |
| `job_queued` | a pasted input joins the queue (or is refused as a duplicate) | `kind_guess` article\|video\|file, `queue_depth` count, `duplicate` bool, `base_builtin` bool (the job goes into AI Corporate) | Do people paste several links at a time? | `live` |
| `job_finished` | a panel job ends | `status` ok\|failed\|cancelled, `kind` article\|video, `duration_ms`, `waited_ms`, `reason` (pipeline reason, launch_failed\|pipeline_missing\|no_result\|bad_usage\|crashed\|interrupted\|unknown, or `none`) | How long do jobs run and wait in line, and why do they fail? | `live` |
| `job_removed` | a finished, failed or cancelled job is taken off the Recent list with its "x" | `status` ok\|failed\|cancelled | Do people tidy the Recent list, and which rows do they clear? | `live` |
| `note_opened` | the app opens a filed note | `trigger` row_click\|auto\|notification | Do filed notes get read? | `live` |
| `settings_changed` (app) | a setting is saved from the Settings window | `key` kb_dir\|browser\|max_parallel\|open_when_done, plus `browser` or `max_parallel` for those keys, never the folder path | Which settings do people change? | `live` |
| `doctor_opened` | the Doctor window runs the check | `missing_count` | Do people hit missing tools? | `live` |
| `kb_folder_opened` | "Open knowledge base" is pressed | `existed` bool | Is the folder visited from the menu? | `live` |
| `kb_terminal_opened` | `magpie terminal` (the menu's "Ask in Terminal") tried to open a Claude session on the knowledge base | `outcome` opened\|claude_missing\|open_failed | Is the knowledge base asked questions from the terminal, and does the launch work? | `live` |
| `kb_reindexed` | the index and topic pages were rebuilt | `trigger` ingest\|command\|open, `notes_bucket` 0\|1-9\|10-49\|50+, `changed_count`, `duration_ms` | Is the automatic rebuild running, and how much does it touch? | `live` |
| `kb_reindex_failed` | a rebuild raised or left a page untouched | `trigger`, `reason` lock_timeout\|write_error\|markers_broken | Does the rebuild ever fail? | `live` |
| `kb_searched` | `magpie search` runs | `terms_count`, `results_count`, `json` bool, `backend` fts\|scan, `filters_count`, `loose_only` bool (every result came from the loose pass) | Does search find things, and does the index answer? | `live` |
| `kb_index_refreshed` | a search-index refresh changed something, or a full rebuild ran | `mode` incremental\|full, `notes_bucket` 0\|1-9\|10-49\|50-499\|500+, `changed_count`, `chunks_count`, `duration_ms` | Does the index keep up, and how much does a refresh touch? | `live` |
| `kb_index_failed` | the search index could not be used | `reason` corrupt\|locked\|no_fts5\|write_error | Does the index ever fail, so search falls back to the plain scan? | `live` |
| `kb_related_shown` | `magpie related` answered | `results_count`, `duplicates_count` | Are related notes looked at, and are duplicates common? | `live` |
| `kb_browsed` | `magpie list` or `magpie facets` ran | `view` list\|facets, `filters_count`, `backend` fts\|scan | Is the library browsed, and with filters? | `live` |
| `kb_opened` | `magpie open` opened the folder | none | Is the folder visited at all? | `live` |
| `baseline_generated` | a `--role baseline` run ends | `outcome` written\|refused_exists\|invalid\|failed, `forced` bool, `claims`, `claims_dropped`, `empty_sections` 0-8, `frames`, `retried` bool, `duration_s` | Does the baseline role produce a well-evidenced page on the first try, and how often does it refuse or fail? | `live` |
| `app_rebuild_requested` | "Rebuild & Restart" is chosen from the menu-bar icon's right-click menu | `jobs_active` count | Is the rebuild shortcut used, and while jobs are running? | `live` |
| `app_rebuild_finished` | the rebuild ends | `outcome` restarting\|build_failed\|launch_failed, `duration_ms` | Does the rebuild work, and how long does it take? | `live` |
| `kb_asked` | `magpie ask` or `magpie digest` produced an answer | `mode` ask\|digest, `digest_mode` none\|summary\|baseline\|disagreements, `sources_sent`, `sources_cited`, `paragraphs_count`, `uncited_count`, `not_covered_count`, `citations_dropped`, `retried` bool, `saved` bool, `backend` fts\|scan, `duration_ms`, `json` bool, `base_builtin` bool (asked of AI Corporate) (never the question or the answer) | Are questions asked, are the answers backed by sources, and how often do the notes fall short? | `live` |
| `kb_ask_failed` | an ask or digest ended without an answer | `mode`, `reason` nothing_retrieved\|claude_failed\|invalid_output\|nothing_cited, `duration_ms` | Why do questions end without an answer? | `live` |
| `library_opened` | the Library window appears (app, local file only) | `notes_bucket` 0\|1-9\|10-49\|50-499\|500+, `backend` fts\|scan | Is the Library window opened, and how big is the library when it is? | `live` |
| `library_note_opened` | a note is shown in the Library reader | `via` search\|browse\|related\|citation\|link\|back, `kind` article\|video\|baseline\|other | Which route gets people to a note? | `live` |
| `library_filter_used` | a filter is set in the Library side column | `facet` topic\|kind\|vendor\|model\|tool\|tag\|baseline | Which ways of narrowing the list are used? | `live` |
| `library_asked` | a question or digest from the Library ends | `mode` ask\|digest, `status` ok\|failed\|cancelled, `reason` the failure enum or none, `sources_cited` int, `saved` bool, `duration_ms` (never the question, a title, a path or the answer) | Do questions asked in the window get answers the notes back? | `live` |
| `kb_base_added` | `magpie kb add` added a knowledge base or refused to | `outcome` ok\|name_taken\|bad_name\|bad_about\|bad_path\|path_overlaps\|bad_topics, `topics_count`, `about_given` bool, `path_default` bool, `folder_existed` bool, `bases_count` (never the name, folder, about text or topic names) | Do people add knowledge bases beyond AI Corporate, and does adding one work? | `live` |
| `kb_base_changed` | `magpie kb rename`, `edit`, `remove` or `use` ran | `action` rename\|edit\|remove\|use, `outcome` ok\|unknown_base\|builtin_base\|name_taken\|bad_name\|bad_about\|bad_path\|path_overlaps\|bad_topics, `builtin` bool (AI Corporate), `bases_count` | Are knowledge bases kept up, and does a change ever fail? | `live` |
| `kb_base_switched` | the current knowledge base was switched in the app | `surface` popover\|library\|settings, `bases_count` | Where do people switch knowledge bases, and how many do they keep? | `live` |
