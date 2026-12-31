# Uni2Note：本機知識筆記編輯器

一個完全在本機執行的筆記工具：左側是資料夾樹狀索引，右側是類似 [Outline](https://www.getoutline.com/) 的大綱式區塊編輯器。所有筆記都以純 Markdown（`.md`）檔案存在你自己的電腦裡——沒有雲端帳號、沒有資料庫，開一個瀏覽器分頁就能用。

## 為什麼會有這個專案

想要一個「打開就能寫」的筆記工具，但：

- 不想把筆記交給雲端服務保管；
- 希望筆記本身就是一般文字檔案，日後想搬到別的工具、用 Git 做版本控制、或直接用文字編輯器打開，都不會被綁住；
- 喜歡 Notion / Outline 那種「打字就變成標題／清單／表格」的大綱式編輯體驗，但不需要它們的協作、雲端同步等重量級功能。

## 功能特色

- **大綱式區塊編輯**：標題、清單（含巢狀縮排）、表格、圖片、程式碼區塊、提示框（callout）、分隔線……都是可以拖曳排序、上下移動的獨立區塊，操作手感接近 Notion / Outline。
- **純 Markdown 儲存**：所有內容都是標準（或接近標準）的 Markdown 語法，存成 `.md` 檔案，隨時可以切換到「檢視原始碼」模式直接編輯純文字。
- **完全離線、資料在自己手上**：伺服器只綁定在 `127.0.0.1`，不對外部網路開放；筆記存放路徑可自訂，方便放進自己的雲端同步資料夾或 Git 專案。
- **筆記內搜尋與取代**、**復原/取消復原**、**連結卡片**、**貼上內容自動拆解成區塊**等一般筆記工具會有的體驗細節。
- 可在 **Windows 7** 上安裝執行（詳見下方相容性說明）。

## 快速開始

需求：Python 3.8 以上、現代瀏覽器（Chrome、Edge、Firefox 等）。

```bash
cd notes-editor
pip install -r requirements.txt
python app.py
```

啟動後於瀏覽器開啟 `http://127.0.0.1:5000` 即可開始使用。

預設會在 `notes-editor/notes/` 建立筆記資料夾；也可以用環境變數指定其他位置：

```bash
set NOTES_ROOT=D:\MyNotes
set PORT=5051
python app.py
```

## 登入與存取 token

所有 `/api/*` 請求都需要 token，包含 localhost。第一次啟動時在 `notes-editor/` 產生兩個檔案（可用 `OWNER_TOKEN_FILE`、`AGENT_TOKEN_FILE` 改位置），都已列入 `.gitignore`，請勿分享或提交。

| 檔案 | 給誰 | 權限 |
|---|---|---|
| `owner.token` | 你自己 | 全部。網頁貼一次，之後 90 天由 cookie 帶入 |
| `agent.token` | agent／腳本 | 只有下表的操作，其他一律 `403`；不能登入網頁 |

更換 token：刪除該檔後重新啟動（換 `owner.token` 會讓所有瀏覽器重新登入）。

### Agent 可用的 API

OpenAPI 規格：[notes-editor/openapi.json](notes-editor/openapi.json)（OpenAPI 3.0）。服務啟動後也可從 `/openapi.json` 下載（不需 token）。

帶 `Authorization: Bearer <agent.token>`。掛在子路徑時網址要含前綴（例如 `/note/api/...`），中文路徑需做 URL 編碼。

| 方法與路徑 | 用途 |
|---|---|
| `GET api/tree` | 列出資料夾和筆記 |
| `GET api/notes/{path}/markdown` | 讀原文，回應標頭 `X-Updated-At` |
| `PUT api/notes/{path}/markdown` | 整篇覆寫；**必須**帶 `X-Expected-Updated-At`（沒帶回 `428`，期間被改過回 `409`） |
| `POST api/nodes` | 建立 `{"parent": "", "name": "名稱", "type": "note"}`（或 `folder`），同名回 `409` |
| `POST api/notes/{path}/versions` | 存版本 `{"label": "說明"}` |
| `GET api/notes/{path}/versions` | 版本清單 |
| `GET api/notes/{path}/versions/{id}/markdown` | 讀某版本原文 |
| `GET api/notes/{path}/comments` | 列出註解 |
| `POST api/notes/{path}/comments` | 加註解 `{"quote": "要註解的文字", "text": "內容"}` |
| `PATCH api/notes/{path}/comments/{id}` | 修改自己的註解 `{"text": "內容"}` |
| `DELETE api/notes/{path}/comments/{id}` | 刪除自己的註解 |

整篇覆寫只會更動正文，既有註解原樣保留。

agent 覆寫前，伺服器會自動把原內容存成版本（清單上標示 `agent`）。agent 在 1 小時內連續覆寫、中間沒有其他人修改時，只保留這一輪開始前的那一份。版本數量沒有上限。

```bash
curl -H "Authorization: Bearer $(cat agent.token)" http://127.0.0.1:5000/api/tree
```

```bash
curl -i -H "Authorization: Bearer $(cat agent.token)" http://127.0.0.1:5000/api/notes/note.md/markdown
```

```bash
curl -X PUT -H "Authorization: Bearer $(cat agent.token)" -H "X-Expected-Updated-At: 上一步取得的值" --data-binary @new.md http://127.0.0.1:5000/api/notes/note.md/markdown
```

**要對外開放時**：請放在反向代理後面並使用 HTTPS（代理需送出 `X-Forwarded-Proto: https`），不要設定 `FLASK_DEBUG=1`（除錯器可執行任意程式碼）。內建的是開發用伺服器，登入失敗限流在代理後面是全域計算（5 分鐘內 10 次）。

## 更多操作說明

完整的快捷鍵、每種區塊的詳細行為、已知限制等，請見 [USAGE.md](notes-editor/USAGE.md)。

## 執行測試

```bash
cd notes-editor
python -m unittest discover -s tests -t .
```

## Windows 7 相容性

相依套件（Flask 及其依賴）皆為純 Python 實作、無需編譯，已在實際 Windows 7 機器上安裝並使用中。前端圖示以手繪單色線條 SVG 為主，避免舊瀏覽器缺乏彩色表情符號字型時顯示異常。
