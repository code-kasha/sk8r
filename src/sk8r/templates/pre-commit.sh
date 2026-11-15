#!/bin/sh
if command -v sk8r >/dev/null 2>&1; then
    sk8r pack --hook || printf '%s\n' 'sk8r: warning: pack hook failed' >&2
else
    printf '%s\n' 'sk8r: warning: sk8r is not on PATH; pack not refreshed' >&2
fi
exit 0
