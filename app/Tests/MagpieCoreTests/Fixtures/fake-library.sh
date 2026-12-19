#!/bin/sh
# Stand-in for bin/magpie for the Library runner tests. FAKE_LIBRARY_MODE picks the behaviour.
case "$FAKE_LIBRARY_MODE" in
  slow)
    sleep 300 &
    echo $! > "$FAKE_LIBRARY_PIDFILE"
    wait
    ;;
  none)
    echo '{"terms":[],"backend":"fts","results":[]}'
    exit 1
    ;;
  big)
    head -c 300000 /dev/zero | tr '\0' 'a'
    exit 0
    ;;
  *)
    exec python3 -c 'import json, sys; print(json.dumps({"args": sys.argv[1:]}))' "$@"
    ;;
esac
