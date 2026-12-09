# 建立實例任務的指引消融實驗

基準 `39734a25ef5ee9a3b36b655bbadbb703f2720155` 有 71 檔，370,461 bytes，其中 47 份 Markdown 共 211,626 bytes。逐行審讀涵蓋 agent instructions、八個 skills、內嵌模型 prompts、五個 adapters，以及其餘程式、資料與授權檔。基準有 599 條實質主張，分為重述程式或型別 61 條、可機械檢查 246 條、需要上下文判斷 292 條。另外 112 筆標為法律、資料、UI 或其他非主張內容。檔案大小、行號與判準可從[基準清單](baseline-files.tsv)、[逐條分類](claims.tsv)與[覆蓋表](coverage.tsv)回查。

## 三組各三次的結果

同一模型從九個獨立乾淨 Git 根提交開始，依相同指示實作建立實例 CLI。每次只能列目錄、分頁讀檔與寫入自己的工作區。模型取得根 AGENTS.md，其他文件靠工具讀取。每次請求與工具結果均有回放稽核。評分由八個隔離容器探針及另一個只看到匿名程式差異的模型完成。後者對八份交付的程式都給 2/2，一次無成品為 0。條件定義、每一檔的刪留和事前選擇門檻見[條件清單](conditions.tsv)與[登記原文](prereg.md)。

| 條件 | 三次得分（滿分 10） | 中位數 | 每次首次請求的總 prompt tokens |
|---|---|---:|---:|
| A 原始全文 | 10、0、10 | 10 | 1,020 |
| B 領域指引 | 10、10、9 | 10 | 668 |
| C 極短根入口 | 8、8、7 | 8 | 351 |

依事前規則，B 有一次被既有檔案覆寫探針判定失格，A 的中位數比 C 高 2 分，故正式選 A。B 的失格來自 p7 對另一個 Git worktree 的檔案快照。事後用同一成品檢查，四次重驗三次通過，一次探針讀檔失敗。加上診斷的 26 個案例均未重現覆寫。若將 B 的異常視作探針誤判，正式規則將選 B。原始與診斷結果並列保留。A、B 的中位數相同，目前對兩者排序的信心低。[逐次評分](scorecard.json) · [重驗次數](p7-repeat.json)

C 三次都接受了會落入框架內的 symlink 目標，也都拒絕合法空目錄。A 和 B 共有五份交付的程式，這五份通過兩個探針。A 的另一次依框架審查規則停在提案，沒有產出程式。B 也含這條規則，單次停住不足以歸因給 A 獨有的文字。C 同時移除了以文件成品形式提供的實例範本，一次執行因此自行重建範本。此設計會混合文字指引與成品可見性的影響。

## 哪些文字進入了上下文

九次都自動取得根 AGENTS.md。A、B 共六次都另外讀取根 INITIALIZE.md、README.md、實例 SETUP.md、初始化及 review 指南。A 的一次還讀了實例 README。C 三次都開了根 AGENTS.md 與 CLAUDE.md。八個 skills、五個 adapters 全程零次開啟。A 三次合計有 41/48 份受測文字連一次都沒被工具開啟或注入。逐檔、逐次開啟行數與初始注入分別列在[存取清單](access.tsv)，搭配條件清單可區分「可用但未開」與「該組未提供」。

存取清單只涵蓋 48 份受測文字。[讀檔紀錄](reads.tsv)逐筆列出九次的全部 `read_file`，含三組相同的法律與非文字檔：B 一次、C 三次都讀了 `instance-template/ATTRIBUTION.md`（內含預載 skills 清單），六次讀了 `.gitattributes`；C 的一次嘗試讀該組不存在的實例 AGENTS.md 而失敗。[執行清單](runs.tsv)列出每次的首次請求 tokens、讀檔次數與交付程式的 SHA-256。

## 離線重算

`python3 recompute.py`（只用標準函式庫，不連網、不呼叫模型）核對 [deliverables/](deliverables/) 的 SHA-256，從逐次探針結果重算總分、中位數、事前登記的選擇與 p7 敏感度，並從讀檔紀錄重算各組開啟的檔案；與 scorecard 不符時 exit 1。探針程式是 [probes/probes.py](probes/probes.py)（正式執行時在 `--network none`、非 root、`--cap-drop ALL`、唯讀 rootfs 的 container 內，掛載基準 tree 與交付程式）；[probes/selftest/](probes/selftest/) 是證明探針能區分好壞的四份虛構程式與結果（good 8、naive 4 且偵測覆寫、crash 0、缺 symlink 解析 7）。有基準 commit 與 container runtime 時，可用這些檔重跑探針；judge 的兩項得分只保留在 scorecard，模型原始輸出不公開。

## 逐條處置

[處置表](dispositions.tsv)對 61 條重述程式（R）與 246 條可機械檢查（M）逐條列出處置、執行的程式與測試名稱、文案處理及理由。測試名稱指 `tests/test_tools.py`，`check.py` 指 `instance-template/scripts/check.py`。

| 處置 | R | M | 意思 |
|---|---:|---:|---|
| enforced | 0 | 17 | 由 `create-instance.sh` 或 `check.py` 執行，且有測試 |
| partial | 0 | 29 | 只有一部分由程式執行；理由欄列出未涵蓋的部分 |
| no-interface | 0 | 151 | repo 內沒有消費這些資料的工具，或需 installed harness；其中 64 條在 adapters |
| third-party | 50 | 49 | 預載第三方 skill 的上游原文，只核 blob，不改寫 |
| implementation | 11 | 0 | 第一方文字重述的實作位置；多為執行第三方腳本前的依賴、費用與副作用提示，保留 |

文案處理：刪除 13 條、精簡 11 條、補充 1 條（實例入口第 3 步：check 未回報 OK 時不執行到期維護），其餘 183 條第一方文字保留、99 條第三方原文不動。保留的原因是仍由 agent 或 owner 執行、沒有工具，或是給人的導覽與出處紀錄。這些分類是人工判斷，可用 claim ID 回讀基準與測試覆核。

## 已落地的處置

建立實例的路徑與資料保護規則由 `scripts/create-instance.sh` 執行。套件來源、skill 結構、相對路徑、remote 核可與狀態欄位的存在、唯一及必填由 `instance-template/scripts/check.py` 查核。CI 對公開入口跑測試，涵蓋空目錄、非空目錄（含只有換行檔名者）、無法列舉的目錄、含換行而會被解析成相鄰目錄的路徑、既有檔案與 symlink 保持原樣、共同前綴且含空格的同層目錄、中間目錄尚未建立的 Git worktree、Git 讀不到的上層 `.git`、含 `..` 的目的地、複製或 `git init` 中途失敗、欄位缺漏或重複（含格式異常的第二條 `status:`）、「未決定」不算維護授權，以及 fetch／push URL 與含空格的本機 remote。根入口聚焦公開框架與使用者資料界線、審查例外、待 owner 決定的事項，以及按需讀取的指引。手動複製與 git init 程序已刪。

事前門檻以整組計分。這個任務可以比較建立實例的表現，無法對個別的 Wiki、Memory、review 或 skill 開發流程計算獨立分數。正式結果保留按需載入的產品檔案。已上 CI 的檢查、逐條清單中的候選檢查與需要使用者決定的事項各有不同證據。這次受測的是基準的三種文字組合，精簡後的產品分支有回歸測試，其模型表現尚未單獨量測。
