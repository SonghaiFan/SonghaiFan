# 仓库维护标准

## 分类与审核

审核覆盖 SonghaiFan 名下所有未归档的仓库。每个仓库只能有一个分类。同一仓库添加多个分类 topic 或多个系列 topic，均视为违规。未分类的仓库应补上 topic 或移到 Frankfsh。

- **系列（`*-series`）**：必需公开、非 fork、有描述，默认分支为 `main`。须有单一 `README.md` 和 LICENSE 文件，不再拆分 `README.zh-CN.md` / `README_zh.md`；`README.md` 须含系列页脚起止标记。双语项目在同一份 `README.md` 内采用“英文段落 + 空一行中文段落”逐段对照；仅面向中文用户的应用（如 `frankie-dictionary`、`frankie-owspace-api`、`frankie-werewolf`）只保留中文 `README.md`；主页仓库 `SonghaiFan/SonghaiFan` 的 `README.md` 保持纯英文。至少有一个由 `pull_request` 或 `push` 触发的测试或构建工作流，且各符合条件的 CI 在默认分支上的最近一次已完成运行不得失败。Pages 部署和页脚同步不算 CI。须启用 Secret scanning、Push protection 和 Dependabot alerts。
- **系列建议项**：使用统一图标 `.github/brand/icon.svg`。使用 GitHub Pages 时设置仓库主页链接。在英文 README 末尾加右对齐签名。开启合并后删除分支，关闭 Wiki 和 Projects。建议项缺失记为警告，图标迁移期间也适用。
- **基础设施（`songhai-infra`）**：必需有描述。公开仓库还须启用上述三项安全设置。此主页仓库自动归入基础设施。
- **例外（`songhai-exception`）**：用于无法转移的仓库，例如私有 fork。只检查上述三项安全设置，未启用时记为警告。

自动审核依赖 GitHub App 能读取所有仓库。无法验证的项目记为 `unknown`。公开审核只发布私有仓库按分类和规则汇总的计数。系列同步按 GitHub topic 识别 Frank、Franklin 和 Frankie 的成员：只有检测到系列 topic 的公开仓库才会收录进 Profile README 和系列页脚，其他仓库一律不收录。新项目先在 Frankfsh 创建，通过对应分类的审核后再移到主账号。

## 系列 README 顺序

1. 带图标的标题
2. 一句话简介
3. 链接行（单一 README，不再单独放语言切换文件链接）
4. 一张真实截图
5. 项目功能
6. 本地运行
7. 开始前须知
8. 开发
9. License
10. 系列页脚
11. 签名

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
