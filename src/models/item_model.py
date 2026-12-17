from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
from uuid import uuid4

from httpx import RequestError
from PIL import Image
from postgrest.exceptions import APIError
from storage3.exceptions import StorageException

from models.db import SupabaseConfigurationError, get_supabase_client

MAX_ITEM_IMAGE_BYTES = 5 * 1024 * 1024
MAX_ITEM_IMAGES = 5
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


class ItemImageError(Exception):
    pass


class ItemModel:
    @staticmethod
    def _validateFields(fields: dict):
        name = fields.get("name", "").strip()
        description = fields.get("description", "").strip()
        raw_price = fields.get("price", "").strip()
        raw_qty = str(fields.get("quantity", "1")).strip()
        negotiation = bool(fields.get("negotiation", False))

        if not name or len(name) > 255:
            return None, "Enter an item name up to 255 characters."
        if not description:
            return None, "Enter an item description."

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
    def updateItem(iid: str, uid: str, fields: dict, new_files: list):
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

        valid_files = [f for f in (new_files or []) if f and f.filename]
        if item["Nimages"] + len(valid_files) > MAX_ITEM_IMAGES:
            return f"An item can have at most {MAX_ITEM_IMAGES} images total."

        uploaded_paths = []
        try:
            for file in valid_files:
                path = ItemModel._uploadImage(iid, file)
                uploaded_paths.append(path)
                client.table("ItemImage").insert({"IID": iid, "ImageURL": path}).execute()

            clean["Nimages"] = item["Nimages"] + len(uploaded_paths)
            client.table("Item").update(clean).eq("IID", iid).eq("UID", uid).execute()
        except (ItemImageError, DB_ERRORS) as err:
            for p in uploaded_paths:
                ItemModel._deleteStorageFile(p)
            return str(err) if isinstance(err, ItemImageError) else "Could not save listing changes."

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

        try:
            img_rows = client.table("ItemImage").select("ImageURL").eq("IID", iid).execute().data or []
            seller_res = (
                client.table("User")
                .select("UID,Fname,LName,email,Urating")
                .eq("UID", item["UID"])
                .limit(1)
                .execute()
            )
        except DB_ERRORS:
            img_rows, seller_res = [], None

        item["image_urls"] = [u for u in (ItemModel.getImageUrl(r["ImageURL"]) for r in img_rows) if u]
        item["seller"] = seller_res.data[0] if (seller_res and seller_res.data) else None
        return item, None
    
    @staticmethod
    def getItemsBySeller(uid: str):
        client = get_supabase_client()
        try:
            items = (
                client.table("Item")
                .select("IID,name,description,price,quantity,status,negotiation,UID,list_year,list_month,list_day")
                .eq("UID", uid)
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

        first_image = {}
        for img in img_rows:
            key = str(img["IID"])
            if key not in first_image:
                first_image[key] = ItemModel.getImageUrl(img["ImageURL"])

        for row in items:
            row["IID"] = str(row["IID"])
            row["UID"] = str(row["UID"])
            row["thumbnail_url"] = first_image.get(row["IID"])

        return items, None
    
    @staticmethod
    def _bucket():
        return get_supabase_client().storage.from_("item-images")

    @staticmethod
    def getImageUrl(path: str):
        if not path:
            return None
        try:
            return ItemModel._bucket().create_signed_url(path, 300)["signedURL"]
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
            try:
                ItemModel._bucket().remove([path])
            except STORAGE_ERRORS:
                pass