# bin-agy-title

[English](README.md) | **简体中文**

让 **Google Antigravity**（App / IDE / CLI）的话题标题跟上你正在做的事情：自动命名为「类别 emoji + 对象｜目标」，话题再多也好找。

| 原来的标题 | 更容易找回的标题 |
| --- | --- |
| Antigravity Adaptation Issue | 🧩 bin-agy-title｜Antigravity 适配开发 |
| Email Verification Issue | 🧩 邮箱验证码｜过期排查 |

## 致谢

本项目是 [oil-oil/oil-codex-title](https://github.com/oil-oil/oil-codex-title) 与 [zengzengbin/bin-claude-title](https://github.com/zengzengbin/bin-claude-title) 的 **Google Antigravity 原生插件移植版**。  
**衷心感谢原作者 [oil](https://github.com/oil-oil)**：命名规范（「emoji 对象｜目标」结构、类别体系、主线稳定与语言跟随规则）与整体设计思路均源自原项目；本项目沿用 [MIT 许可证](LICENSE) 并保留原作者版权声明。

## 工作方式（针对 Antigravity 的平台适配）

Antigravity 的本地会话管理接口（`ConversationService/UpdateConversation`）所需的连接地址与 CSRF 令牌仅注入在主 Agent 的 `run_command` 终端环境中，不直接暴露给 Hook 或 MCP 子进程；同时 Antigravity 的 `PreInvocation` 在单轮工具循环中会多次触发，且注入的 `systemMessage` 会持久保留在对话历史中。因此本插件做了以下原生适配：

1. **按用户轮次去重的 `PreInvocation` Hook（`scripts/title_hook.py`）**：
   - 对 `lastUserInput`（剥离时间戳等动态元数据后）做哈希去重，保证同一轮内多次工具调用不重复计数、不重复注入，保护 Prompt Cache；
   - **严格主会话白名单**（与 `bin-claude-title` 设计一致，未知会话默认跳过）：必须同时满足存在桌面端浏览记录（`annotations/<id>.pbtxt` 含 `last_user_view_time`）、在 `conversation_summaries.db` 中为顶层非 Agent 会话（`agent_name=""`、`parent_conversation_id=""`、`nesting_depth=0`、`battle_id=""`）、且轨迹库 `conversations/<id>.db` 为主对话类型（`trajectory_type=4`、无 `parent_references` 分叉引用、无 `battle_mode_infos` 竞技场标记、非 `voice_chats` 语音通话）。Subagent 子代理、`/swarm` 蜂群 Worker（即使在面板点开查看过或 `fork` 分叉过）、`/boost` 派生代理、`run_workflow`、`/btw` 侧边提问、分叉会话、Arena 模型对比、语音模式、无头 CLI / 后台定时任务、已归档与已置顶会话全部自动排除；
   - 只读解析 `<app_data_dir>/annotations/<conversationId>.pbtxt` 获取当前标题：前 3 个用户轮次内若标题尚不符合「emoji 对象｜目标」则注入完整规则，之后每 10 个用户轮次注入精简复核提示；其余轮次零注入。
2. **官方 `ConversationService` 改名脚本（`scripts/set_title.py`）**：
   - 当主 Agent 判断需要改名时，可与当轮首个工具并行执行 `set_title.py "<新标题>"`（无需额外增加对话轮次）；
   - 先调用 `GetConversation` 二次校验顶层会话（非 `parentConversationId` 子会话）与未置顶状态，再调用 `UpdateConversation` 实时刷新侧边栏标题。

## 安装

要求：Google Antigravity（2.0 App / IDE / CLI）、Python 3（跨平台支持 Windows / macOS / Linux）。

```powershell
git clone https://github.com/zengzengbin/bin-agy-title
cd bin-agy-title
python install.py
```

安装脚本会把插件复制到 `~/.gemini/config/plugins/bin-agy-title/`（重复运行幂等，自动保留 `state/` 与 `paused` 状态文件）。Antigravity 会自动发现并加载该插件，无需手动修改 `config.json`。

## 日常控制

- **面板一键开关**：在 Antigravity 侧边栏 **Customizations → Installed → Plugins** 中直接启用/禁用 `bin-agy-title`。
- **命令行快捷控制**（在 Antigravity 会话终端中）：
  - 查看当前话题命名状态：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --status`
  - 固定当前话题标题：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --pin`（或在 UI 侧边栏直接 Pin 该会话）
  - 取消固定：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --unpin`
  - 全局暂停 / 恢复：`python ~/.gemini/config/plugins/bin-agy-title/scripts/set_title.py --pause` / `--resume`（等价于创建/删除 `~/.gemini/config/plugins/bin-agy-title/paused`）

## 已知边界

- 改名发生的轮次会在聊天折叠步骤中多出一条 `run_command` 调用记录；无需改名的轮次完全无痕。
- 若项目开启了严格终端网络沙箱（`proceed-in-sandbox`）拦截对本地 `localhost:<LS_PORT>` 的 HTTP 请求，需放行该脚本在沙箱外执行。

## 许可证

[MIT](LICENSE)，版权归原作者 oil 与本移植版作者共有。
