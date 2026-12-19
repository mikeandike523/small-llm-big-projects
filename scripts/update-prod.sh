#!/bin/bash

set -euo pipefail

phase="Detecting operating system"
trap 'status=$?; printf "\nUpdate failed during: %s (line %s, exit code %s)\n" "$phase" "$LINENO" "$status" >&2' ERR

progress() {
  phase="$1"
  printf '\n==> %s\n' "$phase"
}

progress "$phase"
OS="$(uname -s)"
printf 'Operating system: %s\n' "$OS"

parse_allowlist() {
  PARSED_ALLOWLIST=()

  while IFS= read -r item; do
    item="${item#"${item%%[![:space:]]*}"}"
    item="${item%"${item##*[![:space:]]}"}"

    if [ -n "$item" ]; then
      PARSED_ALLOWLIST+=("$item")
    fi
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
    progress "Skipping executable permissions on Windows"
    ;;
  *)
    progress "Setting executable permissions"
    parse_allowlist "$EXECUTABLE_FILES"
    executable_files=("${PARSED_ALLOWLIST[@]}")

    parse_allowlist "$EXECUTABLE_DIRECTORIES"
    executable_directories=("${PARSED_ALLOWLIST[@]}")

    parse_allowlist "$EXECUTABLE_EXTENSIONS"
    executable_extensions=("${PARSED_ALLOWLIST[@]}")

    for file in "${executable_files[@]}"; do
      phase="Setting executable permission for $file"
      chmod +x "$file"
    done

    for directory in "${executable_directories[@]}"; do
      for extension in "${executable_extensions[@]}"; do
        for file in "$directory"/*."$extension"; do
          if [ -f "$file" ]; then
            phase="Setting executable permission for $file"
            chmod +x "$file"
          fi
        done
      done
    done
    ;;
esac

progress "Installing Python dependencies"
bash python_in_env.sh -m pip install -r requirements.txt

progress "Installing proxy dependencies"
(cd proxy-server && pnpm install)

progress "Entering UI directory"
cd ui

progress "Installing UI dependencies"
pnpm install

progress "Building UI"
pnpm run build

progress "Returning to project root"
cd ..

progress "Entering server directory"
cd server

progress "Running database migrations"
bash migration-runner.sh up

progress "Setting up Piston"
bash setup_piston.sh

progress "Returning to project root"
cd ..

# Restart the server. Only Linux (including WSL) runs it as the slbp systemd
# service; on Windows (Git Bash/MSYS/Cygwin) and macOS the desktop app owns it.
case "$OS" in
  Linux)
    progress "Restarting slbp service"
    sudo systemctl restart slbp

    progress "Waiting for slbp service"
    # wait 3 seconds with countdown
    for i in {3..1}; do
      echo "Waiting $i..."
      sleep 1
    done

    progress "Checking slbp service status"
    sudo systemctl status slbp --no-pager
    ;;
  MINGW* | MSYS* | CYGWIN* | Darwin)
    progress "Server restart required"
    echo "Please restart server in desktop app."
    ;;
  *)
    echo "Unsupported OS '$(uname -s)': restart the server manually." >&2
    exit 1
    ;;
esac

progress "Production update completed"
