# 随桥线上 Demo 启动说明

在项目根目录运行，准备 Python 3.9+、SQLite FTS5、Pillow 和中文字体（Linux 可安装 Noto Sans CJK）。只用虚构资料。首次使用新库名，已有工作库会继续使用，不会重新播种。以下三种方式任选一种，切换前按 Ctrl+C 停服。

## 本机单机

```sh
python3 -B app.py --deployment-mode demo_cloud --db demo-wave6 --initial demo --port 8991 --open
```

访问 [医生端](http://127.0.0.1:8991/doctor)，账号 `doctor`，密码 `demo`。点「手机体验 → 新标签页模拟手机上传 ↗」即可在电脑演示。手机无法访问电脑的 127.0.0.1。

## 同一 Wi-Fi 扫码

把示例 IP 换成电脑当前的局域网地址，允许防火墙在可信内网放行 TCP 8991。手机与电脑须能相互访问。

```sh
python3 -B app.py --deployment-mode demo_cloud --db demo-wave6 --initial demo --port 8991 \
  --host 0.0.0.0 --public-url http://192.168.1.20:8991 --open
```

电脑仍可从回环地址登录，二维码会指向指定 IP。只在电脑回环地址或 HTTPS 页面填写密钥。手机打不开时先在手机访问公开地址，检查 IP、端口和路由器访客隔离。

## 云服务器分享

多位医生体验时推荐开启独立沙箱。先在本机为同一宿主演示库配置模型，或在服务环境中设置 `OPENAI_API_KEY`。仅用虚构资料，访客共享模型额度，模型服务只读。以下命令使用已配置的 `demo-wave6` 宿主库。

```sh
python3 -B app.py --deployment-mode demo_cloud --demo-sandbox --db demo-wave6 --initial demo --port 8991 \
  --public-url https://demo.carespan.ai
```

每个浏览器首次进入 `/doctor` 时通过 HttpOnly Cookie 分配独立种子副本，同一浏览器配置下的标签页共用。手机按一次性链接投递，重置只影响当前访客。闲置满 24 小时自动清理，删除 Cookie 后重新进入会分配新库。使用单服务进程，反向代理关闭 SSE 缓冲（Nginx 使用 `proxy_buffering off;`），并限制访问频率和磁盘用量。

若确需多人共用一份数据，可省略沙箱参数。

```sh
python3 -B app.py --deployment-mode demo_cloud --db demo-wave6 --initial demo --port 8991 \
  --public-url https://demo.carespan.ai
```

替换域名并配置 DNS。用同机 HTTPS 反向代理转到 `http://127.0.0.1:8991`，保留外部 Host 和 Origin，允许至少 30 MB 请求体，读取超时设为 120 秒，关闭含上传令牌的路径日志。公开地址只写协议、域名和必要的端口。不要暴露 8991。

未开沙箱时，演示账号共用且能修改模型、重置所有人的数据。先用代理访问控制限定受邀医生，限制服务出站到可信模型地址，再发 `https://demo.carespan.ai/doctor`。手机免登录需放行上传页、`/api/public/demo-upload` 和页面所需的静态资源。使用独立限额密钥，结束后关闭分享。

## 接入模型

「系统设置 → 模型服务」默认使用 `https://api.openai.com/v1/chat/completions` 和 `gpt-4.1-mini`。可填可信兼容地址、模型和 API Key，点「测试连接」查看耗时，再点「保存」立即启用。测试仅发送 ping，不验证视觉或工具调用能力。换地址请重新填密钥。

也可在启动前通过环境注入 `OPENAI_API_KEY`，可选 `OPENAI_BASE_URL` 和 `CARESPAN_DEMO_MODEL`。工作库已保存的密钥优先，留空保留原密钥。未配密钥仍可演示归档和本地简报。模型启用后会发送演示资料和报告图片，切勿上传真实病历。

## 3 分钟演示

1. **第 1 分钟**　打开「助手」，查看林安、周晴的晨间提醒。打开「手机体验」，选择周晴。
2. **第 2 分钟**　扫码或点模拟上传，拍照或选择虚构报告 PNG，点「提交图片」。链接一小时内限提交一次。回到电脑助手页，约两秒内查看「收到新资料」和「有更新」。
3. **第 3 分钟**　点「看原件」核对文件，再点「立即增量更新简报」。若后台识别稍后完成，按最新提醒再次更新。可切换到林安重复演示。重置会清除本轮演示记录并使上传链接失效，保留模型设置。
