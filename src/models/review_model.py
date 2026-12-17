from httpx import RequestError
from postgrest.exceptions import APIError

from models.db import SupabaseConfigurationError, get_supabase_client

DB_ERRORS = (APIError, RequestError, SupabaseConfigurationError)


class ReviewModel:
    @staticmethod
    def checkExistingReview(buyer_uid: str, iid: str) -> bool: # Enforces 1 review per buyer per item (composite PK UID + IID).
        client = get_supabase_client()
        try:
            res = (
                client.table("Review")
                .select("UID,IID")
                .eq("UID", buyer_uid)
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
            return bool(res.data)
        except DB_ERRORS:
            return False

    @staticmethod
    def addReview(buyer_uid: str, iid: str, rating_raw: str, comment: str):
        try:
            rating = int(str(rating_raw).strip())
        except (TypeError, ValueError):
            return False, "Please select a star rating between 1 and 5."

        if rating < 1 or rating > 5:
            return False, "Rating must be between 1 and 5 stars."

        comment = (comment or "").strip()
        if len(comment) > 2000:
            return False, "Review comment must be 2000 characters or fewer."

        client = get_supabase_client()
        try:
            item_res = (
                client.table("Item")
                .select("IID,UID,status")
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
            if not item_res.data:
                return False, "Item not found."
            item = item_res.data[0]
            seller_uid = str(item["UID"])

            if seller_uid == str(buyer_uid):
                return False, "You cannot review your own listing."

            offer_res = (
                client.table("Offer")
                .select("status")
                .eq("UID", buyer_uid)
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
            if not offer_res.data or offer_res.data[0]["status"] not in ("Accepted", "Completed"):
                return False, "You can only review a seller after your offer is accepted."

            if ReviewModel.checkExistingReview(buyer_uid, iid):
                return False, "You have already submitted a review for this transaction."

            client.table("Review").insert(
                {
                    "UID": buyer_uid,
                    "IID": iid,
                    "Irating": rating,
                    "comment": comment or None,
                }
            ).execute()

            ReviewModel.recalculateSellerRating(seller_uid)
            return True, None
        except DB_ERRORS:
            return False, "Could not save your review right now. Please try again."

    @staticmethod
    def recalculateSellerRating(seller_uid: str):
        client = get_supabase_client()
        try:
            items_res = (
                client.table("Item").select("IID").eq("UID", seller_uid).execute()
            )
            iids = [str(row["IID"]) for row in (items_res.data or [])]
            if not iids:
                return None

            reviews_res = (
                client.table("Review").select("Irating").in_("IID", iids).execute()
            )
            ratings = [int(r["Irating"]) for r in (reviews_res.data or []) if r.get("Irating") is not None]
            avg_rating = round(sum(ratings) / len(ratings), 2) if ratings else None

            client.table("User").update({"Urating": avg_rating}).eq("UID", seller_uid).execute()
            return avg_rating
        except DB_ERRORS:
            return None

    @staticmethod
    def getReviewsBySeller(seller_uid: str):
        client = get_supabase_client()
        try:
            items_res = (
                client.table("Item").select("IID,name").eq("UID", seller_uid).execute()
            )
            items = items_res.data or []
            if not items:
                return [], None

            item_map = {str(i["IID"]): i["name"] for i in items}
            iids = list(item_map.keys())

            rev_res = (
                client.table("Review")
                .select("UID,IID,Irating,comment")
                .in_("IID", iids)
                .execute()
            )
            reviews = rev_res.data or []
            if not reviews:
                return [], None

            buyer_uids = list({str(r["UID"]) for r in reviews})
            users_res = (
                client.table("User")
                .select("UID,Fname,LName")
                .in_("UID", buyer_uids)
                .execute()
            )
            user_map = {str(u["UID"]): u for u in (users_res.data or [])}

            for r in reviews:
                r["UID"] = str(r["UID"])
                r["IID"] = str(r["IID"])
                r["item_name"] = item_map.get(r["IID"], "Item")
                reviewer = user_map.get(r["UID"], {"Fname": "Student", "LName": ""})
                r["reviewer_name"] = f"{reviewer['Fname']} {reviewer['LName']}".strip()

            return reviews, None
        except DB_ERRORS:
            return [], "Could not load reviews."

    @staticmethod
    def getTransactionHistory(uid: str):
        client = get_supabase_client()
        purchases = []
        sales = []

        try:
            # 1. Purchases ( buyer == uid )
            buy_res = (
                client.table("Offer")
                .select("UID,IID,price,location,status,send_year,send_month,send_day,meeting_year,meeting_month,meeting_day")
                .eq("UID", uid)
                .in_("status", ["Accepted", "Completed"])
                .execute()
            )
            buy_offers = buy_res.data or []

            if buy_offers:
                iids = [str(o["IID"]) for o in buy_offers]
                items_res = (
                    client.table("Item").select("IID,UID,name,status").in_("IID", iids).execute()
                )
                item_map = {str(i["IID"]): i for i in (items_res.data or [])}
                seller_uids = list({str(i["UID"]) for i in (items_res.data or [])})
                sellers_res = (
                    client.table("User").select("UID,Fname,LName,email").in_("UID", seller_uids).execute()
                )
                seller_map = {str(u["UID"]): u for u in (sellers_res.data or [])}
                rev_res = (
                    client.table("Review").select("IID").eq("UID", uid).in_("IID", iids).execute()
                )
                reviewed_iids = {str(r["IID"]) for r in (rev_res.data or [])}

                for o in buy_offers:
                    iid = str(o["IID"])
                    item = item_map.get(iid, {})
                    seller = seller_map.get(str(item.get("UID", "")), {"Fname": "Student", "LName": "", "email": ""})
                    purchases.append({
                        "IID": iid,
                        "buyer_uid": str(o["UID"]),
                        "seller_uid": str(item.get("UID", "")),
                        "item_name": item.get("name", "Item"),
                        "item_status": item.get("status", ""),
                        "other_party": f"{seller['Fname']} {seller['LName']}".strip(),
                        "agreed_price": o["price"],
                        "location": o["location"],
                        "status": o["status"],
                        "date_display": f"{o['meeting_day']:02d}/{o['meeting_month']:02d}/{o['meeting_year']}",
                        "has_reviewed": iid in reviewed_iids,
                    })

            # 2. Sales ( seller == uid )
            my_items_res = (
                client.table("Item").select("IID,UID,name,status").eq("UID", uid).execute()
            )
            my_items = my_items_res.data or []
            if my_items:
                my_item_map = {str(i["IID"]): i for i in my_items}
                my_iids = list(my_item_map.keys())
                sell_res = (
                    client.table("Offer")
                    .select("UID,IID,price,location,status,meeting_year,meeting_month,meeting_day")
                    .in_("IID", my_iids)
                    .in_("status", ["Accepted", "Completed"])
                    .execute()
                )
                sell_offers = sell_res.data or []
                if sell_offers:
                    buyer_uids = list({str(o["UID"]) for o in sell_offers})
                    buyers_res = (
                        client.table("User").select("UID,Fname,LName,email").in_("UID", buyer_uids).execute()
                    )
                    buyer_map = {str(u["UID"]): u for u in (buyers_res.data or [])}

                    for o in sell_offers:
                        iid = str(o["IID"])
                        item = my_item_map.get(iid, {})
                        buyer = buyer_map.get(str(o["UID"]), {"Fname": "Student", "LName": "", "email": ""})
                        sales.append({
                            "IID": iid,
                            "buyer_uid": str(o["UID"]),
                            "seller_uid": str(uid),
                            "item_name": item.get("name", "Item"),
                            "item_status": item.get("status", ""),
                            "other_party": f"{buyer['Fname']} {buyer['LName']}".strip(),
                            "agreed_price": o["price"],
                            "location": o["location"],
                            "status": o["status"],
                            "date_display": f"{o['meeting_day']:02d}/{o['meeting_month']:02d}/{o['meeting_year']}",
                        })

            return purchases, sales, None
        except DB_ERRORS:
            return [], [], "Could not load transaction history."