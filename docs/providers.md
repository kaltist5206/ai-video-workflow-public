# 1.6.0 接口核对与使用说明

按这次检索到的官方参考和仓库请求体核对。配置检查只读本地环境变量。仓库自动化用 HTTP 模拟响应覆盖成功、拒绝、超时、无效载荷和部分恢复路径。当前没有生产 API 密钥，未验证客户账号下的开通状态、真实模型素材效果、地区权限和账单金额。

## 先做一次不计费的检查

1. 在免安装包中双击 Start.cmd，展开首页的“配置检查”。直接点“试做有声短片”会锁定离线普通话、内置插画和本地动画，关闭脚本润色。
2. 正常课程如需完全离线，选择“离线普通话”“仅使用本地素材”，保持润色未勾选。点击“估算时长”。此步骤只使用表单和文件名，不上传图片。输入过短时自动模式仍走静音预览，可显式选择本地配音。
3. 需要在线能力时双击 Settings.cmd 仅在本机填写已开通的服务。保留机密信息在本机，切勿分享整个项目文件夹。保存后在启动窗口按 Ctrl+C，再双击 Start.cmd。每次先检查预计素材数和秒数。
4. 使用没有客户资料的示例依次核对各服务。使用“客户交接动画”配合自动素材可验证生图和首帧视频，“物料上架动画”可测试文生视频。发起正式请求前确认授权、额度和传输范围。各模型服务可能单独计费。

## 各接口的请求与注意事项

| 服务 | 客户端发送什么 | 响应与限制 | 本版处理 |
| --- | --- | --- | --- |
| DeepSeek | 勾选润色后，将逐镜原稿发至 POST /v1/chat/completions，使用 Bearer | JSON 模式需要 JSON 提示与示例。达到输出上限可能截断，stop 也可能只有空白 | 对 deepseek-flash、deepseek-v4-pro 关闭思考，传 response_format 和 max_tokens。结构不合格保留原文。比较含引号的字段、数字等，冻结自测和揭晓。此检查不能证明语义完全相同 |
| 方舟 Seedream 5.5 | 使用 Bearer 调用 POST /api/v3/images/generations。内置公开场景描述或配置者填写的动作描述，员工截图留在本机 | 单幅图推荐 2816×1584。显式宽高总像素 921600 至 8294400，宽高比 1/16 至 16。URL 有效期 24 小时，返回体可能含单张错误 | 默认 url 并及时下载。网络无法下载图片时，新任务可先设 SEEDREAM_RESPONSE_FORMAT=b64_json。保留原图并转换为 PNG 供首帧使用 |
| 方舟 Seedance 2.5 | POST /api/v3/contents/generations/tasks，GET 同一路径加任务 ID。发送动作描述，首帧模式另传生成场景图的 data URI | 单张首帧小于 30 MB，边长 300–6000 像素，宽高比 0.4–2.5。首帧仅用 adaptive。普通任务 ID 有效期 7 天，结果 URL 有效期 24 小时，2.5 视频最多下载 100 次 | 纯文本 16:9。2.5 文生与首帧生视频接口可设 4–30 秒，当前短课预算限制为 4–12 秒，默认 4 秒。已知支持的型号关闭生成原声，统一合成旁白。自定义接入点 ID 无法自动识别模型家族，请手工使用兼容参数 |
| Azure Speech | POST 区域域名 /cognitiveservices/v1，使用 Ocp-Apim-Subscription-Key，User-Agent、SSML 与 X-Microsoft-OutputFormat | 密钥、音色及区域需匹配。单次合成超过 10 分钟会截断 | 默认 zh-CN-XiaoxiaoNeural。转义 XML，按短句请求单声道 MP3。TTS_LANGUAGE 可覆盖语种。逐句解码测时 |
| ElevenLabs | POST /v1/text-to-speech/{voice_id}/with-timestamps，使用 xi-api-key | 需要有权限的音色与模型，默认 mp3_44100_128。audio_base64 为必需，原文和标准化对齐可能为空。multilingual_v2 不支持 language_code | 识别官方生产地址及区域主机。已返回声音但对齐失配时仅按该段音长估算，标为需复核。接口不支持时按短句生成，音色不存在时直接报错 |
| 自定义语音网关 | TTS_PROVIDER=custom，Bearer 和含 text、voice、format 的 JSON | 这是项目约定的协议，未指定网关供应商 | 需要直接返回音频，HTML、JSON 或空响应会终止并提示。网关使用 HTTPS，本机调试可用回环地址 |

### 故障与复用

- 401 检查密钥、资源地区。403 检查开通权限。404 检查地址、模型、音色和原任务有效期。429 先检查并发与额度。轮询读取数字形式的 Retry-After。VIDEO_WAIT_SECONDS 控制本机轮询等待预算，单次网络请求另有超时时间。
- 视频提交后保存编号。轮询超时后点“复用已有结果并重试”，先查询原任务。停止本地等待不会撤销远端计费。服务返回失败或任务过期后，可核对控制台，再在“微调本镜”明确请求一次新素材。
- 图片或视频创建请求失去回执时，客户端阻止同一请求盲目重发。先从服务商控制台核实已有任务与账单。脚本和语音的网络超时没有相同的任务查询机制，重试可能重新计费。急需成片时用“仅用本地素材重做”。
- workflow_run.json 的 provider_requests 是本机观察到的请求计数，reuse 表示本次缓存命中。qa_report.json 的 provider_usage 是原始素材响应中有提供的用量，不应重复累加缓存命中，不可直接当作账单。
- 输出中的字幕、画面、语音和封面都可能携带业务内容。分享前再核对脱敏和授权。delivery.zip 仅包含放映版、SRT、封面和存在时的章节索引。语音识别只能辅助检查，专业名词须由人复听。

## 官方来源

- [DeepSeek 模型](https://api-docs.deepseek.com/zh-cn/quick_start/pricing) · [聊天补全](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion) · [JSON 输出](https://api-docs.deepseek.com/zh-cn/guides/json_mode)
- [火山方舟文档索引](https://ark.volcengine.com/llms.txt) · [图片生成](https://ark.volcengine.com/region:cn-beijing/docs/image-generation-api.md) · [创建视频任务](https://ark.volcengine.com/region:cn-beijing/docs/create-video-generation-task-api.md) · [查询视频任务](https://ark.volcengine.com/region:cn-beijing/docs/get-video-generation-task-api.md)
- [Azure 文本转语音 REST](https://learn.microsoft.com/zh-cn/azure/ai-services/speech-service/rest-text-to-speech) · [ElevenLabs 带时间戳语音](https://elevenlabs.io/docs/api-reference/text-to-speech/convert-with-timestamps)
- [离线普通话模型](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2) · [MeloTTS 项目与许可](https://github.com/myshell-ai/MeloTTS)
