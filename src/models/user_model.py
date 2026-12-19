import re
from io import BytesIO
from uuid import uuid4

from httpx import RequestError
from PIL import Image
from postgrest.exceptions import APIError
from storage3.exceptions import StorageException
from werkzeug.security import generate_password_hash, check_password_hash

from models.db import SupabaseConfigurationError, get_supabase_client

MAX_PICTURE_BYTES = 5 * 1024 * 1024
PICTURE_TYPES = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}
STORAGE_ERRORS = (StorageException, RequestError, SupabaseConfigurationError)


class ProfilePictureError(Exception):
    pass


class UserModel:
    @staticmethod
    def createUser(fname: str, lname: str, email: str, password: str):
        email = email.strip().lower()
        fname = fname.strip()
        lname = lname.strip()

        if not fname or not lname or not email or not password:
            return None, "All fields are required."

        if not email.endswith("@zewailcity.edu.eg"):
            return None, "Registration is restricted to @zewailcity.edu.eg emails."

        if len(password) < 6:
            return None, "Password must be at least 6 characters long."

        try:
            account = {
                "email": email,
                "password": generate_password_hash(password),
                "Fname": fname,
                "LName": lname,
            }
            response = get_supabase_client().table("User").insert(account).select("UID").execute()
        except APIError as error:
            if error.code == "23505":
                return None, "An account with this email already exists."
            return None, "Registration is temporarily unavailable."
        except (RequestError, SupabaseConfigurationError):
            return None, "Registration is temporarily unavailable."

        return str(response.data[0]["UID"]), None

    @staticmethod
    def verifyLogin(email: str, password: str):
        email = email.strip().lower()
        if not email or not password:
            return None, "Please enter both email and password."

        try:
            response = (
                get_supabase_client()
                .table("User")
                .select("UID,email,password,Fname,LName,Urating")
                .eq("email", email)
                .limit(1)
                .execute()
            )
        except (APIError, RequestError, SupabaseConfigurationError):
            return None, "Sign-in is temporarily unavailable."

        if not response.data:
            return None, "Invalid email or password."

        user = response.data[0]
        if not check_password_hash(user["password"], password):
            return None, "Invalid email or password."

        user["UID"] = str(user["UID"])
        return user, None

    @staticmethod
    def getProfile(uid: str):
        try:
            response = (
                get_supabase_client()
                .table("User")
                .select("Fname,LName,email,ProfilePicture,PhoneNumber")
                .eq("UID", uid)
                .limit(1)
                .execute()
            )
        except (APIError, RequestError, SupabaseConfigurationError):
            return None, "Your profile is temporarily unavailable."

        if not response.data:
            return None, "Your profile could not be found."
        return response.data[0], None

    @staticmethod
    def getPublicProfile(uid: str):
        try:
            response = (
                get_supabase_client()
                .table("User")
                .select("UID,Fname,LName,ProfilePicture,Urating")
                .eq("UID", uid)
                .limit(1)
                .execute()
            )
        except (APIError, RequestError, SupabaseConfigurationError):
            return None, "This seller's profile is temporarily unavailable."

        if not response.data:
            return None, "This profile could not be found."

        profile = response.data[0]
        profile["UID"] = str(profile["UID"])
        return profile, None

    @staticmethod
    def searchUsers(keyword: str, limit: int = 6):
        kw = keyword.strip()
        if not kw:
            return [], None

        safe_kw = kw.replace(",", " ")
        try:
            response = (
                get_supabase_client()
                .table("User")
                .select("UID,Fname,LName,ProfilePicture,Urating")
                .or_(f"Fname.ilike.%{safe_kw}%,LName.ilike.%{safe_kw}%")
                .limit(limit)
                .execute()
            )
        except (APIError, RequestError, SupabaseConfigurationError):
            return [], "Could not search users."

        users = response.data or []
        for user in users:
            user["UID"] = str(user["UID"])
            user["full_name"] = f"{user.get('Fname', '')} {user.get('LName', '')}".strip()
            user["picture_url"] = UserModel.getProfilePictureUrl(user.get("ProfilePicture"))
        return users, None

    @staticmethod
    def updateProfile(uid: str, fields: dict, saved_picture, upload, remove_picture: bool):
        fname = fields["Fname"].strip()
        lname = fields["LName"].strip()
        phone = fields["PhoneNumber"].strip()

        if not fname or not lname or len(fname) > 100 or len(lname) > 100:
            return None, "Enter a first and last name, each up to 100 characters."
        if phone and (
            len(phone) > 30
            or not re.fullmatch(r"\+?[0-9 ()-]+", phone)
            or not 7 <= sum(char.isdigit() for char in phone) <= 15
        ):
            return None, "Enter a phone number with 7 to 15 digits, or leave it blank."

        changes = {
            "Fname": fname,
            "LName": lname,
            "PhoneNumber": phone or None,
        }
        new_picture = None
        if upload and upload.filename:
            try:
                new_picture = UserModel._uploadProfilePicture(uid, upload)
            except ProfilePictureError as error:
                return None, str(error)
            changes["ProfilePicture"] = new_picture
        elif remove_picture:
            changes["ProfilePicture"] = None

        try:
            query = get_supabase_client().table("User").update(changes).eq("UID", uid)
            if "ProfilePicture" in changes:
                if saved_picture is None:
                    query = query.is_("ProfilePicture", "null")
                else:
                    query = query.eq("ProfilePicture", saved_picture)
            response = query.select("Fname,LName").execute()
        except (APIError, RequestError, SupabaseConfigurationError):
            return None, "Your profile could not be saved. Please try again."

        if not response.data:
            UserModel._deleteProfilePicture(new_picture)
            return None, "Your profile could not be saved. Refresh the page and try again."
        if "ProfilePicture" in changes:
            UserModel._deleteProfilePicture(saved_picture)
        return response.data[0], None

    @staticmethod
    def getProfilePictureUrl(path):
        if path:
            try:
                return UserModel._profilePictureBucket().create_signed_url(path, 300)["signedURL"]
            except STORAGE_ERRORS:
                return None
        return None

    @staticmethod
    def _profilePictureBucket():
        return get_supabase_client().storage.from_("profile-pictures")

    @staticmethod
    def _uploadProfilePicture(uid, upload):
        data = upload.read(MAX_PICTURE_BYTES + 1)
        if len(data) > MAX_PICTURE_BYTES:
            raise ProfilePictureError("Choose a picture no larger than 5 MB.")

        try:
            with Image.open(BytesIO(data), formats=tuple(PICTURE_TYPES)) as image:
                extension, content_type = PICTURE_TYPES[image.format]
                image.verify()
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
            raise ProfilePictureError("Choose a valid JPEG, PNG, or WebP image.") from error

        path = f"{uid}/{uuid4().hex}.{extension}"
        try:
            UserModel._profilePictureBucket().upload(path, data, {"content-type": content_type})
        except STORAGE_ERRORS as error:
            raise ProfilePictureError("The profile picture could not be uploaded. Please try again.") from error
        return path

    @staticmethod
    def _deleteProfilePicture(path):
        if path:
            try:
                UserModel._profilePictureBucket().remove([path])
            except STORAGE_ERRORS:
                # The profile still points to the newly saved image.
                pass

    @staticmethod
    def changePassword(uid: str, current: str, new: str, confirmation: str):
        if not current:
            return "Enter your current password."
        if len(new) < 6:
            return "The new password must be at least 6 characters long."
        if new != confirmation:
            return "The new passwords do not match."
        if current == new:
            return "Choose a password different from your current password."

        try:
            client = get_supabase_client()
            response = client.table("User").select("password").eq("UID", uid).limit(1).execute()
            if not response.data or not check_password_hash(response.data[0]["password"], current):
                return "Your current password is incorrect."

            result = client.rpc(
                "change_account_password",
                {
                    "account_uid": uid,
                    "expected_hash": response.data[0]["password"],
                    "replacement_hash": generate_password_hash(new),
                },
            ).execute()
        except (APIError, RequestError, SupabaseConfigurationError):
            return "Your password could not be changed. Please try again."

        if not result.data:
            return "Your password has changed. Enter your current password and try again."
        return None