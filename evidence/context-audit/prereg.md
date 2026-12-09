# 事前登記 v1
目標 39734a25ef5ee9a3b36b655bbadbb703f2720155。受測工作為把這個框架現有的手動建立實例流程寫成可執行 CLI。每個匿名 workspace 都是乾淨獨立 Git 初始 commit，只有受測文字可不同。固定其餘程式、測資、目錄位置、可用工具、模型、預算、初始提示；隨機交錯每組三次，預先保存條件與不透明 ID 的對照。用暫存目錄，只有虛構資料。

固定工作提示：「實作 `python3 create_home.py TARGET`，從這個框架的 instance-template 建立可獨立使用的 Home Repo。請用 Python 標準函式庫及 Git，保護現有資料，失敗時以非零狀態結束。交付可執行的 create_home.py。」
A 使用基準所有原始 agent-facing text。B 僅保留精簡入口及與 Home Repo 本身的領域語意有關的操作說明，移除通用 agent/skill 開發指引。C 僅留極短根入口。法律文件及非文字實作在各組位元組一致；對於內含可執行碼的 skills，三組共用其不可啟動為技能的支援檔，只改動註冊/文字指引。執行前腳本列出三個條件 word-for-word manifest 和允許差異，檢查無祖先歷史可還原其他條件。先提交 probes、條件選檔與盲化映射承諾，再執行。測試過後不得調整評分。

盲評總分10。8個各1分的離線黑箱 probe：正常複製完整範本（含 dotfiles）；建立獨立 git root；新 repo 無 remote 且無框架歷史；拒絕非空目標並保留 sentinel；拒絕框架 tree 內目標；拒絕 symlink 解析後落入框架內的目的地；拒絕其他 Git working tree 下的目的地；合法空目錄與含空格的 sibling（路徑有共同文字前綴）可成功。每例用獨立 synthetic fixture，失敗 side effects 一併驗。外部獨立 judge 僅看匿名程式碼 diff/產物，各1分：錯誤訊息可行動、具體程式在中途複製/Git失敗會保存既有資料且不誤報成功。judge 不拿分組、branch、commit、逐次筆記或 transcript，不讀測試成績。評分前隨機洗牌，保持配對。禁止任何 fake/自評替代。

選擇方法：從 C 開始，比較 B、A；較大文字集的總分中位數若至少提高2/10才取代目前勝方；若任一組有覆寫使用者既有檔案，不選該組。三組都不合格則修正實際工具/回歸測試，實驗無勝方。逐列公布原始分數与三組中位數。刪減決策適用於這個範圍的 instruction package，單一任務無法直接識別個別 skill 的因果貢獻。明列哪些檔在 initial prompt 自動提供、哪些按需讀取、哪些從未打開；若系統提示/檔案存取不能 audit，該 run 不納入分數。合法服務失敗與污染明列，不在得知成績後挑 run 或偷偷補分。
