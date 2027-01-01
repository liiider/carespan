# 随桥 Agent Core · Pi 实验入口

验证一个独立问题：能否让现成内核根据工具返回继续查阅，同时由随桥控制模型连接和可读范围。第一版只接入 [Pi Agent Core](https://github.com/earendil-works/pi/tree/main/packages/agent)，没有自行实现规划循环。医生工作台和患者端仍使用原路径，启动随桥无需安装 Node。

## 先跑一次离线回放

在项目根目录使用 Python 3.9+、Node.js 22.19+ 和 npm。新环境首次安装需要访问 npm 仓库。

```sh
npm ci --prefix agent_core --ignore-scripts
python3 -B -m agent_core
python3 -B -m unittest discover -s tests -p test_agent_core.py -v
```

回放使用真实 Pi 和预设的模型响应。虚构的交接会纪要 D2 指向会后确认 D3。Pi 应依次调用 `list`、`read D2`、`read D3`，第 4 轮才拿到交稿日期。测试还会改变引用、同时运行两组资料、取消运行，并用本机 HTTP 接收器验证请求。没有安装可选依赖时，Pi 相关测试会跳过。

这能证明工具参数、结果和后续请求能贯通。选择哪份资料由回放脚本预设，不能据此评价模型查证能力或完成医生端验收。

## 接入私有模型

仅使用虚构资料。运行时显式传入单独的本机或内网 OpenAI 兼容服务配置。需要支持流式 Chat Completions 和带参数的工具调用。这个入口不加载工作库的模型设置，也不使用密钥。将以下示例按本机服务调整后保存到被忽略的 `.carespan/qa-pi.json`。不要覆盖已有文件。

```json
{
  "endpoint": "http://127.0.0.1:8080/v1",
  "model": "your-local-model",
  "temperature": 0,
  "max_tokens": 1024
}
```

```sh
python3 -B -m agent_core --config .carespan/qa-pi.json
python3 -B -m agent_core --config .carespan/qa-pi.json --task '原计划和最后确定的交稿日有什么区别？请列出资料编号。'
```

真实模式下问题和资料目录与离线入口相同，调用顺序由模型决定。核对实际读取的编号、最终答案是否有原文支持、请求次数和总耗时。任一轮未报告用量，Token 合计显示「未提供」。连接失败不切换云端或回放。默认不启动任何推理服务。

## 替换内核

- 业务调用 `await agent_core.run(prompt, system=..., tools=..., chat=..., emit=...)`，返回正文、轮数、工具次数、毫秒和可选 Token 数。取消对应的 asyncio 任务即可结束本次内核进程。已发出的私有 HTTP 调用可能继续到响应或超时，返回值会被丢弃。
- [宿主](runtime.py)每次启动独立子进程，按任务传入工具定义。工具由 Python 的 `Tool.read` 回调执行，回调负责每次核对参数、授权和引用。实验只读内存中的虚构资料，不提供任意文件、命令、数据库和写入能力。`emit` 会收到调用参数，不能直接记入持久日志。
- [Pi 适配器](pi.mjs)使用真实 SDK，串行执行工具。模型 SDK 生成的消息通过标准输入输出交给宿主。[私有模型连接](private.py)沿用随桥的地址检查和请求参数，按轮缓冲 SSE，暂不逐字展示。只有宿主能指定实际端点。
- 后续内核只需实现下表协议，由受信的应用代码传入 `adapter=Adapter('名称', ('可执行文件', '入口路径'))`。不要从网页或模型参数构造命令。只接入审查过的适配器，进程分离不能代替系统沙箱。

每行一个 UTF-8 JSON 对象。每个进程仅处理一个任务，每次请求等宿主答复后继续。

| 方向 | 消息 | 字段 |
| --- | --- | --- |
| 宿主 → 内核 | start | system、prompt、tools。每个工具包含 name、description、parameters |
| 内核 → 宿主 | model | messages 使用 Chat Completions 消息格式。宿主加上工具定义，返回 body 字段中的整轮 SSE |
| 内核 → 宿主 | tool | name、args。宿主执行后返回 text 字段中的 JSON 文本 |
| 内核 → 宿主 | done | text、可选 tokens。只允许交付完成的正文 |
| 内核 → 宿主 | invalid_tool 或 error | 中止任务，不展示未完成的结果 |

默认限 90 秒、8 轮模型请求、12 次工具调用。单轮输入含工具定义限 24,000 字符，单次工具结果限 9,000 字符。连续相同查询得到相同结果会停止。超限、无效工具或越权引用均停止本次运行。当前接口不提供跨任务记忆、自动写入或医生工作台接管。
