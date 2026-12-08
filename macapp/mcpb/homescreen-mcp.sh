#!/bin/sh
# Claude Desktop runs this to start Homescreen's MCP server. It uses the engine inside the
# Homescreen app, so the assistant always runs the same version as the app you installed.
# $1: where the app is, if not in Applications (the extension's "Homescreen app" setting).

for app in "$1" "/Applications/Homescreen.app" "$HOME/Applications/Homescreen.app"; do
  engine="$app/Contents/Resources/engine/engine"
  if [ -n "$app" ] && [ -x "$engine" ]; then
    exec "$engine" mcp
  fi
done

# no app: the Python package, if that is how Homescreen was installed
for cmd in "$HOME/.local/bin/homescreen-mcp" /opt/homebrew/bin/homescreen-mcp /usr/local/bin/homescreen-mcp; do
  if [ -x "$cmd" ]; then
    exec "$cmd"
  fi
done
if command -v homescreen-mcp >/dev/null 2>&1; then
  exec homescreen-mcp
fi

echo "Homescreen is not installed. Download Homescreen from https://github.com/liamdaly122/homescreen-mcp/releases," >&2
echo "drag it to Applications, open it once, then turn this extension off and on again." >&2
exit 1
