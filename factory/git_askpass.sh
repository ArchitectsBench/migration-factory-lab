#!/bin/sh
# Hands git the token for one push, from the environment of that one git process. The token is never
# written to a file, never put on a command line and never printed anywhere else.
case "$1" in
  Username*) printf '%s\n' "x-access-token" ;;
  *)         printf '%s\n' "$LAB_GIT_TOKEN" ;;
esac
