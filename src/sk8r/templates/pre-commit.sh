#!/bin/sh
if command -v sk8r >/dev/null 2>&1; then
    if sk8r pack --hook; then
        :
    else
        case $? in
            4) exit 4 ;; # sk8r refused a records commit after checking the Pulse
            *) printf '%s\n' 'sk8r: warning: pack hook failed' >&2 ;;
        esac
    fi
else
    printf '%s\n' 'sk8r: warning: sk8r is not on PATH; pack not refreshed' >&2
fi
exit 0
