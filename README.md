# LINE 禮物新客/1元日報（公開版）

公開網頁，顯示 LINE 禮物台灣新客活動的即時資訊：

- 1 元體驗商品與剩餘庫存
- 新客 1 元檔期（本月／下月）：每 12 小時自動偵查官方 landpress 活動頁，只收錄頁面明載活動期間的檔期，並標示尚未找到官方頁的空缺
- 新客優惠券已領／剩餘張數
- 優惠券適用商品（第一頁 9 件，含庫存）
- 人氣排行前 5

## 自動更新方式

GitHub Actions 每 15 分鐘執行 `scripts/fetch_data.py`，抓取 LINE 禮物公開活動 API 與商品頁庫存，更新 `data.json` 並自動 commit。GitHub Pages 隨之更新，訪客按頁面上的「更新」按鈕即可取得最新資料（頁面也會每 60 秒自動重新讀取）。

也可以在 Actions 頁面手動執行 **Update LINE Gift new-buyer data** 立即更新。

## 資料來源

- https://giftshop-tw.line.me/promotion/new-buyer
- https://giftshop-tw.line.me/api/promotions/new-buyer
- 各商品頁 https://giftshop-tw.line.me/products/{id}

活動檔期、資格與庫存以 LINE 禮物官方頁面為準。本頁為非官方整理，數字為抓取當下之公開資料。
