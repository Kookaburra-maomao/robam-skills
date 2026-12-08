# ROBAM OA Agent 安装协议

用户统一话术：**通过学习 https://aiwork.myroki.com/skill/robam-oa-agent/ 来安装技能**。

当前 Agent 按本机条件完成 `robam-oa` 技能的安装及检查。用户无需选择平台或复制终端命令；网页本身不操作本地文件，安装由当前 Agent 的本机工具执行。安装只增加本技能，不发起 OA 申请、不上传发票，不更改其他技能或系统权限。

## 1. 确认当前宿主、工具和 Python

从当前会话的真实宿主身份确定 `codex` 或 `workbuddy`，后续显式传 `--agent`。不根据磁盘中存在的目录猜测宿主。确实不能确定时可以用 `auto`：它仅识别唯一的会话环境证据（Codex 的 `CODEX_THREAD_ID / CODEX_SESSION_ID / CODEX_CURRENT_THREAD_ID`，或 WorkBuddy 的 `WORKBUDDY_SESSION_ID / WORKBUDDY_THREAD_ID / WORKBUDDY_AGENT_ID`）；无证据或双方证据冲突时停止自动安装并说明需要在目标 Agent 的本机环境运行。

选择本机已有、CA 信任有效的 **Python >=3.10**。macOS 可检查 `python3`；Windows 可检查 `py -3` 或宿主已有解释器。缺少合适版本时说明实际缺项，不自动安装系统 Python、不提升权限。安装器只用标准库，首次安装不需要 Node、浏览器扩展或额外 pip 包。PDF 发票提取需要的 `pdfplumber` 在办理报销时按需使用宿主已有 PDF 工具或隔离 Python 环境，不全局安装 pip 依赖。

没有本机命令及文件工具时，不把浏览网页成功称为已安装。可按 WorkBuddy 当前界面支持的本地技能包导入流程使用页面提供的 ZIP；不得假装已经执行导入。

## 2. 下载并检查安装器

从以下 HTTPS 地址下载到当前会话临时目录，保存文件后先阅读，再运行；不把远程代码直接管道到 shell：

- 安装器：`https://aiwork.myroki.com/skill/robam-oa-agent/robam-oa-install.py`
- 发布清单：`https://aiwork.myroki.com/skill/robam-oa-agent/manifest.json`

由 Agent 替换下面占位符，路径使用安全的参数数组或本机 shell 引号：

```text
<PYTHON> <已下载的robam-oa-install.py> doctor --agent <当前宿主codex或workbuddy>
```

Codex：优先读取已配置的 `CODEX_HOME/skills`；否则复用现有 `.agents/skills/robam-oa` 或 `.codex/skills/robam-oa`。两个位置均已安装时，按当前宿主实际启用位置补充 `--install-dir`，不同时写两个副本。没有安装时复用已有技能目录，均不存在则使用 `.codex/skills/robam-oa`。原有 `robam-oa-flow-expert` 是不同技能，不覆盖、删除或迁移它。

WorkBuddy：优先从当前宿主设置确认启用的技能目录，用 `--install-dir <实际目录/robam-oa>` 指定，或读取已明确配置的 `WORKBUDDY_SKILLS_DIR`。已有 `~/.workbuddy/skills` 时可复用；其余情况不猜测未知路径。WorkBuddy 与 CodeBuddy CLI 的目录规则不能混用。

`doctor` 只读，不创建目录、不写文件、不下载 ZIP。它报告安装位置及权限、当前及最新版本、Python、发布清单访问情况。`browser.status=agent-check-required` 表示安装器不能检测当前 Agent 的浏览器工具，需要由 Agent 自己核实。

## 3. 按实际状态安装或保留

- `ready`：直接用相同宿主及路径参数运行 `bootstrap`；用户已请求安装，无需再问一次。
- `up-to-date`：`bootstrap` 返回 `noop`，不覆盖现有目录。
- `update-available`：报告当前及最新版本、变更；用户本次明确要求更新时执行 `update`。
- `installed-newer`：保留较新版本，不降级。
- `missing-dependencies / needs-agent-context / needs-install-path / incomplete-install`：说明实际缺项，未安装时不宣称成功。网络或 CA 错误不关闭 HTTPS 校验。

```text
<PYTHON> <已下载的robam-oa-install.py> bootstrap --agent <当前宿主codex或workbuddy> [--install-dir <实际目录/robam-oa>]
```

安装器验证同源、SHA256、包大小、技能 ID、版本和 ZIP 路径；安装前须具备主指引、四份业务指引、依赖及界面元数据、发票提取和更新脚本、能力及版本上下文等全部必要普通文件。已安装目录缺少必要文件时报告 `incomplete-install`，不视为最新或直接覆盖；由 Agent 说明缺项并按用户后续指令修复。更新保留本地配置及版本记录，并留下旧版本备份。宿主拒绝写入时遵守其权限机制，说明原因。用户明确要求更新时，可使用安装包内同一工具：

```text
<PYTHON> <实际技能目录>/scripts/robam_oa_release.py doctor --agent <当前宿主codex或workbuddy> --skill-dir <实际技能目录>
<PYTHON> <实际技能目录>/scripts/robam_oa_release.py update --agent <当前宿主codex或workbuddy> --skill-dir <实际技能目录>
```

## 4. 验收安装与 OA 操作能力

确认实际目标中的 `skill.json`、`SKILL.md` 和其引用文件存在，读取当前版本。通过包内工具读取能力及版本上下文：

```text
<PYTHON> <实际技能目录>/scripts/robam_oa_release.py capabilities --skill-dir <实际技能目录>
<PYTHON> <实际技能目录>/scripts/robam_oa_release.py context --skill-dir <实际技能目录>
```

再核实当前宿主是否有可读取及操作网页的浏览器能力，能否访问 `oa.hzrobam.com`。没有浏览器工具时说明“技能文件已安装；当前宿主还需启用浏览器操作能力才能办理 OA”，不把安装成功等同于可代办。不要为检查安装新建或提交测试流程。OA 需要公司网络访问及用户本人登录；实际办单时会话失效再请用户钉钉扫码，不索要密码、验证码或复制会话凭据。

给用户简短报告实际版本、安装位置、安装/更新状态和浏览器能力条件。宿主需要刷新技能列表时使用其支持的方式；未实际验证的 Windows、WorkBuddy 自动发现或跨会话可用性不可声称已通过。安装不会自动提交预算、报销、会议或培训申请；后续按用户本次办理指令执行。
