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
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
OUT = Path(__file__).resolve().parent.parent / "data.json"


def fetch(url, accept="application/json", retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept": accept, "Accept-Language": "zh-TW,zh;q=0.9"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "ignore")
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
        }
        text = " ".join(str(resolve(found.get(k)) or "") for k in
                        ("sellerSpecialComment", "description", "name"))
        tm = re.search(r"限量\s*([\d,]+)\s*(?:份|個|組|張)", text)
        if tm and isinstance(out["stock"], int):
            total = int(tm.group(1).replace(",", ""))
            out["total"] = total
            out["sold"] = total - out["stock"]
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


def main():
    now = datetime.now(TPE)
    result = fetch_json(f"{BASE}/api/promotions/new-buyer").get("result") or {}

    dollar = [slim(p) for p in (result.get("specificUserFirstPurchaseProducts") or [])]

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

    coupon_products = {"total": None, "items": []}
    if coupon:
        params = {"page": 1, "pageSize": 9}
        trt = coupon["target_range_type"]
        if trt == "COLLECTION" and coupon["collection_id"]:
            params["couponCollectionId"] = coupon["collection_id"]
        elif trt in ("BRAND", "MULTI_BRAND"):
            bid = coupon["brand_id"]
            if not bid:
                brands = detail.get("conditionBrands") or []
                bid = brands[0].get("brandId") if brands else None
            if bid:
                params["brandId"] = bid
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        try:
            more = fetch_json(f"{BASE}/api/promotions/new-buyer/more?{qs}").get("result") or {}
            coupon_products["total"] = more.get("totalElements")
            coupon_products["items"] = [slim(p) for p in (more.get("content") or [])]
        except Exception as e:
            coupon_products["error"] = str(e)

    snapshot = {
        "date": now.strftime("%Y-%m-%d"),
        "checked_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": "Asia/Taipei",
        "promotion_url": f"{BASE}/promotion/new-buyer",
        "dollar_products": dollar,
        "coupon": coupon,
        "coupon_products": coupon_products,
        "popular_top5": [slim(p, with_stock=False) for p in (result.get("popularProducts") or [])[:5]],
    }
    OUT.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {OUT} at {snapshot['checked_at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
