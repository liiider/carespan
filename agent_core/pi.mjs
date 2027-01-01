// 每个进程只运行一次任务。Pi 负责循环和参数校验，宿主决定模型连接与只读工具范围。
import { createInterface } from 'node:readline'
import { Agent } from '@earendil-works/pi-agent-core'
import { stream } from '@earendil-works/pi-ai/api/openai-completions'

const input = createInterface({ input: process.stdin, crlfDelay: Infinity })
const lines = input[Symbol.asyncIterator]()
const send = packet => process.stdout.write(JSON.stringify(packet) + '\n')

async function receive() {
  const { done, value } = await lines.next()
  if (done) throw new Error('宿主已断开')
  return JSON.parse(value)
}

// 使用 Pi 的消息转换和 SSE 解析。请求由 Python 代理，子进程没有端点或密钥。
async function relay(_url, init) {
  const { messages } = JSON.parse(init.body)
  for (const message of messages) {
    delete message.reasoning_content
    if (message.role === 'assistant' && typeof message.content === 'string')
      message.content = message.content.replace(/<think>[^]*?(?:<\/think>|$)/gi, '')
  }
  send({ type: 'model', messages })
  const { body } = await receive()
  return new Response(body, { headers: { 'content-type': 'text/event-stream' } })
}

async function run({ system, prompt, tools }) {
  const model = {
    api: 'openai-completions', provider: 'carespan', id: 'host', name: 'host',
    baseUrl: 'http://host.invalid', reasoning: false, input: ['text'],
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
    compat: { supportsFinishReason: true },
  }
  const agent = new Agent({
    initialState: {
      model, systemPrompt: system,
      tools: tools.map(tool => ({
        ...tool, label: tool.name,
        async execute(_id, args) {
          send({ type: 'tool', name: tool.name, args })
          const { text, recoverable } = await receive()
          // 宿主可纠正错误与普通结果一样传给下一轮。Pi 自身拒绝的工具仍立即中止。
          return { content: [{ type: 'text', text }], details: { recoverable } }
        },
      })),
    },
    toolExecution: 'sequential',
    streamFn: (model, context, options) => stream(model, context, {
      ...options, apiKey: 'unused', maxRetries: 0, fetch: relay,
    }),
  })
  agent.subscribe(event => {
    if (event.type === 'tool_execution_end' && event.isError) {
      send({ type: 'invalid_tool' })
      agent.abort()
    }
  })
  await agent.prompt(prompt)
  const last = agent.state.messages.at(-1)
  if (last?.role !== 'assistant' || last.stopReason !== 'stop') {
    send({ type: 'error' })
    return
  }
  const text = last.content.filter(x => x.type === 'text').map(x => x.text).join('\n')
  const usage = agent.state.messages.filter(x => x.role === 'assistant').map(x => x.usage?.totalTokens)
  const tokens = usage.every(n => n > 0) ? usage.reduce((sum, n) => sum + n, 0) : null
  send({ type: 'done', text, tokens })
}

try {
  await run(await receive())
} catch {
  send({ type: 'error' })
} finally {
  input.close()
}
