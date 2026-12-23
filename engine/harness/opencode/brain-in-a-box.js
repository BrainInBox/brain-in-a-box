// brain-in-a-box for OpenCode, 1 and 2: agent-bridge.py says what a session is told of the brain, and
// this adds it to the system prompt, the same text at each turn. A message that corrects the agent adds
// the reminder to write the rule down, for that turn. Nothing for a sub-agent's session. Any error adds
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

// An error in OpenCode 2's "prompt" hook would lose the person's message.
const quietly = (hook) => async (...args) => { try { await hook(...args) } catch {} }

// What each session of this folder was told.
function memory(cwd) {
  const sessions = new Map()
  return {
    async message(id, prompt) {
      const known = sessions.get(id)
      const d = await ask({ session_id: id, prompt, cwd, start: !known?.brain })
      sessions.set(id, { brain: known?.brain || d.brain || "", reminder: d.reminder || "" })
    },
    texts: (id) => Object.values(sessions.get(id) || {}).filter(Boolean),
    forget: (id) => sessions.delete(id),
  }
}

export default {
  id: "brain-in-a-box",

  async setup(ctx) {   // OpenCode 2
    const told = memory(ctx.location?.directory)
    await ctx.session.hook("prompt", quietly(async (event) => {
      if ((await ctx.session.get({ sessionID: event.sessionID }))?.parentID) return
      await told.message(event.sessionID, event.prompt?.text || "")
    }))
    await ctx.session.hook("context", quietly((event) => {
      for (const text of told.texts(event.sessionID)) event.system.push({ type: "text", text })
    }))
  },

  async server({ directory }) {   // OpenCode 1
    const told = memory(directory)
    const children = new Set()
    return {
      event: quietly(({ event }) => {
        const info = event.properties?.info
        if (event.type === "session.created" && info?.parentID) children.add(info.id)
        if (event.type === "session.deleted" && info) { told.forget(info.id); children.delete(info.id) }
      }),
      "chat.message": quietly(async (input, output) => {
        if (!input.sessionID || children.has(input.sessionID)) return
        const said = output.parts.filter((p) => p.type === "text" && !p.synthetic).map((p) => p.text)
        await told.message(input.sessionID, said.join("\n"))
      }),
      "experimental.chat.system.transform": quietly((input, output) => {
        output.system.push(...told.texts(input.sessionID))
      }),
    }
  },
}
