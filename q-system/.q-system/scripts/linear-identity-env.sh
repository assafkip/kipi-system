# Sourced by linear-worker.sh. Gives every process the worker starts the Sana Linear identity.
#
# WHY (ASK-7533): consulting's lefthook `linear-identity` check refuses a commit when
# KIPI_LINEAR_API_KEY is empty, because both Linear resolvers then fall back to the
# founder's key. The variable is exported only by ~/.zshenv. launchd (com.kipi.dispatch ->
# kipi-dispatch-pinned.sh -> linear-worker.sh) never sources it, so on 2026-12-20 148 of
# 180 refused runner commits died on that one check, 12 tickets retried up to 22 times each,
# and 286 of 348 runs ended pr=none. One chokepoint here covers the worker, the runner it
# launches and the hooks that runner's commits fire.
#
# Never echoes the token and never writes it anywhere: it is read into the environment only.
# An explicit KIPI_LINEAR_API_KEY or KIPI_LINEAR_IDENTITY=founder (the check's own declared
# opt-out) is left alone.
if [ -z "${KIPI_LINEAR_API_KEY:-}" ] && [ "${KIPI_LINEAR_IDENTITY:-}" != "founder" ]; then
  _sana_tok_file="${HOME:-}/.config/kipi/linear-sana-token"
  if [ -r "$_sana_tok_file" ]; then
    _sana_tok="$(tr -d '[:space:]' <"$_sana_tok_file" 2>/dev/null)"
    [ -z "$_sana_tok" ] || export KIPI_LINEAR_API_KEY="$_sana_tok"
    unset _sana_tok
  fi
  unset _sana_tok_file
fi
