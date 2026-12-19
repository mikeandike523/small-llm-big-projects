#!/bin/bash

set -euo pipefail

OS="$(uname -s)"

parse_allowlist() {
  PARSED_ALLOWLIST=()

  while IFS= read -r item; do
    item="${item#"${item%%[![:space:]]*}"}"
    item="${item%"${item##*[![:space:]]}"}"

    [ -n "$item" ] && PARSED_ALLOWLIST+=("$item")
  done <<< "$1"
}

# Keep these allowlists explicit so new executable files require a deliberate
# update to this script. List one path or extension per line.
EXECUTABLE_FILES='
  ./slbp
'
EXECUTABLE_DIRECTORIES='
  .
  scripts
  server
  tool_tests
'
EXECUTABLE_EXTENSIONS='
  sh
  py
'

case "$OS" in
  MINGW* | MSYS* | CYGWIN* | Windows_NT)
    ;;
  *)
    parse_allowlist "$EXECUTABLE_FILES"
    executable_files=("${PARSED_ALLOWLIST[@]}")

    parse_allowlist "$EXECUTABLE_DIRECTORIES"
    executable_directories=("${PARSED_ALLOWLIST[@]}")

    parse_allowlist "$EXECUTABLE_EXTENSIONS"
    executable_extensions=("${PARSED_ALLOWLIST[@]}")

    for file in "${executable_files[@]}"; do
      chmod +x "$file"
    done

    for directory in "${executable_directories[@]}"; do
      for extension in "${executable_extensions[@]}"; do
        for file in "$directory"/*."$extension"; do
          [ -f "$file" ] && chmod +x "$file"
        done
      done
    done
    ;;
esac

bash python_in_env.sh -m pip install -r requirements.txt

(cd proxy-server && pnpm install)

cd ui

pnpm install

pnpm run build

cd ..

cd server

bash migration-runner.sh up

bash setup_piston.sh

cd ..

# Restart the server. Only Linux (including WSL) runs it as the slbp systemd
# service; on Windows (Git Bash/MSYS/Cygwin) and macOS the desktop app owns it.
case "$OS" in
  Linux)
    sudo systemctl restart slbp

    # wait 3 seconds with countdown
    for i in {3..1}; do
      echo "Waiting $i..."
      sleep 1
    done

    sudo systemctl status slbp --no-pager
    ;;
  MINGW* | MSYS* | CYGWIN* | Darwin)
    echo "Please restart server in desktop app."
    ;;
  *)
    echo "Unsupported OS '$(uname -s)': restart the server manually." >&2
    exit 1
    ;;
esac

