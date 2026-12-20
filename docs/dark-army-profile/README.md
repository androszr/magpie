# Magpie's own Dark Army profile

`magpie-mac/` is the profile Dark Army renders magpie from (no iOS, no TestFlight); it lives here so it survives a new Mac.
Install it: `mkdir -p ~/.dark-army/profiles && cp -R docs/dark-army-profile/magpie-mac ~/.dark-army/profiles/`.
Then in Dark Army's Settings, open the magpie project's "Re-install agent pack" and press "Magpie Mac (Python + menu-bar app)" twice (the second press reads "— overwrite files?").
Never symlink it into `~/.dark-army/profiles/` — Dark Army refuses a linked profile; always copy.
Keep `agents/{{P}}-app-reviewer.md` a byte copy of `.claude/agents/magpie-app-reviewer.md`.
