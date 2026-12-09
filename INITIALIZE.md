# 建立 Home Repo 實例

本檔只負責把範本複製成一個**新的獨立 Git repository**。用途訪談、harness 設定與維護授權在新實例內，依其 `guides/initialization.md` 進行。建立與初始化都不需獨立 review，由你的同意與各步驟的檢查把關。

## 1. 建立

```sh
/path/to/framework-checkout/scripts/create-instance.sh /path/to/my-home-repo
```

目標要在框架 checkout 之外、不存在或為空目錄，且不在任何 Git working tree 內（避免實例被其他 repository 當成未追蹤檔案）。不符合時腳本不寫入任何檔案並以非 0 結束，請換目標目錄。成功時會印出框架 commit，初始化時記入 `SETUP.md`。

範本中隱藏的 `.agents/`（`home-*` 與預載的第三方 skills 及其授權檔）會一併複製。預載只代表檔案已複製，是否被 harness 載入在初始化的第 3 步確認。新實例預設**沒有 remote**；跨機同步要等初始化時另外決定 private remote。

## 2. 在新實例中初始化

在新目錄啟動你的 harness（GitHub Copilot CLI、Claude Code、Codex CLI、Pi 或 OpenCode），要求「初始化這個 Home Repo」。Agent 會讀新實例的 `AGENTS.md`，經 `home-init` skill 進入初始化 guide：先做唯讀的位置與 remote 檢查，再以預載的 `grill-me` 分輪問你用途、harness 與資料邊界等問題，每題附推薦答案，等你回答。Harness 沒有自動發現 skills 時，請它直接讀 `.agents/skills/home-init/SKILL.md`。

## 之後更新框架

框架有新版本時，不要整包覆蓋實例。以框架的 `git diff <舊 commit> <新 commit> -- instance-template/` 產生變更提案，依實例的 `guides/review.md` 審查後再套用，並在實例跑 `python3 scripts/check.py`；skills 的變更另依實例的 `guides/skills.md` 驗證。Memory、Wiki、sources 與紀錄不屬於框架檔案，不被更新覆寫。
