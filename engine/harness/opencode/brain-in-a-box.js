// brain-in-a-box for OpenCode: agent-bridge.py says what a session is told of the brain, and this adds
// it to the system prompt, the same text at each turn. A message that corrects the agent adds the
// reminder to write the rule down, for that turn. Nothing for a sub-agent's session. Any error adds
// nothing: the session goes on as without the plugin.
import { spawn } from "node:child_process"

const PYTHON = "@PYTHON@"
const BRIDGE = "@BRIDGE@"
const TIMEOUT = 15000
// Whoever talks to a model that runs at home chose that nothing leaves it: those messages are not kept. What tells
// is its provider's address (this computer, a private network, Tailscale; a name without a dot is on the same
// network), or the name of a provider whose address OpenCode knows to be this computer's.
const HOME_ADDRESS = /^(127|10|192\.168|172\.(1[6-9]|2\d|3[01])|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.[\d.]+$/
const HOME_NAME = /^([^.]+|0\.0\.0\.0|.+\.(local|lan|internal|home|home\.arpa|ts\.net))$/
const ON_THIS_COMPUTER = ["ollama", "lmstudio", "atomic-chat", "lynkr", "privatemode-ai"]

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

function atHome(id, provider) {
  const url = provider?.options?.baseURL || provider?.api
  if (!url) return ON_THIS_COMPUTER.includes(id)
  try {
    const host = new URL(url).hostname
    return HOME_ADDRESS.test(host) || HOME_NAME.test(host)
  } catch { return false }
}

export const BrainInABox = async ({ directory }) => {
  let settings = {}
  const sessions = new Map()
  const children = new Set()
  const commands = new Set()
  return {
    config: async (config) => { settings = config || {} },
    event: async ({ event }) => {
      const info = event?.properties?.info
      if (event?.type === "session.created" && info?.parentID) children.add(info.id)
      if (event?.type === "session.deleted" && info) for (const s of [sessions, children, commands]) s.delete(info.id)
    },
    // The session's next message is that command's text, from a file: not what the person typed.
    "command.execute.before": async (input) => { commands.add(input.sessionID) },
    "chat.message": async (input, output) => {
      const id = input.sessionID
      if (!id || children.has(id)) return
      const typed = !commands.delete(id)
      const prompt = (output.parts || []).filter((p) => p.type === "text" && !p.synthetic).map((p) => p.text).join("\n")
      const known = sessions.get(id)
      const from = output.message?.model?.providerID || input.model?.providerID
      // "opencode run": a program may have written the message.
      const keep = typed && !process.argv.includes("run") && !atHome(from, settings.provider?.[from])
      const d = await ask({ session_id: id, prompt, cwd: directory, start: !known?.brain, keep })
      sessions.set(id, { brain: known?.brain || d.brain || "", reminder: d.reminder || "" })
    },
    "experimental.chat.system.transform": async (input, output) => {
      const s = sessions.get(input.sessionID)
      if (s?.brain) output.system.push(s.brain)
      if (s?.reminder) output.system.push(s.reminder)
    },
  }
}
