# AGENTS.md

本文件是本仓库唯一的协作规则载体，只做目录：写清入口、约束与去哪读细节，不搬正文。
细节在 `README.md`（现状与边界）、`DECISIONS.md`（为什么这么定）、`TASKS.md`（在做什么）、`MANIFEST.md`（用了谁的代码）。冲突时以本文件为准。
任何 `.cursorrules`、`CLAUDE.md`、`copilot-instructions.md` 若存在，只能写一行「规则见 AGENTS.md」，不得复制内容。

## 1. 命令入口

| 场景 | 命令 | 备注 |
| --- | --- | --- |
| 安装依赖 | `npm ci` | 禁止 `npm install`，锁文件是唯一真相源 |
| 开发 | `npm run dev` | 经 `vp` 转 Vite+ |
| 类型检查 | `npm run typecheck` | `tsc --noEmit`，不含测试文件以外的产物 |
| 单测 + 覆盖率 | `npm run test` | Vitest |
| 格式检查 | `npm run format:check` | |
| Lint | `npm run lint` | 警告即失败 |
| 样式检查 | `npm run stylelint` | |
| 死代码 / 重复 | `npm run deadcode` / `npm run dupes` | `knip` / `jscpd` |
| E2E | `npm run test:e2e` | Playwright (`@playwright/test`) 驱动本机 Chrome 对 Vite dev server 做 web-shell 冒烟；打包 UI 另由 `scripts/verify-s06.mjs` 的 WebDriver 路径覆盖，需真实浏览器与 `tauri-driver` |
| **全量验收** | **`npm run verify`** | 唯一验收入口，提交前必须通过 |
| sidecar 构建 | `npm run sidecar:build` | PyInstaller |
| 打包 | `npm run tauri build` | 每平台单独构建，无交叉编译；默认 `bundle.targets` 为 `["deb","rpm"]`，其余平台需 `--bundles` |

自动化入口优先走 `pwsh -NoLogo -NoProfile -File`，Git 钩子与 `scripts/verify.ps1` 的门禁逻辑集中在 `.ps1`；`scripts/*.mjs` 依据 DECISIONS.md D-004 豁免保留为校验与构建实现，`package.json` 中的 `node scripts/*.mjs` / `vp` 直接入口以及 CI 直接调用 bash/python/node 均属该豁免范围（2027-02-17 复核）。

## 2. 要改哪里，先读哪里

| 要动的目录 | 先读 |
| --- | --- |
| `src/`（前端） | `README.md` 的「How it fits together」、`docs/` 对应主题 |
| `src-tauri/`（Rust 桥） | `README.md` 的传输边界一节 |
| `theprivator_sidecar/`（Python） | `docs/` 下与 profile store、fingerprint 相关的说明 |
| `scripts/` | 本文件 §1、`TASKS.md` 中对应任务的完成判据 |
| 协议字段（前后端两侧） | `README.md` 的 strict-key parsing 与 redaction 两条硬规则 |

## 3. 禁止清单

- `any`；需要未知类型时用 `unknown` 再收窄。
- `@ts-ignore`；用 `@ts-expect-error` 并在同一行或上一行写明原因。
- `git commit --no-verify`、跳过钩子、跳过签名。
- 新增 `.cmd` / `.bat`；调用 `cmd.exe /c`、`powershell.exe`。
- 自证式测试：mock 掉待验证的核心逻辑，或断言复用实现内部常量。
- 猜测性推进：命中 §5 任一情形必须先问。
- 未跑校验就宣称「已完成」；把失败说成「环境问题」而不定位。
- 提交信息只有 `update` / `fix bug` / `小改动` 这类无信息量内容。
- 注释掉的代码块留在仓库里。
- 第三方二进制、厂商源码、隔离语料入库；密钥、`.env`、凭据入库。
- 功能重复的依赖（同一能力装两套）。
- 擅自升主版本；升级前不比对变更说明。
- 用「应该 / 大概 / 理论上」描述未执行的验证。

## 4. 硬性约束

- TypeScript：`strict` 全开，含 `noUncheckedIndexedAccess`、`exactOptionalPropertyTypes`、`noUnusedLocals`、`noUnusedParameters`、`verbatimModuleSyntax`、`noImplicitOverride`、`noFallthroughCasesInSwitch`。
- 外部输入边界必须有运行期 schema 校验；本仓库的既有实现是 sidecar 响应的 strict-key 逐字段校验（见 `src/sidecar/`），新增边界沿用同一套，不再引第二套校验库。
- 每次改动必须过 `npm run verify`；失败就修，不得绕过。
- 提交粒度：一次一件事，Conventional Commits，正文写「为什么」，并列出「仍未解决 / 需要真机验证」。
- 新增逻辑必须带测试，覆盖率不得下降。
- 样式必须走 `src/styles/tokens.css` 里的变量；业务样式禁止直接写颜色字面量。
- 不确定的 API 必须查证；查不到时标 `TODO(verify)`，并在交付说明里列出。
- 交付说明四项：改了什么（文件清单 + 一句话意图，对应到具体提交）、验证证据（命令原文 + 退出码）、未验证项（不得隐去）、遗留项；末尾附一行当前未决议清单，无则写「当前无待裁决项」。
- 原子化：重构与行为变更拆两个提交；单提交 ≤400 行（机械性变更不受限，但必须独立提交且与逻辑变更完全分离）；每个提交点都要能 `git bisect` 到可构建、可测、可通过校验的版本。
- 校验通过后立即提交，禁止积压多轮改动。

## 5. 歧义处理协议

必须停下询问的 8 种情形：需求边界不清；多方案取舍不同；不可逆操作；外部资源与凭据；与既有约定冲突；指令内部矛盾；缺乏判据的取舍；根目录新增条目。

不必询问的 3 种情形：代码里能读到的；官方文档、包注册表、搜索引擎能查到的；「怎么执行」这类细节。

提问格式：一次 ≤4 个问题；每题 2–4 个具体选项；每个选项写清「做什么 + 代价」；推荐项排第一；保留自由输入；问完等答复，不得自问自答或边问边做。

## 6. 新增能力前先检索

顺序不可跳级：0 标准库 → 1 本项目既有依赖（禁止引入功能重复的包）→ 2 包注册表 → 3 代码托管平台 → 4 现成工具 CLI → 5 借鉴思路后重写 → 6 完全自研（须附「已检索但未找到」的证据：渠道、关键词、排除理由）。

引入前评估：许可证、维护活跃度、依赖代价、安全记录、测试与 CI、最小够用；工具类还要登记版本号与调用入口（版本漂移不体现在 lockfile 里）。
借鉴 vs 复制的判定依据是**是否存在早于实现的独立决策记录**，不是相似度。读源码学设计必须在 `DECISIONS.md` 留下对照记录（来源 URL、commit hash、读取日期、采纳点、明确拒绝点），且提交时间不得晚于首个实现提交。
「我搜不到」不等于「它不存在」；交付说明里要写清搜过的渠道与关键词。

## 7. 来源留痕

第三方二进制、厂商源码不入库；在 `MANIFEST.md` 登记名称、来源 URL、版本、SHA256、用途、许可结论，许可结论为空即条目不完整。
每个依赖在 PR 描述里写：为什么需要、评估结论、替代方案为什么不行。
复用片段保留原许可头或注明出处链接。
`.gitignore` 必须排除 `node_modules`、构建产物、本地二进制、隔离语料。

## 8. 清理与删除授权

三层触发：增量（每次提交，由钩子与 Lint 自动发现，发现即清不留 TODO）、定期（迭代末或每两周，产出独立 `chore:` 提交，先跑工具拿清单）、阈值（CI 每次运行，`knip` 与 `jscpd` 非零即失败）。
白名单可自主删并列出清单：本次新增文件的残留、静态分析确证无引用且被测试覆盖的代码、注释掉的代码块、CI 已判失败的清理项。
灰名单先提案等确认：用户手写代码、公共导出 API、无测试覆盖的模块、单次批量删超 5 个文件、跨模块删除。
黑名单禁止删除：用途不明、无法排除动态引用、`.git` 历史、仓库外文件；只能旁标 `TODO(verify): 疑似死代码，待确认` 并写依据。
先删后报禁止。不确定就保留并标注。
死代码判定的误报来源：字符串拼接引用、反射或按名解析、动态属性访问、构建工具隐式入口、对外发布的 public API、仅被测试引用的夹具。

## 9. 版本与发布

SemVer 2.0.0；官方正则校验，禁前导零，按数值比较而非字符串排序；`v1.2.3` 不是版本号。已发布版本不改，tag 推送后不改，错了发新版本；`0.y.z` 为不稳定期；弃用必须经次版本发布并保留至少一个次版本过渡。
依赖升级单独成 `chore(deps):` 提交，并与逻辑变更分离。
发布前七项审查全部通过才可称「已发布」：可复现、SHA256 清单、签名、依赖许可、敏感信息、恶意软件扫描 0 检出、变更说明与回滚方案。

## 10. 文档

`README.md` 是一句话定位、业务问题、技术栈与版本、目录结构与职责、安装运行命令、验收标准、已知限制的唯一出处；`DECISIONS.md` 追加写入不覆盖；`TASKS.md` 已决条目不删除，台账条目须含提出时间、问题、解决方法、解决时间；`MANIFEST.md` 表头固定。
任何增删改先改文档、再改代码。文档格式统一 `.md`，不保留同名 `.adoc`。
文档三层校验均由 `npm run docs`（`scripts/docs-verify.mjs`）执行并纳入 `npm run verify` 的 `docs` 步骤：格式（markdownlint）、链接（仓库内相对路径与锚点，不联网取外链）、代码块（默认只抽取不执行，只有 info string 带 `runnable` 标记、且命令命中白名单（只读本地探针与测试运行器）的块才会被实跑，安装/构建/发布/联网类命令一律拦截）。`CHANGELOG.md` 排除在文档门禁之外。当前**没有**「生成脚本产出后 `git diff --exit-code`」的文档与代码一致性门禁，文档口径须人工对照代码维护。

## 11. 豁免

默认不允许豁免。确实要豁免时三条缺一不可：代码中 `// verify-exempt: <理由> ref:<issue>`、CI 豁免清单登记（可穷举、可 diff）、带到期时间自动失效。
