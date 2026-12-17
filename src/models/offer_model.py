from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from httpx import RequestError
from postgrest.exceptions import APIError

from models.db import SupabaseConfigurationError, get_supabase_client
from models.item_model import ItemModel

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
    def _addItemThumbnails(client, item_map: dict):
        item_ids = list(item_map)
        if not item_ids:
            return
        try:
            image_rows = (
                client.table("ItemImage")
                .select("IID,ImageURL")
                .in_("IID", item_ids)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            image_rows = []

        for image in image_rows:
            item = item_map.get(str(image["IID"]))
            if item and not item.get("thumbnail_url"):
                item["thumbnail_url"] = ItemModel.getImageUrl(image["ImageURL"])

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
            active_offer = (
                client.table("Offer")
                .select("status")
                .eq("UID", uid)
                .eq("IID", iid)
                .in_("status", ["Pending", "Counteroffered", "Accepted"])
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return None, "Could not check existing offers. Please try again."

        if active_offer.data:
            return None, "You have already submitted an offer for this item."

        now = datetime.now(timezone.utc)
        record = {
            **clean,
            "UID": uid,
            "LastActorUID": uid,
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
    def _addOfferParticipants(client, offers: list, uid: str):
        if not offers:
            return offers, None

        item_ids = list({str(offer["IID"]) for offer in offers})
        try:
            item_rows = (
                client.table("Item")
                .select("IID,UID,name,category,condition,price,status")
                .in_("IID", item_ids)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load item details for these offers."

        item_map = {str(item["IID"]): item for item in item_rows}
        OfferModel._addItemThumbnails(client, item_map)
        participant_ids = {str(offer["UID"]) for offer in offers}
        participant_ids.update(str(item["UID"]) for item in item_rows)
        try:
            participants = (
                client.table("User")
                .select("UID,Fname,LName,email,PhoneNumber")
                .in_("UID", list(participant_ids))
                .execute()
                .data
                if participant_ids else []
            )
        except DB_ERRORS:
            participants = []

        user_map = {str(user["UID"]): user for user in participants}
        for offer in offers:
            item = item_map.get(str(offer["IID"]))
            buyer = user_map.get(str(offer["UID"]))
            seller = user_map.get(str(item["UID"])) if item else None
            offer["item"] = item
            offer["buyer"] = buyer
            offer["seller"] = seller
            offer["sent_by_current"] = str(offer.get("LastActorUID")) == str(uid)
            offer["sent_as_seller"] = bool(offer["sent_by_current"] and item and str(item["UID"]) == str(uid))
            offer["received_as_buyer"] = bool(not offer["sent_by_current"] and str(offer["UID"]) == str(uid))
            current_is_buyer = str(offer["UID"]) == str(uid)
            offer["other_user"] = seller if current_is_buyer else buyer
            offer["other_role"] = "Seller" if current_is_buyer else "Buyer"
            OfferModel._addDisplayFields(offer)
        return offers, None

    @staticmethod
    def getOffersBySeller(uid: str):
        try:
            client = get_supabase_client()
            item_rows = (
                client.table("Item")
                .select("IID")
                .eq("UID", uid)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load your listings."

        item_ids = [str(row["IID"]) for row in item_rows]
        received_offers = []
        try:
            if item_ids:
                received_offers.extend(
                    client.table("Offer")
                    .select("*")
                    .in_("IID", item_ids)
                    .neq("LastActorUID", uid)
                    .execute()
                    .data
                    or []
                )
            received_offers.extend(
                client.table("Offer")
                .select("*")
                .eq("UID", uid)
                .neq("LastActorUID", uid)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load received offers."

        unique = {str(offer["OfferID"]): offer for offer in received_offers}
        offers = list(unique.values())
        offers.sort(
            key=lambda offer: tuple(
                int(offer.get(field) or 0)
                for field in ("send_year", "send_month", "send_day", "send_hour", "send_minute", "send_second")
            ),
            reverse=True,
        )
        return OfferModel._addOfferParticipants(client, offers, uid)

    @staticmethod
    def getOffersByBuyer(uid: str):
        try:
            client = get_supabase_client()
            offers = (
                client.table("Offer")
                .select("*")
                .eq("LastActorUID", uid)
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

        return OfferModel._addOfferParticipants(client, offers, uid)

    @staticmethod
    def getOfferByBuyer(uid: str, iid: str):
        try:
            res = (
                get_supabase_client()
                .table("Offer")
                .select("*")
                .eq("UID", uid)
                .eq("IID", iid)
                .eq("status", "Pending")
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
    def getOffer(iid: str, buyer_uid: str):
        try:
            res = (
                get_supabase_client()
                .table("Offer")
                .select("*")
                .eq("UID", buyer_uid)
                .eq("IID", iid)
                .in_("status", ["Pending", "Counteroffered"])
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return None, "Could not load the offer."

        if not res.data:
            return None, "Offer not found."
        return OfferModel._addDisplayFields(res.data[0]), None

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
    def cancelOffer(uid: str, buyer_uid: str, iid: str):
        try:
            updated = (
                get_supabase_client()
                .table("Offer")
                .update({"status": "Canceled"})
                .eq("UID", buyer_uid)
                .eq("IID", iid)
                .eq("LastActorUID", uid)
                .in_("status", ["Pending", "Counteroffered"])
                .select("OfferID")
                .execute()
            )
        except DB_ERRORS:
            return "Could not cancel the offer. Please try again."

        if not updated.data:
            return "Only the sender of the current offer or counteroffer can cancel it."

        return None

    @staticmethod
    def respondToOffer(actor_uid: str, buyer_uid: str, iid: str, decision: str, fields: dict | None = None):
        if decision not in ("accept", "reject", "counter"):
            return "Choose a valid response."

        counter_terms = {}
        if decision == "counter":
            try:
                item_res = (
                    get_supabase_client()
                    .table("Item")
                    .select("price,negotiation,status")
                    .eq("IID", iid)
                    .limit(1)
                    .execute()
                )
            except DB_ERRORS:
                return "Could not load the item. Please try again."

            if not item_res.data:
                return "Item not found."
            item = item_res.data[0]
            if item["status"] != "Available":
                return "This item is no longer available for counteroffers."

            counter_terms, error = OfferModel._validateFields(fields or {}, item)
            if error:
                return error

        try:
            result = get_supabase_client().rpc(
                "respond_to_offer",
                {
                    "p_actor_uid": actor_uid,
                    "p_buyer_uid": buyer_uid,
                    "p_item_id": iid,
                    "p_decision": decision,
                    "p_price": counter_terms.get("price"),
                    "p_location": counter_terms.get("location"),
                    "p_note": counter_terms.get("note"),
                    "p_meeting_year": counter_terms.get("meeting_year"),
                    "p_meeting_month": counter_terms.get("meeting_month"),
                    "p_meeting_day": counter_terms.get("meeting_day"),
                    "p_meeting_hour": counter_terms.get("meeting_hour"),
                    "p_meeting_minute": counter_terms.get("meeting_minute"),
                },
            ).execute()
        except APIError as err:
            message = str(err).upper()
            if "ITEM_NOT_FOUND" in message:
                return "Item not found."
            if "NOT_OFFER_PARTICIPANT" in message:
                return "You are not a participant in this offer."
            if "OFFER_NOT_FOUND" in message:
                return "Offer not found."
            if "OFFER_NOT_YOUR_TURN" in message:
                return "This offer is no longer waiting for your response."
            if "ITEM_NOT_AVAILABLE" in message:
                return "This item is no longer available for this response."
            if "INVALID_DECISION" in message:
                return "Choose a valid response."
            if "INVALID_COUNTER_TERMS" in message:
                return "Enter valid counteroffer terms."
            if "FIXED_PRICE" in message:
                return "This item has a fixed price. Keep the listed price."
            return "Could not respond to the offer. Please try again."
        except (RequestError, SupabaseConfigurationError):
            return "Could not connect to the database. Please try again."

        if result.data not in ("Accepted", "Rejected", "Counteroffered", "Pending"):
            return "The offer response could not be confirmed. Please refresh and try again."
        return None
