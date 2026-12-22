// brain-in-a-box for OpenCode: agent-bridge.py says what a session is told of the brain, and this adds
// it to the system prompt, the same text at each turn. A message that corrects the agent adds the
// reminder to write the rule down, for that turn. Nothing for a sub-agent's session. Any error adds
// nothing: the session goes on as without the plugin.
import { spawn } from "node:child_process"

const PYTHON = "@PYTHON@"
const BRIDGE = "@BRIDGE@"
const TIMEOUT = 15000

function ask(payload) {
  return new Promise((resolve) => {
    let out = ""
    const child = spawn(PYTHON, [BRIDGE, "--agent", "opencode"], {
      stdio: ["pipe", "pipe", "ignore"], timeout: TIMEOUT, windowsHide: true,
    })
    child.stdout.setEncoding("utf8")
    child.stdout.on("data", (d) => { out += d })
    child.stdin.on("error", () => {})
    child.on("error", () => resolve({}))
    child.on("close", () => { try { resolve(JSON.parse(out) || {}) } catch { resolve({}) } })
    child.stdin.end(JSON.stringify(payload))
  })
}

export const BrainInABox = async ({ directory }) => {
  const sessions = new Map()
  const children = new Set()
  return {
    event: async ({ event }) => {
      const info = event?.properties?.info
      if (event?.type === "session.created" && info?.parentID) children.add(info.id)
      if (event?.type === "session.deleted" && info) { sessions.delete(info.id); children.delete(info.id) }
    },
    "chat.message": async (input, output) => {
      const id = input.sessionID
      if (!id || children.has(id)) return
      const prompt = (output.parts || []).filter((p) => p.type === "text" && !p.synthetic).map((p) => p.text).join("\n")
      const known = sessions.get(id)
      const d = await ask({ session_id: id, prompt, cwd: directory, start: !known?.brain })
      sessions.set(id, { brain: known?.brain || d.brain || "", reminder: d.reminder || "" })
    },
    "experimental.chat.system.transform": async (input, output) => {
      const s = sessions.get(input.sessionID)
      if (s?.brain) output.system.push(s.brain)
      if (s?.reminder) output.system.push(s.reminder)
    },
  }
}
