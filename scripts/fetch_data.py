#!/usr/bin/env python3
"""Fetch LINE Gift TW new-buyer promotion data and write data.json.

Sources (public, no login):
- GET /api/promotions/new-buyer
- GET /api/promotions/new-buyer/more
- GET /products/{id} __NUXT_DATA__ stockQuantity
"""
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

TPE = timezone(timedelta(hours=8))
BASE = "https://giftshop-tw.line.me"
LANDPRESS = "https://gift-shop.landpress.line.me"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
OUT = Path(__file__).resolve().parent.parent / "data.json"

# 新客 1 元檔期的官方活動頁不在活動 API 裡，而是每期一頁的 landpress 頁面
# （YYYYMM_<slug>），提前發布但未被列表。以下 slug 來自已核對頁面與常見
# 品牌/品項組合；程式只收錄實際開啟成功且頁面明載活動期間的檔期。
SCHEDULE_SLUGS = [
    "7-11_breakfast", "7-11_coffee", "7-11_HotAmericano", "7-11_americano",
    "7-11_HotLatte", "7-11_latte", "7-11_icecream", "7-11_tea", "7-11_milktea",
    "family_icecream", "family_coffee", "family_breakfast",
    "family_HotAmericano", "family_latte", "family_tea",
    "McDonalds_McMuffin", "McDonalds_breakfast", "McDonalds_coffee",
    "McDonalds_burger", "McDonalds_icecream", "McDonalds_fries",
    "McDonalds_chicken", "McDonalds_FrenchFries", "McDonalds_Fries",
    "starbucks_coffee", "starbucks_latte", "starbucks_breakfast",
    "mos_burger", "mos_breakfast", "mos_coffee",
    "kfc_chicken", "kfc_burger", "kfc_breakfast", "kfc_eggtart",
    "hilife_coffee", "hilife_breakfast", "okmart_coffee",
    # 2026-09 檔期出現 1dollar+品項 命名（1dollarcafe/1dollarmilktea），一併偵查。
    "7-11_1dollarcafe", "7-11_1dollarmilktea", "7-11_1dollarcoffee",
    "7-11_1dollarlatte", "7-11_1dollaramericano", "7-11_1dollartea",
    "7-11_1dollarbreakfast", "7-11_1dollaricecream",
    "family_1dollarcafe", "family_1dollarmilktea", "family_1dollarcoffee",
    "family_1dollaricecream", "family_1dollarlatte",
    "McDonalds_1dollarburger", "McDonalds_1dollarmcmuffin",
    "McDonalds_1dollarcoffee", "McDonalds_1dollarfries",
    # 2026-07/08 檔期出現 wootea_drinks、KFC_Eggtart，一併偵查。
    "wootea_drinks", "wootea_tea", "wootea_milktea",
    "KFC_Eggtart", "KFC_chicken", "KFC_burger",
    "7-11_drinks", "family_drinks",
]

# 已逐頁核對的檔期（2026-12-11）。偵查失敗時作為後備，偵查成功時以頁面為準。
KNOWN_PERIODS = [
    {"slug": "202612_family_icecream", "start": "2026-12-01", "end": "2026-12-04",
     "name": "全家 Fami霜淇淋（口味不限）"},
    {"slug": "202612_7-11_breakfast", "start": "2026-12-05", "end": "2026-12-18",
     "name": "7-ELEVEN 45元超值餐購物金"},
    {"slug": "202612_7-11_HotAmericano", "start": "2026-12-19", "end": "2026-12-26",
     "name": "7-ELEVEN CITY CAFE 熱美式咖啡（大）"},
    {"slug": "202612_McDonalds_McMuffin", "start": "2026-12-27", "end": "2026-12-31",
     "name": "麥當勞 豬肉滿福堡加蛋"},
    {"slug": "202701_7-11_coffee", "start": "2027-01-01", "end": "2027-01-10",
     "name": "7-ELEVEN CITY CAFE 熱美式咖啡（大）"},
    {"slug": "202701_7-11_breakfast", "start": "2027-01-11", "end": "2027-01-15",
     "name": "7-ELEVEN 45元超值餐購物金"},
]


def fetch(url, accept="application/json", retries=5):
    import subprocess
    last = None
    for i in range(retries):
        try:
            r = subprocess.run(
                ["curl", "-s", "--compressed", "--max-time", "30",
                 "-A", UA, "-H", f"Accept: {accept}",
                 "-H", "Accept-Language: zh-TW,zh;q=0.9",
                 "-w", chr(10) + "__HTTP__%{http_code}", url],
                capture_output=True, timeout=45)
            out = r.stdout.decode("utf-8", "ignore")
            body, _, code = out.rpartition(chr(10) + "__HTTP__")
            code = code.strip()
            if code.startswith("4") and code not in ("408", "429"):
                raise RuntimeError(f"fetch failed: {url} (HTTP {code})")
            if r.returncode == 0 and code.startswith("2") and body:
                return body
            last = f"curl exit {r.returncode} http {code}"
        except RuntimeError:
            raise
        except Exception as e:
            last = e
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"fetch failed: {url} ({last})")


def fetch_json(url):
    return json.loads(fetch(url))


def ts_str(ms):
    if not ms:
        return None
    return datetime.fromtimestamp(ms / 1000, TPE).strftime("%Y-%m-%d %H:%M")


def product_stock(pid):
    try:
        html = fetch(f"{BASE}/products/{pid}", accept="text/html")
        m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            return {"error": "no __NUXT_DATA__"}
        data = json.loads(m.group(1))

        def resolve(v):
            if isinstance(v, int) and 0 <= v < len(data):
                r = data[v]
                if isinstance(r, list) and len(r) == 2 and r[0] in (
                        "ShallowReactive", "Reactive", "Ref", "Set", "Date"):
                    return resolve(r[1]) if isinstance(r[1], int) else r[1]
                return r
            return v

        found = None
        for item in data:
            if isinstance(item, dict) and "stockQuantity" in item and "saleStatusType" in item:
                if resolve(item.get("id")) == pid:
                    found = item
                    break
                found = found or item
        if not found:
            return {"error": "no stock fields"}
        out = {
            "stock": resolve(found.get("stockQuantity")),
            "status": resolve(found.get("saleStatusType")),
            "sale_start": ts_str(resolve(found.get("saleStartTimestamp"))),
            "sale_end": ts_str(resolve(found.get("saleEndTimestamp"))),
            "view_count": resolve(found.get("viewCount")),
            "name": resolve(found.get("name")),
            "display_discounted_price": resolve(found.get("displayDiscountedPrice")),
            "display_price": resolve(found.get("displayPrice")),
            "image": resolve(found.get("representativeImageUrl")),
        }
        text = " ".join(str(resolve(found.get(k)) or "") for k in
                        ("sellerSpecialComment", "description", "name"))
        tm = re.search(r"限量\s*([\d,]+)\s*(?:份|個|組|張)", text)
        if tm and isinstance(out["stock"], int):
            total = int(tm.group(1).replace(",", ""))
            out["total"] = total
            out["sold"] = total - out["stock"]
        # 當期商品說明通常連著它自己的 landpress 活動頁，取出 slug 供檔期偵查。
        sm = re.search(r"(20\d{4}_[A-Za-z0-9][A-Za-z0-9\-_]*)", text + " " + html)
        if sm:
            out["campaign_slug"] = sm.group(1)
        return out
    except Exception as e:
        return {"error": str(e)}


def slim(p, with_stock=True):
    item = {
        "id": p.get("id"),
        "name": p.get("productName"),
        "brand": p.get("brandName"),
        "image": p.get("representativeImageUrl") or p.get("imageUrl"),
        "sale_price": p.get("salePrice"),
        "discount_price": p.get("discountPrice"),
        "display_price": p.get("displayDiscountPrice") or p.get("displaySalePrice"),
        "display_original": p.get("displaySalePrice"),
        "status": p.get("productStatusType"),
        "url": f"{BASE}/products/{p.get('id')}",
    }
    if with_stock and p.get("id"):
        item.update(product_stock(p["id"]))
        time.sleep(0.4)
    return item


def _strip_html(html):
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    import html as _html
    return re.sub(r"\s+", " ", _html.unescape(text))


def parse_landpress(slug, html):
    """解析 landpress 活動頁；沒有明載活動期間就回傳 None，不臆測。"""
    text = _strip_html(html)
    if "活動期間" not in text or ("1元" not in text and "新客" not in text):
        return None
    m = re.search(
        r"(\d{4})年(\d{1,2})月(\d{1,2})日[^0-9]{0,8}00:00\s*-\s*"
        r"(\d{4})年(\d{1,2})月(\d{1,2})日[^0-9]{0,8}23:59", text)
    if not m:
        return None
    from datetime import date
    sy, sm_, sd, ey, em, ed = (int(x) for x in m.groups())
    try:
        start = date(sy, sm_, sd)
        end = date(ey, em, ed)
    except ValueError:
        return None
    if end < start:  # 官方頁曾把結束年份誤植（如 2021），以開始年份校正
        try:
            fixed = date(sy, em, ed)
            end = fixed if fixed >= start else date(sy + 1, em, ed)
        except ValueError:
            return None
    name = None
    tm = re.search(r"<title[^>]*>(.*?)</title>", html, re.S)
    if tm:
        title = re.sub(r"\s+", " ", tm.group(1)).strip()
        nm = re.search(r"送禮\s*(.+?)\s*只要1元", title)
        name = nm.group(1).strip() if nm else None
    if not name:
        nm = re.search(r"活動指定商品\s*(.+?)\s*(?:\[新客限定|三、活動說明)", text)
        name = nm.group(1).strip() if nm else slug
    # 售鑿後官方頁會在活動辦法前加售鑿公告，名稱只取商品名、截掉公告與辦法。
    if "活動指定商品" in name:
        name = name.split("活動指定商品")[-1].strip()
    name = re.split(r"一、活動期間|三、活動說明", name)[0].strip()
    name = re.sub(r"^.*?售[鑿罄]\)?\s*", "", name).strip() or slug
    return {"slug": slug, "start": start.isoformat(), "end": end.isoformat(),
            "name": name, "url": f"{LANDPRESS}/{slug}/", "source": "landpress"}


def annotate_schedule(periods, now):
    from datetime import date
    today = now.date()
    out = []
    for p in sorted(periods, key=lambda x: (x["start"], x["slug"])):
        s = date.fromisoformat(p["start"])
        e = date.fromisoformat(p["end"])
        q = dict(p)
        q.setdefault("url", f"{LANDPRESS}/{p['slug']}/")
        q["status"] = "ended" if today > e else ("current" if s <= today <= e else "upcoming")
        q["days_until_start"] = (s - today).days
        out.append(q)
    gaps = []
    for a, b in zip(out, out[1:]):
        ae = date.fromisoformat(a["end"])
        bs = date.fromisoformat(b["start"])
        if (bs - ae).days > 1:
            gaps.append({"start": (ae + timedelta(days=1)).isoformat(),
                         "end": (bs - timedelta(days=1)).isoformat(),
                         "note": "此空缺尚未找到官方活動頁，可能尚未發布或名稱不同"})
    nxt = next((p for p in out if p["status"] == "upcoming"), None)
    return {"checked_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "periods": out, "gaps": gaps, "next_period": nxt,
            "eligibility_note": "新客資格以每期開始前從未成立任何訂單為準；買過任一期，後續各期即不符合新客資格。"}


def discover_schedule(now, extra_slugs=None):
    months = []
    y, mo = now.year, now.month
    for _ in range(2):
        months.append(f"{y}{mo:02d}")
        mo += 1
        if mo > 12:
            y, mo = y + 1, 1
    candidates = []
    for prefix in months:
        candidates += [f"{prefix}_{s}" for s in SCHEDULE_SLUGS]
        candidates += [p["slug"] for p in KNOWN_PERIODS if p["slug"].startswith(prefix)]
    candidates += list(extra_slugs or [])
    found = {}
    for slug in dict.fromkeys(candidates):
        try:
            html = fetch(f"{LANDPRESS}/{slug}/", accept="text/html", retries=1)
        except Exception:
            continue
        p = parse_landpress(slug, html)
        if p:
            found[slug] = p
        time.sleep(0.15)
    # 偵查不到的已知檔期（例如暫時連不上）保留已核對版本，並標明來源。
    for p in KNOWN_PERIODS:
        if p["slug"][:6] in months and p["slug"] not in found:
            q = dict(p)
            q["url"] = f"{LANDPRESS}/{p['slug']}/"
            q["source"] = "verified_2026-12-11"
            found[p["slug"]] = q
    return annotate_schedule(list(found.values()), now)


def load_schedule(now, extra_slugs=None):
    """檔期每 12 小時重新偵查一次；其間沿用上一份 data.json 的檔期並更新狀態。"""
    try:
        prev = json.loads(OUT.read_text(encoding="utf-8"))
        sched = prev.get("schedule") or {}
        checked = sched.get("checked_at")
        if checked and sched.get("periods"):
            age = now - datetime.strptime(checked, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TPE)
            if age < timedelta(hours=12):
                kept = annotate_schedule(sched["periods"], now)
                kept["checked_at"] = checked
                return kept
    except Exception:
        pass
    return discover_schedule(now, extra_slugs)


def dollar_from_campaign(schedule):
    """API 新客欄位切換延遲時，從當期官方活動頁找 1 元商品代碼補上。

    2026-12-19 實測：活動頁已換熱美式、商品已在售，但 API 欄位仍掛
    $332 麥當勞套餐券。只接受頁面商品代碼中售價 $1 的商品。
    """
    periods = (schedule or {}).get("periods") or []
    current = next((p for p in periods if p.get("status") == "current"), None)
    if not current:
        return []
    try:
        html = fetch(f"{LANDPRESS}/{current['slug']}/", accept="text/html", retries=2)
    except Exception:
        return []
    out = []
    for pid in dict.fromkeys(int(x) for x in re.findall(r"322\d{6}", html)):
        st = product_stock(pid)
        if st.get("display_discounted_price") != "$1":
            continue
        out.append({
            "id": pid, "name": st.get("name"), "brand": None,
            "image": st.get("image"), "sale_price": None, "discount_price": 1,
            "display_price": "$1", "display_original": st.get("display_price"),
            "status": st.get("status"), "url": f"{BASE}/products/{pid}",
            "stock": st.get("stock"), "sale_start": st.get("sale_start"),
            "sale_end": st.get("sale_end"), "view_count": st.get("view_count"),
            "total": st.get("total"), "sold": st.get("sold"),
            "campaign_slug": current["slug"], "source": "campaign_page",
        })
    return out


def main():
    now = datetime.now(TPE)
    result = fetch_json(f"{BASE}/api/promotions/new-buyer").get("result") or {}

    dollar = [slim(p) for p in (result.get("specificUserFirstPurchaseProducts") or []) if p.get("discountPrice") == 1]

    detail = result.get("firstPurchaseCouponPolicyDetail") or {}
    policy = detail.get("policy") or {}
    coupon = None
    if policy:
        benefit = policy.get("benefit") or {}
        limit = policy.get("issueLimitation") or {}
        issued = policy.get("issuedCount")
        max_issue = limit.get("maxIssueCount")
        coupon = {
            "title": policy.get("title"),
            "status": policy.get("status"),
            "discount_type": benefit.get("discountType"),
            "discount_amount": benefit.get("discountAmount"),
            "discount_rate": benefit.get("discountRate"),
            "min_order": (policy.get("useLimitation") or {}).get("minimumOrderSaleAmount"),
            "issued": issued,
            "max_issue": max_issue,
            "remaining": (max_issue - issued) if isinstance(max_issue, int) and isinstance(issued, int) else None,
            "limit_per_id": limit.get("limitPerId"),
            "issue_start": ts_str((policy.get("issuePeriod") or {}).get("startTimestamp")),
            "issue_end": ts_str((policy.get("issuePeriod") or {}).get("endTimestamp")),
            "valid_end": ts_str((policy.get("validPeriod") or {}).get("endTimestamp")),
            "target_range_type": policy.get("targetRangeType"),
            "collection_id": policy.get("collectionId"),
            "brand_id": policy.get("brandId"),
        }

    threshold = coupon.get("min_order") if coupon else None
    coupon_products = {"total": None, "items": [], "price_min": threshold, "price_max": threshold}
    if coupon:
        base_params = {}
        trt = coupon["target_range_type"]
        if trt == "COLLECTION" and coupon["collection_id"]:
            base_params["couponCollectionId"] = coupon["collection_id"]
        elif trt in ("BRAND", "MULTI_BRAND"):
            bid = coupon["brand_id"]
            if not bid:
                brands = detail.get("conditionBrands") or []
                bid = brands[0].get("brandId") if brands else None
            if bid:
                base_params["brandId"] = bid
        try:
            # 抓全部適用商品，只保留價格剛好等於券最低消費門檻的商品
            # （如 $90 券滿 $100 → 只留 $100；門檻變 $110 → 只留 $110，Lin 2026-12-15 指定）。
            all_items = []
            page = 1
            while True:
                params = dict(base_params, page=page, pageSize=100)
                qs = "&".join(f"{k}={v}" for k, v in params.items())
                more = fetch_json(f"{BASE}/api/promotions/new-buyer/more?{qs}").get("result") or {}
                if page == 1:
                    coupon_products["total"] = more.get("totalElements")
                content = more.get("content") or []
                all_items.extend(content)
                total_pages = more.get("totalPages")
                if not content or (isinstance(total_pages, int) and page >= total_pages):
                    break
                page += 1
                if page > 30:
                    break
            def price_of(p):
                v = p.get("discountPrice")
                return v if isinstance(v, (int, float)) else p.get("salePrice")
            picked = [p for p in all_items
                      if isinstance(price_of(p), (int, float)) and threshold and price_of(p) == threshold]
            picked.sort(key=price_of)
            coupon_products["filtered_total"] = len(picked)
            coupon_products["items"] = [slim(p, with_stock=False) for p in picked]
        except Exception as e:
            coupon_products["error"] = str(e)

    extra_slugs = [d["campaign_slug"] for d in dollar if d.get("campaign_slug")]
    try:
        schedule = load_schedule(now, extra_slugs)
    except Exception as e:
        schedule = {"checked_at": now.strftime("%Y-%m-%d %H:%M:%S"), "periods": [],
                    "gaps": [], "next_period": None, "error": str(e)}

    # API 欄位延遲時可能還掛上一期的 1 元商品（售完的熱美式售期到 12/31）：
    # 商品的活動頁 slug 與當期檔期不符時，改用當期活動頁的 1 元商品。
    _current = next((p for p in (schedule.get("periods") or [])
                     if p.get("status") == "current"), None)
    if not dollar or (_current and all(
            d.get("campaign_slug") and d["campaign_slug"] != _current["slug"]
            for d in dollar)):
        _from_campaign = dollar_from_campaign(schedule)
        if _from_campaign:
            dollar = _from_campaign

    snapshot = {
        "date": now.strftime("%Y-%m-%d"),
        "checked_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": "Asia/Taipei",
        "promotion_url": f"{BASE}/promotion/new-buyer",
        "schedule": schedule,
        "dollar_products": dollar,
        "coupon": coupon,
        "coupon_products": coupon_products,
    }
    OUT.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {OUT} at {snapshot['checked_at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
