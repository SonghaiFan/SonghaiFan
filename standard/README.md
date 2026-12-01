# 仓库维护标准

## 分类与审核

审核覆盖 SonghaiFan 名下所有未归档的仓库。每个仓库只能有一个分类。同一仓库添加多个分类 topic 或多个系列 topic，均视为违规。未分类的仓库应补上 topic 或移到 Frankfsh。

- **系列（`*-series`）**：必需公开、非 fork、有描述，默认分支为 `main`。须有单一 `README.md` 和 LICENSE 文件，不再拆分 `README.zh-CN.md` / `README_zh.md`；`README.md` 须含系列页脚起止标记。双语项目在同一份 `README.md` 内采用“英文段落 + 空一行中文段落”逐段对照；仅面向中文用户的应用（如 `frankie-dictionary`、`frankie-owspace-api`、`frankie-werewolf`）只保留中文 `README.md`；主页仓库 `SonghaiFan/SonghaiFan` 的 `README.md` 保持纯英文。至少有一个由 `pull_request` 或 `push` 触发的测试或构建工作流，且各符合条件的 CI 在默认分支上的最近一次已完成运行不得失败。Pages 部署和页脚同步不算 CI。须启用 Secret scanning、Push protection 和 Dependabot alerts。
- **系列建议项**：使用统一图标 `.github/brand/icon.svg`。使用 GitHub Pages 时设置仓库主页链接。在 README 末尾加右对齐签名。开启合并后删除分支，关闭 Wiki 和 Projects。为默认分支启用名为 `Protect default branch` 的 Repository Ruleset（目标 `~DEFAULT_BRANCH`：禁止删除、禁止 force-push、要求 PR 合并且 0 审批；仅放行 Repository Admin 与 `songhaifan-series-sync` GitHub App）。建议项缺失记为警告，图标迁移期间也适用。
- **基础设施（`songhai-infra`）**：必需有描述。公开仓库还须启用上述三项安全设置。此主页仓库自动归入基础设施。
- **例外（`songhai-exception`）**：用于无法转移的仓库，例如私有 fork。只检查上述三项安全设置，未启用时记为警告。

自动审核依赖 GitHub App 能读取所有仓库。无法验证的项目记为 `unknown`。公开审核只发布私有仓库按分类和规则汇总的计数。系列同步按 GitHub topic 识别 Frank、Franklin 和 Frankie 的成员：只有检测到系列 topic 的公开仓库才会收录进 Profile README 和系列页脚，其他仓库一律不收录。新项目先在 Frankfsh 创建，通过对应分类的审核后再移到主账号。

## README 与 GitHub Pages 职责边界

- **README（面向开发者 Developer）**：聚焦于让开发者快速理解技术架构、在本地跑通与调试，以及顺利 Fork 和提交 PR。不写冗长的终端用户操作手册或产品营销长文，用户向介绍统一引流至官网或 GitHub Pages。
- **GitHub Pages（面向用户 User）**：
  - **紧扣 App 美术风格，措辞与排版简练**：沿用应用自身的色彩、字体、视觉素材、原创插画与真实界面截图/实录，聚焦提炼每个 App **最独特的核心卖点与设计初衷**（不放“德州扑克怎么玩”“塔罗牌阵是什么”“狼人杀基础规则”这类通用科普小组件），全页紧凑精炼。
  - **严格面向真实用户，而不是开发者或作者自己**：直接讲产品体验、核心玩法与直接打开/使用入口；禁止在落地页解释内部编程实现、存储机制、静态预览限制或自我免责式的管理规范（如 `localStorage`、`sessionStorage`、`Supabase`、`JSON`、`API catalog`、`内存 Map`、“本介绍页为静态预览不调用模型”、“无个人信息的演示客户端”等），也不出现 `git clone`、`npm ci`、`.env`、目录结构或贡献流程，仅在页脚保留低调的 GitHub 源码入口。（面向开发者的开源库 / API 除外：其 Pages 讲集成与效果演示，README 仍聚焦仓库本身的开发与贡献。）

## 系列 README 顺序（面向开发者）

1. 带图标的标题 + 一句话技术定位
2. 精简链接行（Website / App · Issues · 如有 Docs；不再单独放语言切换文件链接）
3. 一张精简预览图（快速建立视觉上下文；无 UI 的 CLI / Skill 可省略）
4. Quick Start / 本地运行（前置环境、安装、环境变量、启动命令）
5. Architecture & Structure / 技术栈与目录结构（核心技术栈 + 关键目录入口）
6. Development & Testing / 开发与测试（`lint` / `typecheck` / `test` / `build` 命令）
7. Contributing / 参与贡献（Fork → 分支 → 本地校验 → PR 流程）
8. License / 许可证
9. 系列页脚（`<!-- series-footer:start/end -->`）
10. 右对齐签名

## 维护周期

- 每 6 小时自动同步系列内容。
- 每周自动审核仓库，处理失败的 CI，并首次回复外部 PR 和 issue。
- 每月处理依赖更新 PR。
- 每季度复核仓库分类和系列成员。

## 转移清单

1. 记录 Git refs、Pages 地址及配置、仓库主页、secret 名称和 Vercel 项目链接。
2. 检查目标账号是否有同名仓库，以及 fork 网络是否允许转入。
3. 发起转移，由目标账号接受。
4. 重新连接 Pages、Vercel 等部署，检查所需 secrets 和权限。
5. 更新本地 Git remote，验证仓库和部署 URL。GitHub Pages 的旧 URL 不会重定向，需更新引用。
