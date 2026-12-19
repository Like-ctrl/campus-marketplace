from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
import time
from uuid import uuid4

from httpx import RequestError
from PIL import Image
from postgrest.exceptions import APIError
from storage3.exceptions import StorageException

from models.db import SupabaseConfigurationError, get_supabase_client

MAX_ITEM_IMAGE_BYTES = 5 * 1024 * 1024
MAX_ITEM_IMAGES = 5
ITEM_CATEGORIES = (
    "Textbooks",
    "Lab Equipment",
    "Electronics",
    "Study Supplies",
    "Other",
)
ITEM_CONDITIONS = ("New", "Like New", "Good", "Fair", "Poor")
IMAGE_TYPES = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}
ITEM_CATEGORIES = [
    "Textbooks",
    "Lab Equipment",
    "Electronics",
    "Study Supplies",
    "Other",
]
ITEM_CONDITIONS = [
    "New",
    "Like New",
    "Good",
    "Fair",
]
DB_ERRORS = (APIError, RequestError, SupabaseConfigurationError)
STORAGE_ERRORS = (StorageException, RequestError, SupabaseConfigurationError)
_SIGNED_URL_CACHE: dict[str, tuple[str, float]] = {}
_SIGNED_URL_TTL_SECONDS = 240  # Cache for 4 minutes (Supabase URLs expire in 5 minutes)


class ItemImageError(Exception):
    pass


class ItemModel:
    @staticmethod
    def _validateFields(fields: dict):
        name = fields.get("name", "").strip()
        description = fields.get("description", "").strip()
        raw_price = fields.get("price", "").strip()
        raw_qty = str(fields.get("quantity", "1")).strip()
        category = fields.get("category", "").strip()
        condition = fields.get("condition", "").strip()
        negotiation = bool(fields.get("negotiation", False))

        if not name or len(name) > 255:
            return None, "Enter an item name up to 255 characters."
        if not description:
            return None, "Enter an item description."
        if category not in ITEM_CATEGORIES:
            return None, "Select a valid item category."
        if condition not in ITEM_CONDITIONS:
            return None, "Select a valid item condition."

        try:
            price = Decimal(raw_price)
        except InvalidOperation:
            return None, "Enter a valid numeric price."
        if price < 0 or price > Decimal("99999999.99"):
            return None, "Price must be between 0 and 99,999,999.99."

        try:
            quantity = int(raw_qty)
        except ValueError:
            return None, "Quantity must be a whole number."
        if quantity < 1:
            return None, "Quantity must be at least 1."

        return {
            "name": name,
            "description": description,
            "category": category,
            "condition": condition,
            "price": float(round(price, 2)),
            "quantity": quantity,
            "negotiation": negotiation,
        }, None

    @staticmethod
    def addItem(uid: str, fields: dict, files: list):
        clean, error = ItemModel._validateFields(fields)
        if error:
            return None, error

        valid_files = [f for f in (files or []) if f and f.filename]
        if not valid_files:
            return None, "Upload at least one image of the item (JPEG, PNG, or WebP)."
        if len(valid_files) > MAX_ITEM_IMAGES:
            return None, f"Upload at most {MAX_ITEM_IMAGES} images."

        now = datetime.now(timezone.utc)
        record = {
            **clean,
            "UID": uid,
            "status": "Available",
            "Nimages": len(valid_files),
            "list_year": now.year,
            "list_month": now.month,
            "list_day": now.day,
            "list_hour": now.hour,
            "list_minute": now.minute,
            "list_second": now.second,
        }

        client = get_supabase_client()
        try:
            res = client.table("Item").insert(record).select("IID").execute()
            iid = str(res.data[0]["IID"])
        except DB_ERRORS:
            return None, "Could not publish listing right now. Please try again."

        uploaded_paths = []
        try:
            for file in valid_files:
                path = ItemModel._uploadImage(iid, file)
                uploaded_paths.append(path)
                client.table("ItemImage").insert({"IID": iid, "ImageURL": path}).execute()
        except (ItemImageError, DB_ERRORS) as err:
            for p in uploaded_paths:
                ItemModel._deleteStorageFile(p)
            try:
                client.table("Item").delete().eq("IID", iid).execute()
            except DB_ERRORS:
                pass
            msg = str(err) if isinstance(err, ItemImageError) else "Image upload failed. Please try again."
            return None, msg

        return iid, None

    @staticmethod
    def updateItem(iid: str, uid: str, fields: dict, new_files: list, remove_images: list | None = None):
        clean, error = ItemModel._validateFields(fields)
        if error:
            return error

        client = get_supabase_client()
        try:
            existing = (
                client.table("Item")
                .select("IID,UID,status,Nimages")
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return "Listing could not be loaded."

        if not existing.data:
            return "Listing not found."
        item = existing.data[0]
        if str(item["UID"]) != uid:
            return "You can only edit your own listings."
        if item["status"] == "Reserved":
            return "Reserved listings cannot be edited."

        try:
            current_images = (
                client.table("ItemImage")
                .select("ImageURL")
                .eq("IID", iid)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return "Listing images could not be loaded."

        current_paths = {row["ImageURL"] for row in current_images}
        paths_to_remove = set(remove_images or [])
        if not paths_to_remove.issubset(current_paths):
            return "One or more selected images could not be removed. Refresh the page and try again."

        valid_files = [f for f in (new_files or []) if f and f.filename]
        remaining_image_count = len(current_paths) - len(paths_to_remove) + len(valid_files)
        if remaining_image_count < 1:
            return "Keep at least one image on the listing."
        if remaining_image_count > MAX_ITEM_IMAGES:
            return f"An item can have at most {MAX_ITEM_IMAGES} images total."

        uploaded_paths = []
        try:
            for file in valid_files:
                path = ItemModel._uploadImage(iid, file)
                uploaded_paths.append(path)

            if uploaded_paths:
                client.table("ItemImage").insert(
                    [{"IID": iid, "ImageURL": path} for path in uploaded_paths]
                ).execute()

            if paths_to_remove:
                client.table("ItemImage").delete().eq("IID", iid).in_("ImageURL", list(paths_to_remove)).execute()

            clean["Nimages"] = remaining_image_count
            updated = client.table("Item").update(clean).eq("IID", iid).eq("UID", uid).select("IID").execute()
            if not updated.data:
                raise RuntimeError("Listing was not updated.")
        except (ItemImageError, DB_ERRORS, RuntimeError) as err:
            if paths_to_remove:
                try:
                    client.table("ItemImage").insert(
                        [{"IID": iid, "ImageURL": path} for path in paths_to_remove]
                    ).execute()
                except DB_ERRORS:
                    pass
            if uploaded_paths:
                try:
                    client.table("ItemImage").delete().eq("IID", iid).in_("ImageURL", uploaded_paths).execute()
                except DB_ERRORS:
                    pass
            for p in uploaded_paths:
                ItemModel._deleteStorageFile(p)
            if isinstance(err, ItemImageError):
                return str(err)
            if isinstance(err, RuntimeError):
                return str(err)
            return "Could not save listing changes."

        for path in paths_to_remove:
            ItemModel._deleteStorageFile(path)

        return None

    @staticmethod
    def deleteItem(iid: str, uid: str):
        try:
            client = get_supabase_client()
            item = (
                client.table("Item")
                .select("UID,status")
                .eq("IID", iid)
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            return "Could not load the listing. Please try again."

        if not item.data:
            return "Listing not found."
        listing = item.data[0]
        if str(listing["UID"]) != str(uid):
            return "You can only delete your own listings."
        if listing["status"] != "Available":
            return "Only available listings can be deleted."

        try:
            images = (
                client.table("ItemImage")
                .select("ImageURL")
                .eq("IID", iid)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return "Could not load the listing images. Please try again."

        try:
            result = (
                client.table("Item")
                .delete()
                .eq("IID", iid)
                .eq("UID", uid)
                .eq("status", "Available")
                .select("IID")
                .execute()
            )
        except DB_ERRORS:
            return "Could not delete the listing. Please try again."

        if not result.data:
            return "The listing is no longer available to delete."

        for image in images:
            ItemModel._deleteStorageFile(image.get("ImageURL"))

        return None

    @staticmethod
    def changeAvailability(iid: str, uid: str, new_status: str):
        if new_status not in ("Available", "Sold"):
            return "Choose a valid listing status."

        try:
            result = get_supabase_client().rpc(
                "change_item_availability",
                {"p_seller_uid": uid, "p_item_id": iid, "p_new_status": new_status},
            ).execute()
        except APIError as err:
            message = str(err).upper()
            if "ITEM_NOT_FOUND" in message:
                return "Listing not found."
            if "NOT_ITEM_OWNER" in message:
                return "You can only change the availability of your own listings."
            if "INVALID_STATUS_TRANSITION" in message:
                return "This listing cannot be changed from its current status."
            if "INVALID_STATUS" in message:
                return "Choose a valid listing status."
            return "Could not change the listing status. Please try again."
        except (RequestError, SupabaseConfigurationError):
            return "Could not connect to the database. Please try again."

        if result.data not in ("Available", "Sold"):
            return "The listing status could not be confirmed. Please refresh and try again."
        return None

    @staticmethod
    def getItems(
        keyword: str = "",
        *,
        limit: int | None = None,
        categories: list[str] | None = None,
        conditions: list[str] | None = None,
        sort: str = "newest",
    ):
        try:
            client = get_supabase_client()
            query = (
                client.table("Item")
                .select(
                    "IID,name,description,price,quantity,status,negotiation,UID,"
                    "category,condition,list_year,list_month,list_day"
                )
                .eq("status", "Available")
            )

            kw = keyword.strip()
            if kw:
                safe_kw = kw.replace(",", " ")
                query = query.or_(f"name.ilike.%{safe_kw}%,description.ilike.%{safe_kw}%")

            if categories:
                query = query.in_("category", categories)
            if conditions:
                query = query.in_("condition", conditions)

            if sort == "price_asc":
                query = query.order("price", desc=False)
            elif sort == "price_desc":
                query = query.order("price", desc=True)
            elif sort == "oldest":
                query = (
                    query.order("list_year", desc=False)
                    .order("list_month", desc=False)
                    .order("list_day", desc=False)
                    .order("list_hour", desc=False)
                    .order("list_minute", desc=False)
                    .order("list_second", desc=False)
                    .order("IID", desc=False)
                )
            else:
                query = (
                    query.order("list_year", desc=True)
                    .order("list_month", desc=True)
                    .order("list_day", desc=True)
                    .order("list_hour", desc=True)
                    .order("list_minute", desc=True)
                    .order("list_second", desc=True)
                    .order("IID", desc=True)
                )

            if limit is not None:
                query = query.limit(limit)
            items = query.execute().data or []
        except DB_ERRORS:
            return [], "Could not load marketplace listings."

        if not items:
            return [], None

        iids = [str(row["IID"]) for row in items]
        uids = list({str(row["UID"]) for row in items})

        try:
            img_rows = client.table("ItemImage").select("IID,ImageURL").in_("IID", iids).execute().data or []
            user_rows = client.table("User").select("UID,Fname,LName,Urating").in_("UID", uids).execute().data or []
        except DB_ERRORS:
            img_rows, user_rows = [], []

        first_image = {}
        for img in img_rows:
            key = str(img["IID"])
            if key not in first_image:
                first_image[key] = ItemModel.getImageUrl(img["ImageURL"])

        sellers = {str(u["UID"]): u for u in user_rows}
        for row in items:
            row["IID"] = str(row["IID"])
            row["UID"] = str(row["UID"])
            row["thumbnail_url"] = first_image.get(row["IID"])
            row["seller"] = sellers.get(row["UID"], {"Fname": "Student", "LName": "", "Urating": None})

        return items, None

    @staticmethod
    def getAvailableItemsBySeller(
        uid: str,
        limit: int = 10,
        *,
        categories: list[str] | None = None,
        conditions: list[str] | None = None,
        sort: str = "newest",
    ):
        try:
            client = get_supabase_client()
            query = (
                client.table("Item")
                .select("IID,name,description,category,condition,price,quantity,status,negotiation,UID,list_year,list_month,list_day")
                .eq("UID", uid)
                .eq("status", "Available")
            )
            if categories:
                query = query.in_("category", categories)
            if conditions:
                query = query.in_("condition", conditions)

            if sort in ("price_asc", "price_desc"):
                query = query.order("price", desc=sort == "price_desc")
                date_desc = True
            else:
                date_desc = sort != "oldest"
            rows = (
                query.order("list_year", desc=date_desc)
                .order("list_month", desc=date_desc)
                .order("list_day", desc=date_desc)
                .order("list_hour", desc=date_desc)
                .order("list_minute", desc=date_desc)
                .order("list_second", desc=date_desc)
                .order("IID", desc=date_desc)
                .limit(limit + 1)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], False, "Could not load this seller's available listings."

        has_more = len(rows) > limit
        items = rows[:limit]
        if not items:
            return [], has_more, None

        iids = [str(row["IID"]) for row in items]
        try:
            images = client.table("ItemImage").select("IID,ImageURL").in_("IID", iids).execute().data or []
        except DB_ERRORS:
            images = []

        first_image = {}
        for image in images:
            key = str(image["IID"])
            if key not in first_image:
                first_image[key] = ItemModel.getImageUrl(image["ImageURL"])

        for item in items:
            item["IID"] = str(item["IID"])
            item["UID"] = str(item["UID"])
            item["thumbnail_url"] = first_image.get(item["IID"])

        return items, has_more, None

    @staticmethod
    def getItemById(iid: str):
        client = get_supabase_client()
        try:
            res = client.table("Item").select("*").eq("IID", iid).limit(1).execute()
        except DB_ERRORS:
            return None, "Could not load item details."

        if not res.data:
            return None, "Item not found."

        item = res.data[0]
        item["IID"] = str(item["IID"])
        item["UID"] = str(item["UID"])
        if item["status"] == "Deleted":
            return None, "Item not found."

        try:
            img_rows = client.table("ItemImage").select("ImageURL").eq("IID", iid).execute().data or []
            seller_res = (
                client.table("User")
                .select("UID,Fname,LName,Urating,email,PhoneNumber")
                .eq("UID", item["UID"])
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            img_rows, seller_res = [], None

        item["images"] = [
            {"path": row["ImageURL"], "url": ItemModel.getImageUrl(row["ImageURL"])}
            for row in img_rows
        ]
        item["image_urls"] = [image["url"] for image in item["images"] if image["url"]]
        item["seller"] = seller_res.data[0] if (seller_res and seller_res.data) else None
        return item, None
    
    @staticmethod
    def getItemsBySeller(uid: str):
        client = get_supabase_client()
        try:
            items = (
                client.table("Item")
                .select("IID,name,description,category,condition,price,quantity,status,negotiation,UID,list_year,list_month,list_day")
                .eq("UID", uid)
                .neq("status", "Deleted")
                .order("list_year", desc=True)
                .order("list_month", desc=True)
                .order("list_day", desc=True)
                .order("list_hour", desc=True)
                .order("list_minute", desc=True)
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            return [], "Could not load your listings."

        if not items:
            return [], None

        iids = [str(row["IID"]) for row in items]
        try:
            img_rows = client.table("ItemImage").select("IID,ImageURL").in_("IID", iids).execute().data or []
        except DB_ERRORS:
            img_rows = []

        try:
            accepted_offers = (
                client.table("Offer")
                .select("IID,UID")
                .in_("IID", iids)
                .eq("status", "Accepted")
                .execute()
                .data
                or []
            )
        except DB_ERRORS:
            accepted_offers = []

        buyer_ids = list({str(offer["UID"]) for offer in accepted_offers})
        try:
            buyers = (
                client.table("User")
                .select("UID,Fname,LName")
                .in_("UID", buyer_ids)
                .execute()
                .data
                if buyer_ids else []
            )
        except DB_ERRORS:
            buyers = []

        first_image = {}
        for img in img_rows:
            key = str(img["IID"])
            if key not in first_image:
                first_image[key] = ItemModel.getImageUrl(img["ImageURL"])

        buyer_map = {str(buyer["UID"]): buyer for buyer in buyers}
        reserved_buyers = {}
        for offer in accepted_offers:
            buyer = buyer_map.get(str(offer["UID"]))
            if buyer:
                key = str(offer["IID"])
                reserved_buyers[key] = f"{buyer['Fname']} {buyer['LName']}".strip()

        for row in items:
            row["IID"] = str(row["IID"])
            row["UID"] = str(row["UID"])
            row["thumbnail_url"] = first_image.get(row["IID"])
            row["reserved_for"] = reserved_buyers.get(row["IID"])

        return items, None
    
    @staticmethod
    def _bucket():
        return get_supabase_client().storage.from_("item-images")

    @staticmethod
    def getImageUrl(path: str):
        if not path:
            return None

        now = time.time()
        cached = _SIGNED_URL_CACHE.get(path)
        if cached and cached[1] > now:
            return cached[0]

        try:
            signed_url = ItemModel._bucket().create_signed_url(path, 300)["signedURL"]
            _SIGNED_URL_CACHE[path] = (signed_url, now + _SIGNED_URL_TTL_SECONDS)
            return signed_url
        except STORAGE_ERRORS:
            return None

    @staticmethod
    def _uploadImage(iid: str, upload):
        data = upload.read(MAX_ITEM_IMAGE_BYTES + 1)
        if len(data) > MAX_ITEM_IMAGE_BYTES:
            raise ItemImageError("Each image must be 5 MB or smaller.")

        try:
            with Image.open(BytesIO(data), formats=tuple(IMAGE_TYPES)) as img:
                ext, content_type = IMAGE_TYPES[img.format]
                img.verify()
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as err:
            raise ItemImageError("Upload valid JPEG, PNG, or WebP images only.") from err

        path = f"{iid}/{uuid4().hex}.{ext}"
        try:
            ItemModel._bucket().upload(path, data, {"content-type": content_type})
        except STORAGE_ERRORS as err:
            raise ItemImageError("Image upload failed. Please try again.") from err
        return path

    @staticmethod
    def _deleteStorageFile(path: str):
        if path:
            _SIGNED_URL_CACHE.pop(path, None)
            try:
                ItemModel._bucket().remove([path])
            except STORAGE_ERRORS:
                pass