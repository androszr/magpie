#!/bin/sh
# Stand-in for bin/magpie used by PipelineRunnerTests.
if [ "$1" != "ingest" ] || [ "$3" != "--json" ]; then
  echo "usage: magpie ingest SOURCE --json" >&2
  exit 2
fi
mode="${FAKE_MAGPIE_MODE:-ok}"
note="${FAKE_MAGPIE_NOTE:-/tmp/fake-note.md}"
emit() { printf '{"event":"progress","stage":"%s","message":"%s"}\n' "$1" "$2"; }
emit queued "argv: $*"
sleep 0.05
case "$PATH" in *"/opt/homebrew/bin"*) has=yes ;; *) has=no ;; esac
emit fetching "PATH contains /opt/homebrew/bin: $has"
echo "junk on stderr" >&2
sleep 0.05
case "$mode" in
  ok)
    emit filing "Filing"
    printf '{"event":"result","status":"ok","note_path":"%s","title":"Fake title","kind":"article","warnings":[],"error":null}\n' "$note"
    exit 0 ;;
  fail)
    printf '{"event":"result","status":"failed","note_path":null,"title":null,"kind":"article","warnings":[],"error":"fetch_failed"}\n'
    exit 1 ;;
  noresult)
    exit 1 ;;
  crash)
    i=0
    while [ $i -lt 200 ]; do
      printf '%0400d\n' 0 >&2
      i=$((i + 1))
    done
    exit 1 ;;
esac
exit 0
