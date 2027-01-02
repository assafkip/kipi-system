// claude-hook-bridge: the critical Claude Code safety hooks, for OpenCode.
//
// One deterministic core, two harnesses. OpenCode fires tool.execute.before;
// this maps each call to Claude PreToolUse JSON, runs the same scripts, and
// aborts on a deny. Installed to ~/.config/opencode/plugin/ by kipi update.
//
// Guards: destructive-op-deny, secrets path deny, .claude write guard,
// rule-gate, fable-discipline-lint, merge-bypass-gate, token-guard,
// prd-os/kipi-dsse allowed_files scope, and the fixed test budget.

import { spawnSync } from "child_process"
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from "fs"
import { homedir, tmpdir } from "os"
import { basename, dirname, join, resolve } from "path"

const HOME = homedir()

const GUARDS = [
  "secrets",
  "path-guard",
  "test-budget",
  "rule-gate",
  "fable-lint",
  "scope",
  "merge-gate",
  "destructive",
  "token-guard",
]

const TOOL_MAP: Record<string, string> = {
  bash: "Bash",
  read: "Read",
  write: "Write",
  edit: "Edit",
  multiedit: "MultiEdit",
  patch: "Edit",
  notebookedit: "NotebookEdit",
  glob: "Glob",
  grep: "Grep",
  webfetch: "WebFetch",
  websearch: "WebSearch",
  task: "Agent",
}

const WRITE_TOOLS = new Set(["write", "edit", "multiedit", "patch", "notebookedit"])
const SECRET = /(^|\/)(\.env(\..*)?|credentials[^/]*|[^/]+\.pem|[^/]+\.key)$/i
const HOOK_DIR = /(^|\/)\.claude(\/|$)/
const MERGE = /\bgh\s+pr\s+merge\b/
const MINT = /kipi-approve|capability-token(?:\.sh)?\b[^\n;|&]*\bmint\b|\/\.claude\/approvals|\bapprovals\/[0-9a-f]{8,}/i
const PYTEST_OPTS_WITH_VALUE = new Set([
  "-k", "-m", "-c", "-p", "-o", "-W", "--rootdir", "--tb", "--maxfail",
  "--junitxml", "--cov", "--cov-report", "--ignore", "--deselect",
  "--confcutdir", "--basetemp", "--timeout", "--reruns", "--count",
])

type Args = Record<string, any>
type PatchFile = { path: string; text: string; deleted: boolean }

function firstFile(paths: (string | undefined)[]): string | undefined {
  for (const path of paths) {
    if (path && existsSync(path)) return path
  }
  return undefined
}

function shellWords(command: string): string[] {
  const raw = command.match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g) || []
  return raw.map((word) => word.replace(/^(["'])|(["'])$/g, ""))
}

function isSecretPath(path: string): boolean {
  return SECRET.test(path.replace(/\\/g, "/"))
}

function targetPath(args: Args): string {
  return args.filePath || args.file_path || args.path || args.notebook_path || ""
}

function proposedText(tool: string, args: Args, path: string): string {
  if (tool === "write") return args.content ?? ""
  let current = ""
  try {
    current = readFileSync(path, "utf8")
  } catch {
    current = ""
  }
  if (tool === "edit") {
    const oldText = args.oldString ?? args.old_string ?? ""
    const newText = args.newString ?? args.new_string ?? ""
    if (!oldText) return current
    return args.replaceAll || args.replace_all
      ? current.split(oldText).join(newText)
      : current.replace(oldText, newText)
  }
  if (tool === "multiedit") {
    let text = current
    for (const edit of args.edits || []) {
      const oldText = edit.oldString ?? edit.old_string ?? ""
      const newText = edit.newString ?? edit.new_string ?? ""
      if (!oldText) continue
      text = edit.replaceAll || edit.replace_all
        ? text.split(oldText).join(newText)
        : text.replace(oldText, newText)
    }
    return text
  }
  return current
}

function parsePatch(patchText: string): PatchFile[] {
  const files: PatchFile[] = []
  let current: PatchFile | undefined
  for (const line of patchText.split(/\r?\n/)) {
    const header = line.match(/^\*\*\* (Add|Update|Delete) File: (.+)$/)
    if (header) {
      if (current) files.push(current)
      current = { path: header[2].trim(), text: "", deleted: header[1] === "Delete" }
      continue
    }
    if (!current || current.deleted || line === "*** Begin Patch" || line === "*** End Patch") continue
    if (line.startsWith("+")) current.text += line.slice(1) + "\n"
    else if (line.startsWith("-")) continue
    else if (!line.startsWith("@@")) current.text += line.replace(/^ /, "") + "\n"
  }
  if (current) files.push(current)
  return files
}

function claudeInput(tool: string, args: Args, path: string, directory: string) {
  const input: Args = { ...args, file_path: path || args.file_path || "", cwd: directory }
  if (tool === "bash") {
    input.command = args.command || ""
    return input
  }
  if (tool === "write") input.content = args.content ?? ""
  if (tool === "edit") {
    input.old_string = args.oldString ?? args.old_string ?? ""
    input.new_string = args.newString ?? args.new_string ?? ""
    if (args.replaceAll !== undefined || args.replace_all !== undefined) {
      input.replace_all = Boolean(args.replaceAll ?? args.replace_all)
    }
  }
  if (tool === "multiedit") {
    input.edits = (args.edits || []).map((edit: Args) => ({
      old_string: edit.oldString ?? edit.old_string ?? "",
      new_string: edit.newString ?? edit.new_string ?? "",
      replace_all: Boolean(edit.replaceAll ?? edit.replace_all),
    }))
  }
  return input
}

function pytestTargets(command: string, directory: string) {
  const files = new Set<string>()
  const dirs = new Set<string>()
  let found = false
  for (const stage of command.split(/[;&|\n]+/)) {
    const words = shellWords(stage)
    let i = 0
    while (i < words.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(words[i])) i++
    const program = basename(words[i] || "")
    let args: string[] = []
    if (program === "pytest" || program === "py.test") {
      found = true
      args = words.slice(i + 1)
    } else if (/^python(?:3(?:\.\d+)?)?$/.test(program) && words[i + 1] === "-m" && words[i + 2] === "pytest") {
      found = true
      args = words.slice(i + 3)
    } else {
      continue
    }
    for (let j = 0; j < args.length; j++) {
      const arg = args[j]
      if (arg === "--") continue
      if (arg.startsWith("-")) {
        const key = arg.split("=")[0]
        if (!arg.includes("=") && PYTEST_OPTS_WITH_VALUE.has(key)) j++
        continue
      }
      const file = arg.split("::")[0]
      const absolute = resolve(directory, file)
      let isDir = file === "." || file === ".." || file.endsWith("/")
      try {
        isDir = isDir || (existsSync(absolute) && statSync(absolute).isDirectory())
      } catch {
        isDir = isDir || false
      }
      if (isDir) dirs.add(file)
      else if (file) files.add(file)
    }
  }
  return { found, files: [...files], dirs: [...dirs] }
}

export default async ({ directory }: { directory: string }) => {
  const cwd = directory || process.cwd()
  const hookRoot = process.env.KIPI_OPENCODE_HOOK_ROOT
  const shouldEnforceRepoHooks = Boolean(hookRoot) ||
    existsSync(join(cwd, "q-system/.q-system")) ||
    existsSync(join(cwd, "plugins/prd-os")) ||
    existsSync(join(cwd, "plugins/kipi-dsse"))

  function repoHook(relative: string): string | undefined {
    return firstFile([
      hookRoot ? join(hookRoot, relative) : undefined,
      join(cwd, relative),
      join(process.cwd(), relative),
      join(HOME, ".local/state/kipi/dispatch/kipi-system", relative),
    ])
  }

  function requiredHook(label: string, script: string | undefined, relative: string): string | undefined {
    if (script) return script
    if (shouldEnforceRepoHooks) {
      throw new Error(`claude-hook-bridge: ${label} is missing (${relative}); refusing the call`)
    }
    return undefined
  }

  function hookEnv(extra: Args = {}): Args {
    return { ...process.env, CLAUDE_PROJECT_DIR: cwd, ...extra }
  }

  function runHook(
    label: string,
    script: string,
    payload: Args,
    extraEnv: Args = {},
    scriptArgs: string[] = [],
  ): string | undefined {
    const command = script.endsWith(".py") ? "python3" : "bash"
    const result = spawnSync(command, [script, ...scriptArgs], {
      input: JSON.stringify(payload),
      encoding: "utf8",
      timeout: 5000,
      cwd: existsSync(cwd) ? cwd : process.cwd(),
      env: hookEnv(extraEnv),
    })
    if (result.error) return `${label} could not run (${result.error.message}); failing closed`
    if (result.status !== 0) {
      return (result.stderr || result.stdout || `${label} refused this call`).trim()
    }
    const lines = (result.stdout || "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
    for (const line of lines.reverse()) {
      let parsed: Args
      try {
        parsed = JSON.parse(line)
      } catch {
        continue
      }
      const decision = parsed?.hookSpecificOutput?.permissionDecision || parsed?.decision || ""
      if (decision === "deny" || decision === "block") {
        return parsed?.hookSpecificOutput?.permissionDecisionReason || parsed?.reason || `${label} refused this call`
      }
    }
    return undefined
  }

  function enforce(label: string, reason: string | undefined) {
    if (reason) throw new Error(`claude-hook-bridge: ${label}: ${reason}`)
  }

  function enabled(name: string): boolean {
    return GUARDS.includes(name)
  }

  return {
    "tool.execute.before": async (input: { tool: string; sessionID?: string }, output: { args: Args }) => {
      const tool = (input.tool || "").toLowerCase()
      const claudeTool = TOOL_MAP[tool]
      const args = output.args || {}
      if (!claudeTool) return

      const path = targetPath(args)
      const command = args.command || ""
      const sessionID = input.sessionID || `opencode-${process.pid}`
      const patchFiles = () => tool === "patch" ? parsePatch(args.patchText || args.patch_text || "") : []
      const basePayload = {
        hook_event_name: "PreToolUse",
        session_id: sessionID,
        cwd,
        tool_name: claudeTool,
        tool_input: claudeInput(tool, args, path, cwd),
      }

      if (enabled("secrets")) {
        if (path && isSecretPath(path)) enforce("secrets", `secrets file is off limits: ${path}`)
        if (tool === "patch") {
          for (const file of patchFiles()) {
            if (file.path && isSecretPath(file.path)) enforce("secrets", `secrets file is off limits: ${file.path}`)
          }
        }
        if (tool === "bash" && shellWords(command).some((word) => isSecretPath(word))) {
          enforce("secrets", "command names a secrets file")
        }
      }

      if (enabled("path-guard")) {
        if (tool === "bash" || WRITE_TOOLS.has(tool)) {
          const script = requiredHook(
            "claude-path-write-guard",
            firstFile([process.env.KIPI_OPENCODE_PATH_GUARD, repoHook("q-system/.q-system/scripts/claude-path-write-guard.py")]),
            "q-system/.q-system/scripts/claude-path-write-guard.py",
          )
          if (tool === "patch") {
            for (const file of patchFiles()) {
              if (file.path && HOOK_DIR.test(file.path)) {
                enforce("path-guard", `no writes into .claude/: ${file.path}`)
              }
              if (script && file.path) {
                const payload = {
                  ...basePayload,
                  tool_name: "Edit",
                  tool_input: { file_path: file.path, path: file.path },
                }
                enforce("claude-path-write-guard", runHook("claude-path-write-guard", script, payload))
              }
            }
          } else {
            if (WRITE_TOOLS.has(tool) && path && HOOK_DIR.test(path)) {
              enforce("path-guard", `no writes into .claude/: ${path}`)
            }
            if (script) enforce("claude-path-write-guard", runHook("claude-path-write-guard", script, basePayload))
          }
        }
      }

      if (enabled("test-budget") && tool === "bash") {
        const pytest = pytestTargets(command, cwd)
        if (pytest.found) {
          if (pytest.dirs.length) {
            enforce("test-budget", `name the test file(s), not a directory: ${pytest.dirs.join(", ")}`)
          }
          if (!pytest.files.length) {
            enforce("test-budget", "a pytest call needs at least one named test file")
          }
          if (pytest.files.length > 2) {
            enforce("test-budget", `at most 2 test files per call, got ${pytest.files.length}`)
          }
        }
      }

      if (enabled("rule-gate") && (tool === "bash" || WRITE_TOOLS.has(tool))) {
        const script = requiredHook(
          "rule-gate",
          firstFile([
            process.env.KIPI_OPENCODE_RULE_GATE,
            join(HOME, ".config/kipi/gate-locked/hooks/rule_gate.py"),
            repoHook("gates/rule-gate/rule_gate.py"),
          ]),
          "gates/rule-gate/rule_gate.py",
        )
        if (script) {
          if (tool === "patch") {
            for (const file of patchFiles()) {
              if (!file.path || file.deleted) continue
              const payload = {
                ...basePayload,
                tool_name: "Write",
                tool_input: { file_path: file.path, content: file.text },
              }
              enforce("rule-gate", runHook("rule-gate", script, payload))
            }
          } else if (tool !== "bash" || MINT.test(command)) {
            enforce("rule-gate", runHook("rule-gate", script, basePayload))
          }
        }
      }

      if (enabled("fable-lint") && WRITE_TOOLS.has(tool)) {
        const script = requiredHook(
          "fable-discipline-lint",
          firstFile([
            process.env.KIPI_OPENCODE_FABLE_LINT,
            repoHook("plugins/prd-os/skills/fable-discipline/scripts/fable-discipline-lint.py"),
          ]),
          "plugins/prd-os/skills/fable-discipline/scripts/fable-discipline-lint.py",
        )
        if (script) {
          const files: PatchFile[] = tool === "patch"
            ? parsePatch(args.patchText || args.patch_text || "")
            : [{ path, text: proposedText(tool, args, path), deleted: false }]
          for (const file of files) {
            if (!file.path || file.deleted) continue
            const absolute = resolve(cwd, file.path)
            const original = file.path.replace(/\\/g, "/")
            const base = basename(absolute)
            const testish = /(^|\/)(tests?|__tests__)\//.test(original) || /^test[_-]/.test(base) || /_test\./.test(base)
            const temp = mkdtempSync(join(tmpdir(), "kipi-bridge-fable-"))
            try {
              const dir = join(temp, testish ? "tests" : "src")
              mkdirSync(dir, { recursive: true })
              const tempFile = join(dir, base || "file")
              writeFileSync(tempFile, tool === "patch" ? file.text : proposedText(tool, args, absolute))
              enforce("fable-discipline-lint", runHook("fable-discipline-lint", script, tempFile, {}, [tempFile]))
            } finally {
              rmSync(temp, { recursive: true, force: true })
            }
          }
        }
      }

      if (enabled("scope") && WRITE_TOOLS.has(tool)) {
        const script = requiredHook(
          "prd-os scope",
          firstFile([
            process.env.KIPI_OPENCODE_SCOPE_HOOK,
            repoHook("plugins/kipi-dsse/hooks/scope_hook.py"),
          ]),
          "plugins/kipi-dsse/hooks/scope_hook.py",
        )
        if (script) {
          const targets = tool === "patch"
            ? parsePatch(args.patchText || args.patch_text || "").filter((file) => !file.deleted).map((file) => file.path)
            : [path]
          for (const target of targets.filter(Boolean)) {
            const payload = {
              ...basePayload,
              tool_name: tool === "patch" ? "Edit" : claudeTool,
              tool_input: { file_path: target, path: target },
            }
            enforce(
              "prd-os scope",
              runHook("prd-os scope", script, payload, {
                CLAUDE_PLUGIN_ROOT: dirname(dirname(script)),
              }),
            )
          }
        }
      }

      if (enabled("merge-gate") && tool === "bash") {
        if (MERGE.test(command)) enforce("merge-bypass-gate", "no `gh pr merge` from a build run; merges go through review and the required checks")
        const script = requiredHook(
          "merge-bypass-gate",
          firstFile([
            process.env.KIPI_OPENCODE_MERGE_GATE,
            repoHook("q-system/.q-system/scripts/merge-bypass-gate.py"),
          ]),
          "q-system/.q-system/scripts/merge-bypass-gate.py",
        )
        if (script && /\bgh\b|\bgit\b/.test(command)) {
          enforce("merge-bypass-gate", runHook("merge-bypass-gate", script, basePayload))
        }
      }

      if (enabled("destructive") && tool === "bash") {
        const script = requiredHook(
          "destructive-op-deny",
          firstFile([
            process.env.KIPI_OPENCODE_DESTRUCTIVE,
            join(HOME, ".claude/hooks/destructive-op-deny.sh"),
            repoHook("q-system/.q-system/hooks/destructive-op-deny.sh"),
          ]),
          "q-system/.q-system/hooks/destructive-op-deny.sh",
        )
        if (script) enforce("destructive-op-deny", runHook("destructive-op-deny", script, basePayload))
      }

      if (enabled("token-guard")) {
        const script = requiredHook(
          "token-guard",
          firstFile([
            process.env.KIPI_OPENCODE_TOKEN_GUARD,
            repoHook("q-system/.q-system/token-guard.py"),
          ]),
          "q-system/.q-system/token-guard.py",
        )
        if (script) {
          enforce("token-guard", runHook("token-guard", script, basePayload, { CLAUDECODE: "1" }))
        }
      }
    },
  }
}