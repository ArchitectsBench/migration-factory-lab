#!/bin/sh
# Starts the lab's page on http://127.0.0.1:8850 (processes at /, the stage 1 chat at /chat)
#   ./run_chat.sh            cloud mode (needs GOOGLE_CLOUD_PROJECT and a Google Cloud sign-in)
#   ./run_chat.sh practice   no AI: the chat repeats what you type, the analyze step writes a labelled stand-in
cd "$(dirname "$0")" || exit 1
if [ "$1" = "practice" ]; then export LAB_BACKEND=practice; fi
exec uv run python -m app.server
