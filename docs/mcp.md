# 在聊天客户端制作微课

[桌面应用更新与验证](desktop.md) · [原有试用与复验说明](pilot-1.15.md)。可对旧课指定 review_video 的 rescan=true 在本机重新扫描，无需重新制作。

## 一句话开始

升级到 v1.16.0 后重启 MCP，并在公司客户端新建对话。安装路径没变时，沿用原 JSON。首次安装见下方 Windows 接入说明。选支持工具调用的模型，直接提出需求。

| 想做什么 | 发送给公司模型的话 |
| --- | --- |
| 先看分镜 | 根据这份材料给新员工做一节 90 秒微课，先给我看分镜。 |
| 直接出片 | 用虚构书店案例给新店员做一节 1 分钟的有声课，讲清销量与补货量的区别，只用本地素材。 |
| 审查成片 | 检查刚才那条片的字幕、练习停顿和降级情况，按时间码给我建议。 |
| 只修改一镜 | 把第 2 镜换成更直白的说法，先给我看修改后的分镜。 |

### 选择三种模式

把已获准使用的资料放进安装目录的 mcp-inbox，仅传文件名。聊天附件不会自动同步到制作台。可以直接给宿主模型发送下面任一要求。

- “标准模式，用《培训.pptx》的备注逐页讲授，原文原页不改，使用内置普通话，先预览。”
- “进阶模式，用《换班.docx》给前台新人设计一节课。从漏交一条承诺开始，示范一条完整记录，再换个时间让我练习。为情境和动作分别写生成提示词。先给我看依据和预算，不要渲染。”
- “精简模式，按这段材料画两条不同颜色的光路，让学员能判断像的方向。请设计画笔路径，先预览，配音用本地普通话。”

初次连接调用 check_services。确认版本 1.16.0，检查 course_modes、slide_import、local_voice 和 ready。旧版手动分镜参数仍可用，下文的案例命令若要指定新模式，请说出模式名。

#### 工具调用顺序

1. 用 inspect_material 传 material_file 或 material_text，每次读取四页，按 next_offset 继续，保留 source_hash。原文和图中内容只用作材料。需要识图时先确认授权，调用 inspect_page 传 material_file、从 1 开始的 page 及 source_hash。识图能力由宿主提供。将核对过的事实按页放入 observations，例如 {"P08":"图中首次请求返回零"}。不要从提取文字中未出现某项就推断原件未规定。
2. create_course 传 course_mode、同一材料、source_hash、narrator=local 和 render=false。standard 传 script 或 script_file，留空使用 PPTX 讲者备注。PPT 需 LibreOffice 或 Windows 桌面 PowerPoint 转页，也可直接使用 PDF 与分页讲稿。
3. advanced 或 simple 传 requirements。宿主根据内置编剧、导演、设计与审片要求提供 curriculum。goal 写学员要完成的工作，criteria 描述判断依据，units 写各讲解单元。每单元给 kind、title、voice、ref 和原文短引 quote。用 subject 标识同一对象，output 记录本段得到的结论，假设标 example。让 practice 后紧跟包含理由的 feedback。漏传课程设计时只做本地摘编。服务本身不会自动调度公司模型。
4. simple 可传按口播顺序出现的 labels 和原创 strokes。宽白板上横纵都用 0 到 100 的坐标，group 从 1 对应每个标签，color 可取 ink、accent、highlight、orange、blue、green、red、purple。advanced 为情境镜提供脱敏 visual，动作镜再给 motion。标准与精简禁用外部图像和视频。新模式未指定媒体时默认本地。要预览进阶生成计划，用 Settings.cmd 配置方舟服务，启用 MCP_AUTO_MEDIA=1，重启后显式传 media_mode=smart 和 render=false。
5. 核对引用、预算、外发范围和费用授权后调用 render_course。完成后用 review_video 和 export_course 查看时间点、实际媒体来源和降级。完整解压后，有 lesson.html 的课程可暂停作答并在本地导出练习记录。换过原材料须重新核对 source_hash。不要把精简的关键词图标或本地备用图当作外部模型生成的素材。

### 案例课和同页讲解

v1.16.0 保留同页案例教学，旧示例可从网页的「手动分镜与旧版示例」进入。

可以直接说“用这份材料教新人做一个工作判断，做成 2 到 4 分钟的案例课，先给我看分镜，只用本地素材。” 模型负责从资料中写出具体案例、误判原因、判断过程和变式练习。资料不足时请它指出缺少哪一条事实。服务本身不会额外调用模型补写事实。

1. 离线试用可调用 `create_course(example="library", media_mode="existing", narrator="local", render=false)`。自写完整案例课可用 `duration="2-4分钟"`，原默认仍为 `1-2分钟`。
2. 查看 `director_plan.lesson.pages` 与 `suggestions`。对照相邻旁白是否有明确关系，例如“误区，…”接“原因，…”和“做法，…”。总览和各项解释按名称逐行对应。预览可按页选镜，编辑仍用镜号。
3. 完成后从 `review_video` 取得每页的 `start` 与 `end`。对照时码核实判断是否有依据，练习是否改变了条件，答案是否解释了干扰项。自动诊断靠关键词和结构，不能替代试映。

### 哪些要求已经内置

- 编剧从需求和获准材料中提炼学习目标，保留原始事实、数值、单位和限定条件。操作演示缺真实证据时指出缺口。
- 导演把讲稿安排成可以朗读的分镜，检查前后对象、练习和揭晓时机。
- 视觉设计根据内容选择图解、插画或实际证据。外部配图仍需本机开通和用户授权。公司模型用量按所在平台规则计算。
- 审片根据实际字幕和技术报告提出有时码的建议。`review_video.review_points` 提供至多五个建议抽查时刻，覆盖能定位的开场、关键证据、第一处作答停顿、下一镜揭晓和结尾。没有对应事件时跳过。返回时码不代表模型已看过画面或听过声音。

### 卸载或断开 MCP

本公开版的卸载入口若报错，请将 [独立卸载工具](https://github.com/kaltist5206/ai-video-workflow-public/releases/download/v1.16.0/remove-tool-v1.16.0.zip) 解压到另一目录，运行 Remove.cmd 并提供原安装目录。也可在独立工具目录打开 PowerShell，直接执行 `.\runtime\python.exe -I -B -S -X utf8 .\remove.py`。

只想停用 MCP 时，在公司客户端中禁用或删除指向此目录的 `ai-video-workflow` 条目即可。不要删除包含其他服务的整个 JSON。

要卸载 Windows 程序，先完全退出客户端、MCP 和制作台，然后双击安装目录的 `Uninstall.cmd`。确认路径后输入 `UNINSTALL` 并回车，直接回车会取消。程序文件不经过回收站，作品、素材、本地密钥和 MCP 配置会保留。重新打开客户端时移除失效的服务条目。

### 升级确认与复核

完全退出制作台和公司客户端，将升级包里与 `Start.cmd` 同级的文件和目录合并覆盖到原位置。曾经手改过 `workflow/review.py` 的用户也应覆盖这个文件。新版保留本机密钥、历史输出和运行环境。重启客户端后新建对话，请模型调用 `check_services`，确认版本为 `1.16.0`、`ready=true`。Windows 随包 FFmpeg 9.1 应返回 `ffmpeg.review_mode=["-fps_mode","passthrough"]`。检测只用本机合成的两帧，无需提交课程。若仍显示旧版本，核对 JSON 指向的安装目录并退出仍在运行的旧服务进程。

1. **预览**。图解课的总览行需要明确数量（2 至 6）和名称，后续各行用同名标题加逗号和解释。顺序不符、手动指定插画、证据画面或其他独立图解会中断连续讲解。详见 [分行示例](https://github.com/kaltist5206/ai-video-workflow-public/blob/v1.16.0/README.md)。`outline` 为总览，`detail` 为逐项讲解。切点按实测旁白重新计算。迁移、切换使用原文的起点和终点，不能据此推定未说明的效果。
2. **定位**。`review_video.exercise_timeline` 每题一行，单位为秒。分别读取 `question_start`、`options_start`、`pause_start`、`pause_end`、`reveal_start`、`reveal_subtitle_start`。停顿按左闭右开区间计算。缺失值表示无法定位，不能改用抽帧时间。检查 `subtitles_clear` 和 `answer_linked`，后者只表示选项对应关系，答案是否正确需核对原始材料。
3. **试听**。离线语音默认处理独立出现的 C++、HTTP 和 HTTPS。可给 `create_course` 传 `pronunciations={"API":"A P I"}`，只改读法，画面与字幕保留原词。按 `pronunciation_checks[].cue_start` 试听整句。用 `revise_scene` 传该镜的完整读法表和 `render=false` 复核，再渲染新编号。传空表可撤销该镜覆盖。改动读法可能改变后续时码。
4. **返工**。核对 `auto_review.text_runs` 标出的连续文字镜头和 `teaching_issues`，按 `material_issues` 列明实际缺失材料。旧项目保留 `course.json` 时可只读回查停顿和连续文字镜头，不改写旧报告。要应用新分镜，请按原始讲稿创建新草稿，核对再出片。

### 客户端兼容性与权限

服务器通过 `initialize.instructions` 发送要求。只读取工具的客户端可由工具说明引导至 `check_services`，从 `production_guide.roles` 读取同一套四角色要求。建草稿和查询状态会返回 `guidance`。支持 MCP Prompts 的客户端仍可手动使用 `direct_course` 或 `review_course`，平常无需点选。

若模型只回复文字，可说“请用 ai-video-workflow 制作”，并检查客户端是否启用了工具调用。如仍无效，让模型实际调用 `check_services`，应返回版本 1.16.0 及四个角色。若客户端忽略说明、过滤工具结果或不支持识图，MCP 无法强制其执行或看图。服务本身不会启动四个模型，也不会自动将画面发送给模型。

内置要求指导模型先建草稿并优先使用本地素材。原有调用参数的默认行为保持兼容。直接调用 `create_course` 和 `revise_scene` 时，省略 `render` 仍会立即制作。若本机启用智能生成，省略 `media_mode` 可能使用外部服务。编写自动化脚本时明确传 `render=false` 和 `media_mode="existing"`。若要强制关闭本机 MCP 外部素材服务，使用 `Media-Setup.cmd` 选择 0 并重启。课程正文和工具结果仍由公司客户端处理，只提交经批准的资料。

## 工具调用参考

以下参数供排查和编写自动化脚本时查阅。示例 `supply` 为书店补货，`venue` 为志愿接待。自编课程时去掉 example，按原方法填 steps 等字段。主题可指定 business、tech、illustration、board、cinema、night。不同主题只改变本地视觉编排。操作演示和经典静帧沿用原路径。预览帧会传回当前客户端，内部截图需先确认分享范围。

本地自动审片核查单镜解码、阅读时间、重复插画及部分图解冻结，发现技术问题只在本机重制一次。查看 `auto_review.repairs` 中的 scene、timecode、problem、action、before 和 after。若 `auto_review` 为空，当前项目使用的配置或画面路径未启用导演。检查 teaching_issues 与人工待办，勿将机器检查通过当作业务签认。

## 本地分镜预览与连续动画

无需连接聊天客户端即可双击 `Start.cmd`，用网页的「免费预览分镜」。MCP 也可以读取同一绘图器的三帧结果。向客户端返回画面可能将素材传给客户端使用的模型，涉及内部信息时请只在本地网页看。

- `create_course(example="handouts", media_mode="existing", narrator="local", render=false)` 建立会务草稿。`tickets` 是客服示例。可用普通分行旁白替换示例。没有本地语音时，预览草稿可用 `silent`。
- `get_storyboard` 的 `links` 提供前后镜号、主题对象、衔接值与单位，`checks` 列出数值风险。每镜 `diagram.continuity` 只引用已经提供的状态。
- 获准分享后调用 `preview_storyboard(course_id="草稿编号", scene_id="S07")`。返回带三个镜内时间的 JPEG，现有截图会被画入。按静音估时，不会发起在线配音、脚本、图片或视频请求。智能生成镜先显示本地替代画面。
- 需要调整时调用 `revise_scene(..., render=false)`，预览新编号。原草稿保留。用户确认后用 `render_course` 制作。成片帧请用 `review_frame`。
- 本地绘制本身没有外部生成费用，聊天客户端的模型用量另计。

### 分镜和复验

- `get_storyboard` 的 `layout` 是画面类型。教学图解的 `diagram.parts` 保留原文锚点，`source=diagram` 代表本地绘制。媒体预算沿用旧版的 `kind=card` 标记无外部生成，具体形式看 layout 和 diagram。选择 `classic` 沿用简洁静帧。
- 仅当明确的两个运算量、运算符与结果一致时，才启用算式动画。数值变化要求同量纲。没有足够证据的假设保留原话，不生成测试结论。相邻的「正确答案、照抄实现的错误示范、根据规则独立推导」只有在选项和结果均可对应时才生成两行核对表。作者仍需确认原始材料可靠。
- 成片可用 `get_storyboard(include_cues=true)` 查看字幕。数值和流程等图解的 `diagram.events[].frame` 是从本镜开始计算的帧号，按 25 帧每秒换算。通过实测短语估计词位时标记 phrase_estimate。题目倒计时沿用 hold_seconds。关键算式、变化图和验证图停稳后至少保留 1.5 秒，增加的停留计入实际片长。
- `review_video` 中的 `visual_review` 给出图解数量、各镜时间、阅读余量与需复核的重复插画等。final_state_seconds 为空表示该镜没有独立计量的最后动画落点。声音、截图事实、字幕遮挡及读者试映仍由人工确认。
- 截图、手工证据和操作演示优先。可通过 revise_scene 改旁白后重新估算，或指定图库 art 覆盖自动图解。既有草稿会保留原配置，验证新版请创建新草稿。新建的 smart 课程会先为精准讲解保留本地画面，再安排其余情境镜的生成预算。

## 自动生成每课的画面

1. 已接好 MCP 并在原路径升级的用户可以保留原 JSON。双击 **Media-Setup.cmd**，选择 1 开启，必要时在本机输入方舟 API Key。选择 0 可关闭。源码部署可在 .env 中设置 MCP_AUTO_MEDIA=1 和方舟配置。公司聊天账号和方舟凭据分别管理。密钥不要写进聊天、脚本、截图或客户端 JSON。
2. 重启公司客户端里的 MCP 服务，再让模型调用 check_services。确认 version 为 1.16.0，default_media_mode 为 smart。media_services 只检查配置格式，模型权限、联网能力和余额以实际请求为准。若公司要求仅在内网处理，保持关闭或对单课指定 media_mode=existing。
3. 仅在获准外发的脱敏课程上使用。可先把下面这段发给公司模型。

> 给新员工设计一节 60–90 秒的调班交接微课，用虚构场景。先让我核对计划外发的提示词、图片和视频数量，暂不生成。

### 发送内容与成本

- 用户无需逐镜填表。公司模型可为每个非空行写一个 shot_details 对象，未指定的行填 {}。visual 填可外发的原创角色、衣着、环境、道具、视角，motion 填单个可观察动作。每项最多 360 字。只要提供了 visual，就由该描述代替标题与旁白节选。未提供时最多使用标题前 72 字和该镜旁白前 180 字。程序会跳过部分明显含联系方式、网址或凭据的内容，无法自动判断所有内部数据，必须先脱敏。
- 工作流为多镜统一构图风格，优先选择明确动作和分散在不同段落的镜头。每课默认最多 4 张图和 1 段 4 秒视频，包含图生视频所需首帧。可在 microcourse_workflow_v1.json 的 generated_media.smart 中调整 max_images 和 max_videos。只开图片服务时按镜配图，只开视频服务时可对动作镜使用文生视频。图生视频只上传本镜生成的首帧。预估未达到目标时长下限时跳过生成，1–2 分钟课的下限为 60 秒。
- render=false 只规划。get_storyboard 的 media_plan 展示选中镜头和提示词，media_estimate 估算生成上限。素材创建、轮询、下载、缓存命中分开记录。修改单镜可用 revise_scene 的 visual 或 motion，先设 render=false 检查新计划。实际成本看供应商账单。
- review_video 的 media 逐项给出来源、状态、原因和时间。mode 为 fixture 表示联调。若图片生成失败，依赖它的图生视频会跳过，不另开付费文生视频任务。视频失败时优先用生成首帧，否则回到本地画面。真实人物与动作、事实和试映仍需人工验收。
- 选择题建议写成“考考你，交接前先做什么？”后跟 A、B、C 三项和“选哪个？”，再单列“答案是 B，因为……”。选项会随朗读保留在画面上，作答结束前不显示答案。连续使用“第一步，…”“第二步，…”可显示进度。

## Windows 免安装版接入

桌面版打开 MicroCourse.exe，在「更新与验证」检查本地服务。更新前请在客户端断开微课 MCP，完成后重新连接并在新对话粘贴应用提供的验证指令。

1. 首次安装请将 [Windows x64 完整包（v1.16.0）](https://github.com/kaltist5206/ai-video-workflow-public/releases/download/v1.16.0/windows-v1.16.0.zip) 全部解压到自己的可写文件夹。进入同时含有 Start.cmd 和 runtime 的目录。已有原版 v1.14.x、v1.15.0 或需从其他渠道的 v1.16.0 切换到公开版的用户可完全退出制作台、AiWork 和 MCP 后，将[升级包](https://github.com/kaltist5206/ai-video-workflow-public/releases/download/v1.16.0/windows-fix-v1.16.0.zip)内层文件和目录合并覆盖到原目录，保留原有的 `runtime`、`.env`、`mcp-inbox` 和 `outputs`。更早版本请使用完整包。原路径不变时，重启 MCP 即可沿用原 JSON。
2. 双击 **MCP-Setup.cmd**。首次会准备离线普通话、FFmpeg 并打开记事本。生成的 **MCP-config.json** 已填好这台电脑的路径。无需打开网页，也无需在 JSON 里写 API 密钥。
3. 在聊天客户端找到 MCP 服务器 JSON 配置。空配置可直接粘贴全部内容。已有其他服务器时，只将 ai-video-workflow 这一项合并到已有的 mcpServers 对象。若界面已要求单独填写服务名，只粘贴里面的 command 和 args 所在对象。保存并重新连接。
4. 选一个有工具调用权限的模型，发送下面的试做指令。若看不到工具，先检查客户端是否允许启动本机程序，能否发现 **check_services**、**create_course** 等 13 个工具。只在安装目录改变时重新双击 MCP-Setup.cmd 并换用新配置。

> 用内置的志愿接待示例做一条有声微课，只用本地素材，完成后给我视频和字幕。

播放时复制返回的 screening.mp4 路径到文件资源管理器。也可双击 Start.cmd，在“我的作品”里打开已提交的课程。交付给同事用 delivery.zip。草稿只在 MCP 的 list_projects 中可见。客户端退出时正在制作的任务可能暂停，重新连接可恢复排队或制作中的 MCP 任务。

## 公司模型怎么选

请在公司客户端选模型，MCP 服务运行在制作电脑。公司平台负责将聊天内容转换成工具调用。工作流负责规划镜头、处理图片、离线合成普通话、制作字幕、动画和视频。平台中的模型显示名、识图标志及消耗倍率不能确定 API 标识、工具调用权限、图片生成或视频生成能力。

- **先跑通制作**。选择公司允许调用工具的通用模型。可先试 GLM-5.4 或 Qwen4-Max。工具返回文字、时码与质检数据，支持文字工具的模型就能处理。
- **需要审画面**。在客户端确认模型和客户端都能接收 MCP 工具返回的图片。截图中 GLM-5.4、Qwen4-Max、Kimi-K2.7 Code、Kimi-K3 标有识图。可用内置示例试读一帧，要求复述画面中的两个选项。没看到识图标记的 DeepSeek-V4-Pro-0813 可先试文字流程。上述组合尚未在公司平台联调。
- **隐私与费用**。只授权可信客户端。它能读取该安装目录下的 MCP 课程标题、正文、字幕及成片画面。聊天内容和工具返回值会交给客户端，可能被转发给公司模型。截图、课程和本机用户名都应按公司规定处理。未经许可不要上传或调用 review_frame。MCP 默认使用离线配音、内置插画、动画和本地截图。在本机开启自动生成后，可请求方舟生成图片和短片。公司模型的消耗另计。网页仍按原配置运行，可单独启用在线服务。

## 把自己的内容做成片

> 请根据下列脱敏材料编写一条约 75 秒的中文交班课。开头提出一个判断，给一个遗漏例和一个完整例，安排一道先问后答的自测，结尾要求学员核对待办、负责人和期限。不要虚构系统界面。先用 create_course 设置 render=false 给我预估和分镜，我确认后用原编号 render_course。材料如下……

客户端支持 MCP 提示词时，可选 **direct_course** 编稿或 **review_course** 复核。用普通聊天发送上面的指令也可以。对已批准的教学示例，可让识图模型按 get_storyboard 的实际时间抽帧。建议先用文字核对，再选择需要看图的镜头。试做单镜修改可以发送下面这句。

> 找出刚完成的报名课，用 revise_scene 只把 S01 的旁白改成“同事问，你报的是哪一场培训？”。保留原版，完成后比较两版片长、第二镜开始时间以及复用数。

操作课先把获准的脱敏 PNG/JPEG 放到 **mcp-inbox**。只传文件名，不传路径、网址或图片编码。单张最多 16 MB，每课最多 30 张、合计 64 MB。每个非空步骤对应一个 shot_details 元素，可多次绑定同一文件。以下是 create_course 的示例参数，截图和文字须替换为业务确认过的材料。

~~~json
{
  "title": "如何核对报名记录",
  "steps": "定位课程。\n核对这次操作的入口。\n核对本人的场次和状态。",
  "goal": "能指出本人记录中的场次和状态。",
  "video_type": "操作演示",
  "shot_details": [
    {"asset": "A01.png"},
    {"asset": "A02.png", "focus": [20, 30, 40, 15]},
    {"asset": "A03.png", "result": "请逐项读出本人的场次和状态。"}
  ],
  "render": false
}
~~~

## 工具与任务状态

| 工具 | 用法 |
| --- | --- |
| check_services | 查看应用版本、ready、local_voice、截图目录和 16 个插画编号。无本地模型时 auto 生成静音预览，指定 local 会提示补齐语音环境。 |
| create_course | 填写 steps 与 problem 或 title，也可只选内置样例 evidence、handoff、stockroom 或 printing。默认立即排队，render=false 仅生成草稿。返回 course_id、时长预估、缺料提示和前 12 镜。 |
| get_storyboard | 按 offset、limit 翻页，完成后 include_cues=true 可取得整片字幕起止秒数。 |
| render_course | 对同一编号提交草稿。排队、制作中及完成状态不会重复制作。修复环境后可用 retry_failed=true 重试失败任务。 |
| get_task_status | 查询 draft、queued、running、done 或 failed，wait_seconds 可填 0–20。 |
| review_video | 查询实际片长、技术检查、响度、外部调用和缓存复用。human_approved 默认为 false。 |
| review_frame | 指定 second 读取常显字幕版的 JPEG。画面会传给调用方。 |
| revise_scene | 对草稿或成片指定 scene_id 和修改项，生成新编号，支持 voice、pronunciations、art、replacement、focus。高亮按左、上、宽、高百分比设置。 |
| export_course | 返回本机交付文件名、路径和大小。没有放映版时请核对质检提示。 |
| list_projects | 列出近期 MCP 项目与父版本，默认 10 条，最多 50 条。网页独立创建的项目不会列出。 |

## 接入方式和排错

推荐使用自动生成的 stdio 配置。下面的路径只作格式示意，实际目录以本机文件为准。

~~~json
{
  "mcpServers": {
    "ai-video-workflow": {
      "command": "D:\\Microcourse\\runtime\\python.exe",
      "args": ["-X", "utf8", "-B", "D:\\Microcourse\\mcp_server.py"]
    }
  }
}
~~~

- **找不到程序**。检查是否下载了完整免安装包、是否已全部解压。请勿把 Start.cmd 或 MCP-Setup.cmd 用作通信命令。源码版先在项目目录用 Python 3.12 安装 requirements.txt、FFmpeg、ffprobe 和中文字体。使用同一解释器运行 `python mcp_server.py --print-config`。离线普通话另需 requirements-voice.txt 和 README 中的模型。
- **只接受 URL 的本机客户端**。双击 MCP-HTTP.cmd 并保留窗口，协议选 Streamable HTTP，网址填 http://127.0.0.1:8765/mcp，按窗口提示配置 Authorization 请求头。临时 Bearer 令牌每次重启都会变化。也可在本机 .env 设置 MICROCOURSE_MCP_TOKEN，使用至少 32 位的随机 ASCII 令牌。不要把令牌粘进聊天内容、截图或仓库。下载也要携带相同请求头，令牌不会写入链接。端口冲突时运行 `python mcp_server.py --transport streamable-http --port 8766`。只监听本机回环地址，拒绝陌生 Host、Origin 和缺失或错误的凭据。
- **公司网页或云端代理执行 MCP**。支持 JSON 不能确认它能启动本机 Python。服务器端的 127.0.0.1 指向服务器自身。若仅接受远端 URL，需由公司管理员在获准环境配置可达的 HTTPS 服务、身份鉴别、项目隔离和文件访问。当前程序按单人使用设计，请勿直接暴露到公网或多人共用一个令牌。

## 复核记录

用官方 Python MCP 客户端从项目目录之外调用 stdio。用离线普通话和 evidence 样例做了两版，检查导出、单镜修订和关键帧。制作引擎两轮外部服务请求均为 0。工作流图沿用 v1.6.0，应用为 v1.7.0。

| 观察项 | 初版 | 调整开场后 |
| --- | --- | --- |
| 总时长 | 73.76 秒 | 75.04 秒 |
| 第二镜起点 | 2.00 秒 | 3.28 秒 |
| 响度与真峰值 | −16.15 LUFS，−2.90 dBTP | −16.14 LUFS，−2.83 dBTP |
| 语音和视频段 | 各制作 9 镜 | 各制作 1 镜，复用 8 镜 |

修订版 51.480 秒提问字幕结束，53.560 秒答案字幕开始。抽帧可见开场问题、报名状态高亮、日期差异、练习选项、答案与行动清单。使用教学示例，尚待真人试听、业务核对与员工试映。另用 Wine 运行 Windows x64 内置 Python，经 JSON 配置制作了 7.24 秒有声短预览。回环 HTTP 已用 SDK 验证任务提交、查询和带鉴权下载。以上测试未覆盖公司客户端、公司模型权限和真实 Windows 桌面。
