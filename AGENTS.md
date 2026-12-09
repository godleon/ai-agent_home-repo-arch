# 公開 Home Repo 框架

此 checkout 與 `instance-template/` 都是公開範本。只放通用內容與虛構示例。使用者的記憶、來源、設定與紀錄只寫入獨立實例。

- 建立實例依 [INITIALIZE.md](INITIALIZE.md) 操作。初始化及指定範圍的重新設定由 owner 同意後套用。[審查界線](instance-template/guides/review.md)
- 修改框架須提出方案並取得獨立 review。修改 adapter 時，查核對應版本的官方來源並標出實測範圍。[審查流程](instance-template/guides/review.md)
- 必要資訊先查證。仍需 owner 決定時用 [grill-me](instance-template/.agents/skills/grill-me/SKILL.md) 詢問，等答覆再繼續相依工作。沿用已確認的答案和授權範圍。
- 新增或修改任何 skill 時，先用 [skill-creator](instance-template/.agents/skills/skill-creator/SKILL.md) 並[驗證結果](instance-template/guides/skills.md)。第三方內容保留固定來源、授權與適配紀錄。[來源清單](instance-template/ATTRIBUTION.md)
