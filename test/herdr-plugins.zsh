#!/usr/bin/env zsh
# Checks each herdr plugin's manifest, then runs the plugin's own tests.
# Nothing here talks to a running herdr.
# Run: test/herdr-plugins.zsh [plugin...]

DOTFILES_DIR="${0:A:h:h}"
plugins_dir="$DOTFILES_DIR/config/herdr/plugins"
failures=0
# Keeps __pycache__ folders out of the plugin folders, which git doesn't ignore.
export PYTHONDONTWRITEBYTECODE=1

check() {  # check <description> <command...>
  local desc=$1; shift
  local out
  if out=$("$@" 2>&1); then
    print "ok    $desc"
  else
    print "FAIL  $desc"
    print -r -- "$out" | sed 's/^/      | /'
    (( failures++ ))
  fi
}

# warn <description> <command...>: like check, but doesn't fail the run.
warn() {
  local desc=$1; shift
  if "$@" >/dev/null 2>&1; then
    print "ok    $desc"
  else
    print "WARN  $desc"
  fi
}

# The rules herdr 0.9.5 applies when it links a plugin (see its plugins docs),
# plus the ones a published plugin needs: every command's script exists, and
# CHANGELOG.md, when there is one, names the manifest's version.
check_manifest() {  # check_manifest <plugin dir>
  python3 -I - "$1" <<'EOF'
import os, re, sys, tomllib

root = sys.argv[1]
with open(os.path.join(root, "herdr-plugin.toml"), "rb") as f:
    m = tomllib.load(f)
errors = []
for key in ("id", "name", "version", "min_herdr_version"):
    if not isinstance(m.get(key), str) or not m[key]:
        errors.append(f"missing {key}")
if not re.fullmatch(r"[A-Za-z0-9.:_-]{1,120}", m.get("id", "")):
    errors.append(f"bad plugin id {m.get('id')!r}")
folder = os.path.basename(root)
if m.get("id") not in (folder, f"bradleyoesch.{folder}"):
    errors.append(f"id {m.get('id')!r} isn't bradleyoesch.{folder}")
for key in ("version", "min_herdr_version"):
    if not re.fullmatch(r"\d+\.\d+\.\d+", m.get(key, "")):
        errors.append(f"{key} {m.get(key)!r} isn't x.y.z")
platforms = {"linux", "macos", "windows"}
if not m.get("platforms") or not set(m["platforms"]) <= platforms:
    errors.append(f"platforms {m.get('platforms')!r} should list some of {sorted(platforms)}")

contexts = {"global", "workspace", "tab", "pane", "selection"}
placements = {"overlay", "popup", "split", "tab", "zoomed"}
for table in ("actions", "panes", "link_handlers"):
    seen = set()
    for item in m.get(table, []):
        local = item.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9:_-]+", local):
            errors.append(f"{table}: bad id {local!r}")
        if local in seen:
            errors.append(f"{table}: duplicate id {local!r}")
        seen.add(local)
action_ids = {a.get("id") for a in m.get("actions", [])}
for a in m.get("actions", []):
    bad = set(a.get("contexts", [])) - contexts
    if bad:
        errors.append(f"action {a['id']}: unknown contexts {sorted(bad)}")
for p in m.get("panes", []):
    if p.get("placement", "overlay") not in placements:
        errors.append(f"pane {p['id']}: unknown placement {p['placement']!r}")
for h in m.get("link_handlers", []):
    if h.get("action") not in action_ids:
        errors.append(f"link handler {h['id']}: no action {h.get('action')!r}")
    try:
        re.compile(h.get("pattern", ""))
    except re.error as e:
        errors.append(f"link handler {h['id']}: bad pattern: {e}")

# Each command must be an argv array, and a script it names must exist.
for table in ("actions", "panes", "events", "startup", "build"):
    for item in m.get(table, []):
        cmd = item.get("command")
        if not (isinstance(cmd, list) and cmd and all(isinstance(c, str) for c in cmd)):
            errors.append(f"{table}: command {cmd!r} isn't an argv array")
            continue
        for arg in cmd[1:]:
            if re.fullmatch(r"[\w.-]+\.(sh|py)", arg) and not os.path.isfile(os.path.join(root, arg)):
                errors.append(f"{table}: {arg} doesn't exist")

changelog = os.path.join(root, "CHANGELOG.md")
if os.path.exists(changelog):
    with open(changelog) as f:
        heads = re.findall(r"^## \[?(\d+\.\d+\.\d+)", f.read(), re.M)
    if not heads or heads[0] != m.get("version"):
        errors.append(f"CHANGELOG.md's latest version {heads[:1]} isn't {m.get('version')!r}")

print("\n".join(errors))
sys.exit(1 if errors else 0)
EOF
}

run_tests() {  # run_tests <plugin dir>
  local dir=$1
  if [[ -f "$dir/test_${dir:t}.sh" ]]; then
    (cd "$dir" && sh "test_${dir:t}.sh")
  else
    (cd "$dir" && python3 -m unittest discover -p 'test_*.py')
  fi
}

if (( $# )); then
  names=("$@")
else
  names=("$plugins_dir"/*/herdr-plugin.toml(N:h:t))
fi
for name in $names; do
  dir="$plugins_dir/$name"
  check "$name: manifest"  check_manifest "$dir"
  check "$name: README.md" test -f "$dir/README.md"
  # A published plugin needs one, but picking a license is the owner's call.
  warn  "$name: LICENSE"   test -f "$dir/LICENSE"
  check "$name: tests"     run_tests "$dir"
done

(( failures == 0 )) && print "all passed"
exit $(( failures > 0 ))
