# bin-agy-title

[English](README.md) | **简体中文**

让 **Google Antigravity**（2.0 App / IDE / CLI）的话题标题自动跟上你正在做的事情：命名为「类别 emoji + 对象｜目标」，话题再多也能一眼找回。

| 原来的标题 | 更容易找回的标题 |
| --- | --- |
| Antigravity Adaptation Issue | 🧩 bin-agy-title｜Antigravity 适配开发 |
| Email Verification Issue | 🧩 邮箱验证码｜过期排查 |

## 致谢

本工具沿如下链条移植而来，命名规范（「emoji 对象｜目标」结构、类别体系、主线稳定与语言跟随规则）与整体设计均源自原作者 **[oil](https://github.com/oil-oil)**：

[oil-oil/oil-codex-title](https://github.com/oil-oil/oil-codex-title)（MIT，Codex 原版）  
→ [zengzengbin/bin-claude-title](https://github.com/zengzengbin/bin-claude-title)（MIT，Claude Code 桌面端移植）  
→ **bin-agy-title**（本工具，Google Antigravity 原生插件移植，沿用 [MIT 许可证](LICENSE)）

## 实现方式

### 机制总览

```text
用户在 Antigravity 主对话发送消息
   │
   ▼
Language Server 触发插件 PreInvocation Hook（stdin 传入 conversationId / transcriptPath / lastUserInput）
   │
   ▼
scripts/title_hook.py
   │  1. 严格 5 层主会话白名单校验（非顶层桌面主对话直接输出 {} 退出）
   │  2. 剥离动态元数据后按 lastUserInput 哈希去重（单轮内多次工具循环不重复触发）
   │  3. 只读解析 annotations/<id>.pbtxt 当前标题与弹性调度：
   │       · 首次未格式化 → 仅注入 1 次完整 naming_rules.md（full）
   │       · 第 2~3 轮仍未格式化 → 仅发单句短唤醒（nudge，复用历史首轮规则）
   │       · 满 8 轮复核 → 遇长消息自动延后至 ≤30 字轻量轮注入（最多 +3 轮兜底）
   │       · 其余轮次 → 输出 {} 静默退出，每次注入记入 200 条滚动上限日志
   ▼
Language Server 将规则作为 systemMessage 追加到当轮轨迹末尾（不破前序 Prompt Cache）
   │
   ▼
主 Agent 先聚焦规划用户主任务，最后顺带判断标题
   │  已合规且主线未变 → 什么都不做
   │  需改名 → 搭便车与当轮工具同批并行调用 scripts/set_title.py "<新标题>"（0 额外轮次）
   ▼
set_title.py 调官方本地接口 ConversationService（GetConversation 二次校验 → UpdateConversation）
   │
   ▼
Antigravity 侧边栏标题实时刷新为「emoji 对象｜目标」
```

### 不打扰主任务

命名只是顺带的事，以下设计保证它不抢主 Agent 的注意力、不拖慢回复：

- **先做正事**：注入提示要求主 Agent 先聚焦规划用户请求，最后再顺带判断标题，且不在回复中提及。
- **一轮只注入一次**：`PreInvocation` 在同一轮的每次工具循环都会触发，按用户输入哈希去重，一轮最多注入一次；连续发送相同内容（如「继续」）仍按多轮计数。
- **完整规则只注入一次**：首次未合规时注入完整规则；第 2~3 轮仍未合规只发一句短唤醒，复用历史里的规则。
- **复核挑空闲轮次**：满 8 轮的复核遇到长消息会延后，等到 30 字以内的轻量轮次再注入，最多延后 3 轮。
- **不漏改**：前 3 轮非纯寒暄请求若主 Agent 在当轮仍忘了改名，`Stop` Hook 会在回合正常结束时静默拉住补改 1 次（已合规或纯寒暄则 0 感知直接放行）。
- **改名尽量不加轮次**：需要改名时尽量与本轮其他工具调用同批并行执行 `set_title.py`。
- **不破缓存**：注入内容追加在当轮轨迹末尾，前序 Prompt Cache 照常命中。
- **已合规不动**：标题合规且主线未变时什么都不做；提交、推送、测试、继续、临时排错都不算换主线。
- **只管顶层主对话**：5 层白名单拦截子 Agent、/swarm、/btw、分叉等会话（见下文）。

### 与 Claude 原版的关键差异

| 差异点 | `bin-claude-title`（Claude 桌面端） | `bin-agy-title`（Google Antigravity） |
| --- | --- | --- |
| **插件形态** | 写入 `~/.claude/settings.json` 注册单脚本 Hook | 标准原生插件 `~/.gemini/config/plugins/bin-agy-title/`（支持面板一键启停） |
| **生命周期事件** | `UserPromptSubmit`（每条用户消息仅触发 1 次） | `PreInvocation`（单轮工具循环每次调模型前均触发，故新增输入哈希去重） |
| **读当前标题** | 扫描 `%LOCALAPPDATA%\Claude-Data`（仅限 Windows） | 只读 `<app_data_dir>/annotations/<id>.pbtxt`（兼容原始 UTF-8 与八进制转义，跨平台支持 Win/macOS/Linux） |
| **改名通道** | 内置 MCP `mcp__ccd_session_mgmt__set_session_title` | `run_command` 调 `set_title.py` → 本地 Connect RPC `ConversationService/UpdateConversation`（LS 地址与 CSRF 令牌仅注入在 Agent 终端环境，不注入 Hook/MCP 子进程） |
| **上下文留存** | `additionalContext` 仅当轮瞬时附加 | `injectSteps`（`systemMessage`）保留在轨迹历史中，通过单轮去重 + 合规跳过控制在极低体积 |

### 严格 5 层主会话白名单（未知默认一律跳过）

为避免向衍生代理或分支会话注入无关提示，Hook 采用严格白名单，**必须同时满足全部 5 项条件**才放行（单次只读校验实测约 `4.3ms`）：

| 层级 | 只读数据源 | 放行条件 | 自动拦截的非主会话 |
| --- | --- | --- | --- |
| **1. 非语音模式** | `voice_chats/<id>.json` | 文件不存在 | 实时语音通话（Voice Mode） |
| **2. 桌面端已浏览** | `annotations/<id>.pbtxt` | 文件存在且含 `last_user_view_time`，未 `archived`（侧栏 UI 置顶仍参与命名） | `/btw` 侧边提问、无头 CLI `agy -p`、未打开过的后台任务、未落盘未知会话 |
| **3. 顶层非 Agent 索引** | `conversation_summaries.db` | 记录存在，且 `agent_name=""`、`parent_conversation_id=""`、`nesting_depth=0`、`battle_id=""` | 所有内置/自定义 Subagent、`/swarm` 全部 Worker（含在面板点开查看过或分叉的）、`/boost` 派生代理、`run_workflow`、Arena 模型对比 |
| **4. 主对话轨迹类型** | `conversations/<id>.db` | `trajectory_type == 4`（主 Cascade），无跨会话 `parent_references`（保留同会话消息编辑回退），且 `battle_mode_infos` 为空 | `/btw`（`type=22` 且有跨会话 `parent_references`）、分叉会话、内联编辑/终端生成轨迹 |
| **5. 起始轨迹与 API 兜底** | `transcript.jsonl` + `set_title.py` | 首步 `step_index == 0` 且有显式用户输入；改名脚本二次校验 `rootConversationId == self` 且无 `automation` 标签 | 中途分叉会话、`CreateConversation` 自动化任务 |

### 与 Antigravity 内置起名的关系

Antigravity 会在首轮自动生成英文/自然语言短标题（写入 `annotations.title` 或 `state.summary`，如 `Antigravity Adaptation Issue`）。两套机制自然衔接：正事会话在前 3 轮内被覆盖为结构化的「emoji 对象｜目标」；纯寒暄或信息不足时按规则不改名，保留内置标题兜底。

### 文件清单

- `plugin.json` / `hooks.json` / `assets/logo.svg`：Antigravity 原生插件清单、Hook 声明与图标
- `scripts/title_hook.py`：`PreInvocation` 5 层白名单校验、单轮输入去重、`.pbtxt` 解析、按需规则注入，以及 `Stop` 漏改兜底
- `scripts/set_title.py`：`ConversationService` 官方接口改名及 `--status` / `--pin` / `--pause` 命令行控制
- `scripts/naming_rules.md`：命名结构、20 个类别 emoji 与主线稳定性规则（想换 emoji 直接改此文件，重装后生效）
- `install.py`：跨平台幂等安装器（自动保留运行时 `state/` 与 `paused`）

## 实现效果

2026-11-27 在 Google Antigravity 2.0 桌面端（Windows，`hub-2.35.2`）实测：

### 1. 脚本与链路单元测试

| 测试项 | 结果 |
| --- | --- |
| `.pbtxt` 原始 UTF-8 字节与八进制转义双格式解码（含 emoji 与全角 `｜`） | ✅ |
| `n=1..3` 未格式化标题注入完整规则；改好后 `n=2..7` 静默输出 `{}` | ✅ |
| 单轮内多次工具循环（含 `<ADDITIONAL_METADATA>` 时间戳变化）哈希去重不重复注入 | ✅ |
| `n=8`（每 8 轮）定频注入 2 行精简复核提示 | ✅ |
| `paused` 全局暂停与本地 `state/<id>.pinned` 拦截（UI 置顶放行） | ✅ |
| Windows `cmd /c` 真实插件目录调用与 `GetAllPlugins` 动态发现（`disabled: false, hasHooks: true`） | ✅ |

### 2. 本机 137 条真实历史会话全量白名单回归

| 会话样本分类 | 数量 | 白名单判定 | 结论 |
| --- | --- | --- | --- |
| 桌面端真实顶层主对话 | 52 条 | 全部放行（52/52） | ✅ 0 漏判 |
| Subagent / `/swarm` / `/boost` 多级代理（`depth=1~2`） | 79 条 | 全部拦截 | ✅ 0 误放 |
| 在 UI 面板点开查看过（已生成 `.pbtxt`）的 Swarm Worker | 2 条 | 全部拦截 | ✅ 靠 `conversation_summaries.db` 精准识别 |
| `/btw` 侧边提问分支会话（`step_index=101`, `type=22`） | 1 条 | 拦截（`set_title.py` 亦优雅跳过 404） | ✅ 第 1 轮起 0 token 注入 |
| 实时语音通话（`voice_chats/`）与无索引目录 | 3 条 | 全部拦截 | ✅ 0 误放 |

### 3. 端到端真实会话表现与上下文开销

- **实时改名**：当前移植开发主对话通过 `ConversationService/UpdateConversation` 实时由 `Antigravity Adaptation Issue` 刷新为 `🧩 bin-agy-title｜Antigravity 适配开发`，侧边栏立即生效；第 8 轮自动触发精简复核提示，主线未变保持静默不打扰。
- **缓存与上下文成本**：注入消息追加在当轮轨迹末尾，**100% 命中前序 Prompt Cache**；按脚本自带的粗略估算，首次命名提示约 `520 tokens`（8 行）+ 1 次可并行的脚本调用，此后每 8 轮复核提示约 `120 tokens`，20 轮长对话累计约 `760 tokens`。

## 安装

要求：Google Antigravity（2.0 App / IDE / CLI）、Python 3（跨平台支持 Windows / macOS / Linux）。

```powershell
git clone https://github.com/zengzengbin/bin-agy-title
cd bin-agy-title
python install.py
```

安装脚本会把插件复制到 `~/.gemini/config/plugins/bin-agy-title/`（重复运行幂等，自动保留 `state/` 与 `paused` 状态文件）。Antigravity 会自动发现并加载该插件，无需手动修改 `config.json`。

## 日常控制与卸载

- **面板一键开关**：在 Antigravity 侧边栏 **Customizations → Installed → Plugins** 中直接启用/禁用 `bin-agy-title`（实时生效，无需重启）。
- **命令行快捷控制**（在 Antigravity 会话终端中）：
  - 查看当前话题命名状态与累计注入量：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --status`
  - 查看全局注入日志与 Token 统计（自动保留近 200 条）：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --stats`
  - 固定当前话题标题：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --pin`（仅本地 `--pin` 锁定标题；UI 侧栏置顶仍参与自动命名）
  - 取消固定：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --unpin`
  - 全局暂停 / 恢复：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --pause` / `--resume`（等价于创建/删除 `~/.gemini/config/plugins/bin-agy-title/paused`）
- **完全卸载**：删除 `~/.gemini/config/plugins/bin-agy-title/` 目录即可。

## 已知边界

- 改名发生的轮次会在聊天折叠步骤中多出一条 `run_command` 调用记录；无需改名的轮次完全无痕。
- 若项目开启了严格终端网络沙箱（`proceed-in-sandbox`）拦截对本地 `localhost:<LS_PORT>` 的 HTTP 请求，需放行该脚本在沙箱外执行。

## 许可证

[MIT](LICENSE)，版权归原作者 oil 与本移植版作者共有。
