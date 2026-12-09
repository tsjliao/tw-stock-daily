# 台股每日盤後速覽（自動更新網頁）

這是一個免費、免伺服器的台股盤後資料網頁，每天交易日盤後自動抓取台灣證券交易所（TWSE）與台灣期貨交易所（TAIFEX）官方公開資料，並顯示：

1. **台股加權指數**：收盤點數、漲跌點數與漲跌幅
2. **三大法人買賣超**：外資、投信、自營商與合計（億元）
3. **外資台指期（大台 TX）**：未平倉淨口數與單日增減口數

---

## 如何免費放上網（GitHub Pages + GitHub Actions）

只要 3 個步驟，手機與電腦都能隨時點網址查看：

### 步驟 1：建立 GitHub Repository 並上傳檔案
1. 登入 [GitHub](https://github.com/)，點擊右上角 **+** → **New repository**。
2. 取個名稱（例如 `tw-stock-daily`），選擇 **Public**，點 **Create repository**。
3. 把本資料夾內的所有檔案（包含隱藏資料夾 `.github/`、`index.html`、`data.json`、`scripts/`）上傳到這個 repository。

### 步驟 2：開啟 GitHub Pages
1. 進入你的 repository 頁面，點上方 **Settings** → 左側 **Pages**。
2. 在 **Build and deployment** → **Branch** 選擇 `main`（資料夾選 `/ (root)`），按 **Save**。
3. 等約 1 分鐘，畫面上方就會出現你的專屬網址，例如：
   `https://你的帳號.github.io/tw-stock-daily/`

### 步驟 3：確認自動更新權限
1. 點上方 **Settings** → 左側 **Actions** → **General**。
2. 滑到最下方 **Workflow permissions**，確認已勾選 **Read and write permissions**，按 **Save**。
3. 之後每個交易日下午（台灣時間 15:40、16:30、18:00）GitHub 會自動抓取最新資料並更新網頁！
4. 你也可以隨時點上方 **Actions** → **每日更新台股盤後資料** → **Run workflow** 手動立即更新。
