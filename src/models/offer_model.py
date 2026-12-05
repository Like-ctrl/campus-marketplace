from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from httpx import RequestError
from postgrest.exceptions import APIError

from models.db import SupabaseConfigurationError, get_supabase_client

DB_ERRORS = (APIError, RequestError, SupabaseConfigurationError)
MAX_OFFER_PRICE = Decimal("99999999.99")
CAMPUS_TIMEZONE = ZoneInfo("Africa/Cairo")


class OfferModel:
    """Database operations for purchase offers."""

    @staticmethod
    def _validateFields(fields: dict, item: dict):
        raw_price = str(fields.get("price", "")).strip()
        location = str(fields.get("location", "")).strip()
        raw_meeting = str(fields.get("meeting_datetime", "")).strip()
        note = str(fields.get("note", "")).strip()

        try:
            price = Decimal(raw_price)
        except (InvalidOperation, TypeError, ValueError):
            return None, "Enter a valid offer price."

        if not price.is_finite() or price < 0 or price > MAX_OFFER_PRICE:
            return None, "Offer price must be between 0 and 99,999,999.99."

        if not item.get("negotiation"):
            try:
                listed_price = Decimal(str(item["price"]))
            except (KeyError, InvalidOperation, TypeError, ValueError):
                return None, "The listing price could not be verified."
            if price != listed_price:
                return None, "This item has a fixed price. You must offer the listed price."

        if not location:
            return None, "Enter a campus meeting location."
        if len(location) > 500:
            return None, "The meeting location must be 500 characters or fewer."
        if len(note) > 2000:
            return None, "The optional note must be 2,000 characters or fewer."

        meeting = None
        for date_format in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
            try:
                meeting = datetime.strptime(raw_meeting, date_format)
                break
            except ValueError:
                continue

        if meeting is None:
            return None, "Choose a valid meeting date and time."

        now_local = datetime.now(CAMPUS_TIMEZONE).replace(tzinfo=None)
        if meeting <= now_local:
            return None, "The meeting date and time must be in the future."

        return {
            "price": float(price.quantize(Decimal("0.01"))),
            "location": location,
            "note": note or None,
            "meeting_year": meeting.year,
            "meeting_month": meeting.month,
            "meeting_day": meeting.day,
            "meeting_hour": meeting.hour,
            "meeting_minute": meeting.minute,
        }, None

    @staticmethod
    def _addDisplayFields(offer: dict):
        offer["meeting_date_display"] = (
            f"{int(offer['meeting_day']):02d}/"
            f"{int(offer['meeting_month']):02d}/"
            f"{int(offer['meeting_year']):04d}"
        )
        offer["meeting_time_display"] = (
            f"{int(offer['meeting_hour']):02d}:"
            f"{int(offer['meeting_minute']):02d}"
        )
        return offer

    @staticmethod
    def createOffer(uid: str, iid: str, fields: dict):
        try:
            client = get_supabase_client()
            item_res = (
                client.table("Item")
                .select("IID,UID,status,price,negotiation")
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return None, "Could not load the item. Please try again."

        if not item_res.data:
            return None, "Item not found."

        item = item_res.data[0]
        if str(item["UID"]) == str(uid):
            return None, "You cannot submit an offer on your own listing."
        if item["status"] != "Available":
            return None, "This item is no longer available for offers."

        clean, error = OfferModel._validateFields(fields, item)
        if error:
            return None, error

        try:
            existing = (
                client.table("Offer")
                .select("status")
                .eq("UID", uid)
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return None, "Could not check existing offers. Please try again."

        if existing.data:
            return None, "You have already submitted an offer for this item."

        now = datetime.now(timezone.utc)
        record = {
            **clean,
            "UID": uid,
            "IID": iid,
            "status": "Pending",
            "send_year": now.year,
            "send_month": now.month,
            "send_day": now.day,
            "send_hour": now.hour,
            "send_minute": now.minute,
            "send_second": now.second,
        }

        try:
            client.table("Offer").insert(record).execute()
        except DB_ERRORS:
            return None, "Could not submit the offer. Please try again."

        return True, None

    @staticmethod
    def getOffersBySeller(uid: str):
        try:
            client = get_supabase_client()
            item_rows = (
                client.table("Item")
                .select("IID,name,price,status")
                .eq("UID", uid)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load your listings."

        if not item_rows:
            return [], None

        item_map = {str(row["IID"]): row for row in item_rows}
        item_ids = list(item_map.keys())

        try:
            offers = (
                client.table("Offer")
                .select("*")
                .in_("IID", item_ids)
                .order("send_year", desc=True)
                .order("send_month", desc=True)
                .order("send_day", desc=True)
                .order("send_hour", desc=True)
                .order("send_minute", desc=True)
                .order("send_second", desc=True)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load received offers."

        buyer_ids = list({str(row["UID"]) for row in offers})
        try:
            buyer_rows = (
                client.table("User")
                .select("UID,Fname,LName,email")
                .in_("UID", buyer_ids)
                .execute()
                .data
                if buyer_ids else []
            )
        except DB_ERRORS:
            buyer_rows = []

        buyer_map = {str(row["UID"]): row for row in buyer_rows}
        for offer in offers:
            offer["buyer"] = buyer_map.get(str(offer["UID"]))
            offer["item"] = item_map.get(str(offer["IID"]))
            OfferModel._addDisplayFields(offer)

        return offers, None

    @staticmethod
    def getOffersByBuyer(uid: str):
        try:
            client = get_supabase_client()
            offers = (
                client.table("Offer")
                .select("*")
                .eq("UID", uid)
                .order("send_year", desc=True)
                .order("send_month", desc=True)
                .order("send_day", desc=True)
                .order("send_hour", desc=True)
                .order("send_minute", desc=True)
                .order("send_second", desc=True)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load sent offers."

        if not offers:
            return [], None

        item_ids = list({str(row["IID"]) for row in offers})
        try:
            item_rows = (
                client.table("Item")
                .select("IID,UID,name,price,status")
                .in_("IID", item_ids)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load item details for your offers."

        item_map = {str(row["IID"]): row for row in item_rows}
        seller_ids = list({str(row["UID"]) for row in item_rows})
        try:
            seller_rows = (
                client.table("User")
                .select("UID,Fname,LName,email")
                .in_("UID", seller_ids)
                .execute()
                .data
                if seller_ids else []
            )
        except DB_ERRORS:
            seller_rows = []

        seller_map = {str(row["UID"]): row for row in seller_rows}
        for offer in offers:
            item = item_map.get(str(offer["IID"]))
            offer["item"] = item
            offer["seller"] = seller_map.get(str(item["UID"])) if item else None
            OfferModel._addDisplayFields(offer)

        return offers, None

    @staticmethod
    def getOfferByBuyer(uid: str, iid: str):
        try:
            res = (
                get_supabase_client()
                .table("Offer")
                .select("*")
                .eq("UID", uid)
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return None, "Could not load the offer."

        if not res.data:
            return None, "Offer not found."

        offer = OfferModel._addDisplayFields(res.data[0])
        return offer, None

    @staticmethod
    def updateOffer(uid: str, iid: str, fields: dict):
        offer, error = OfferModel.getOfferByBuyer(uid, iid)
        if error:
            return error
        if offer["status"] != "Pending":
            return "Only pending offers can be edited."

        try:
            client = get_supabase_client()
            item_res = (
                client.table("Item")
                .select("IID,status,price,negotiation")
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return "Could not load the item."

        if not item_res.data:
            return "Item not found."
        item = item_res.data[0]
        if item["status"] != "Available":
            return "This item is no longer available, so the offer cannot be edited."

        clean, error = OfferModel._validateFields(fields, item)
        if error:
            return error

        try:
            updated = (
                client.table("Offer")
                .update(clean)
                .eq("UID", uid)
                .eq("IID", iid)
                .eq("status", "Pending")
                .select("UID")
                .execute()
            )
        except DB_ERRORS:
            return "Could not update the offer. Please try again."

        if not updated.data:
            return "This offer is no longer pending and cannot be edited."

        return None

    @staticmethod
    def cancelOffer(uid: str, iid: str):
        try:
            updated = (
                get_supabase_client()
                .table("Offer")
                .update({"status": "Canceled"})
                .eq("UID", uid)
                .eq("IID", iid)
                .eq("status", "Pending")
                .select("UID")
                .execute()
            )
        except DB_ERRORS:
            return "Could not cancel the offer. Please try again."

        if not updated.data:
            return "Only pending offers can be canceled."

        return None

    @staticmethod
    def respondToOffer(seller_uid: str, buyer_uid: str, iid: str, decision: str):
        if decision not in ("accept", "reject"):
            return "Choose a valid response."

        try:
            result = get_supabase_client().rpc(
                "respond_to_offer",
                {
                    "p_seller_uid": seller_uid,
                    "p_buyer_uid": buyer_uid,
                    "p_item_id": iid,
                    "p_decision": decision,
                },
            ).execute()
        except APIError as err:
            message = str(err).upper()
            if "ITEM_NOT_FOUND" in message:
                return "Item not found."
            if "NOT_ITEM_OWNER" in message:
                return "You can only respond to offers on your own listings."
            if "OFFER_NOT_FOUND" in message:
                return "Offer not found."
            if "OFFER_NOT_PENDING" in message:
                return "This offer is no longer pending."
            if "ITEM_NOT_AVAILABLE" in message:
                return "This item is no longer available to accept another offer."
            return "Could not respond to the offer. Please try again."
        except (RequestError, SupabaseConfigurationError):
            return "Could not connect to the database. Please try again."

        if result.data not in ("Accepted", "Rejected"):
            return "The offer response could not be confirmed. Please refresh and try again."
        return None
