// brain-in-a-box for OpenCode, 1 and 2: agent-bridge.py says what a session is told of the brain, and
// this adds it to the system prompt, the same text at each turn. Nothing for a sub-agent's session. Any
// error adds nothing: the session goes on as without the plugin.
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

// An error in OpenCode 2's "prompt" hook would lose the person's message.
const quietly = (hook) => async (...args) => { try { await hook(...args) } catch {} }

function atHome(id, url) {
  if (!url) return ON_THIS_COMPUTER.includes(id)
  try {
    const host = new URL(url).hostname
    return HOME_ADDRESS.test(host) || HOME_NAME.test(host)
  } catch { return false }
}

// What each session of this folder was told.
function memory(cwd) {
  const sessions = new Map()
  return {
    async message(id, prompt, keep) {
      const known = sessions.get(id)
      const d = await ask({ session_id: id, prompt, cwd, start: !known, keep })
      sessions.set(id, known || d.brain || "")
    },
    text: (id) => sessions.get(id),
    forget: (id) => sessions.delete(id),
  }
}

export default {
  id: "brain-in-a-box",

  async setup(ctx) {   // OpenCode 2
    const told = memory(ctx.location?.directory)
    const unread = new Map()   // each session's messages, until the model that answers them is known
    // "journal": here a message that "opencode run" sends, maybe a program's, looks like one that was typed.
    const keep = async ({ providerID, id }) => {
      const model = (await ctx.model.list()).data.find((m) => m.providerID === providerID && m.id === id)
      return model && !atHome(providerID, model.settings?.baseURL) ? "journal" : false
    }
    await ctx.session.hook("prompt", quietly(async ({ sessionID, prompt }) => {
      if ((await ctx.session.get({ sessionID }))?.parentID) return
      unread.set(sessionID, [...(unread.get(sessionID) || []), prompt?.text || ""])
    }))
    await ctx.session.hook("context", quietly(async ({ sessionID, model, system }) => {
      const messages = unread.get(sessionID) || []
      unread.delete(sessionID)
      for (const text of messages) await told.message(sessionID, text, await keep(model).catch(() => false))
      const text = told.text(sessionID)
      if (text) system.push({ type: "text", text })
    }))
  },

  async server({ directory }) {   // OpenCode 1
    const told = memory(directory)
    const children = new Set()
    const commands = new Set()
    let settings = {}
    return {
      config: quietly((config) => { settings = config || {} }),
      event: quietly(({ event }) => {
        const info = event.properties?.info
        if (event.type === "session.created" && info?.parentID) children.add(info.id)
        if (event.type === "session.deleted" && info) {
          told.forget(info.id)
          for (const s of [children, commands]) s.delete(info.id)
        }
      }),
      // The session's next message is that command's text, from a file: not what the person typed.
      "command.execute.before": quietly((input) => { commands.add(input.sessionID) }),
      "chat.message": quietly(async (input, output) => {
        if (!input.sessionID || children.has(input.sessionID)) return
        const typed = !commands.delete(input.sessionID)
        const said = output.parts.filter((p) => p.type === "text" && !p.synthetic).map((p) => p.text)
        const from = output.message?.model?.providerID || input.model?.providerID
        const provider = settings.provider?.[from]
        // "opencode run": a program may have written the message.
        const away = !atHome(from, provider?.options?.baseURL || provider?.api)
        await told.message(input.sessionID, said.join("\n"), typed && away && !process.argv.includes("run"))
      }),
      "experimental.chat.system.transform": quietly((input, output) => {
        const text = told.text(input.sessionID)
        if (text) output.system.push(text)
      }),
    }
  },
}
