# GitLab 项目设置清单（如需接入 GitLab）

- [ ] Settings → Repository → Protected branches：`main`，Allowed to merge = Maintainers
- [ ] Settings → Merge requests：Merge method = Merge commit；Pipelines must succeed
- [ ] Settings → Merge requests → Approvals：单人项目可关闭强制审批；多人时至少 1 人（契约目录 2 人）
- [ ] CODEOWNERS 的 `@xiaoc` 改成真实 GitLab 账号
- [ ] Settings → CI/CD → Variables（Masked）：`UBOT_API_KEY` 仅用于需要真实 API 的验收 job；普通单测不注入密钥
- [ ] Labels：`type::feat` `type::fix` `type::docs` `type::chore` `type::refactor`；`mod::ubot`
- [ ] Milestones：`M0 脚手架` `M1 扫描解析` `M2 文本 dry-run` `M3 填写提交` `M4 多模态` `M5 自学时长` `M6 端到端`
- [ ] 首次 push 后建 `v0.0.0` 基线 tag；后续破坏性契约变更升 minor
