from secrets import compare_digest, token_urlsafe

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for

from models.item_model import ITEM_CATEGORIES, ITEM_CONDITIONS, ItemModel
from models.user_model import MAX_PICTURE_BYTES, UserModel
from models.review_model import ReviewModel

user_bp = Blueprint("user", __name__)


def require_profile_token():
    token = session.get("profile_csrf_token")
    submitted_token = request.form.get("csrf_token", "")
    if not token or not compare_digest(token.encode(), submitted_token.encode()):
        abort(400)


@user_bp.get("/api/search-suggest")
def search_suggest():
    if not session.get("UID"):
        return jsonify({"users": []}), 401

    keyword = request.args.get("q", "").strip()
    if len(keyword) < 2:
        return jsonify({"users": []})

    users, _ = UserModel.searchUsers(keyword, limit=4)
    return jsonify({
        "users": [
            {
                "uid": user["UID"],
                "name": user["full_name"],
                "rating": user.get("Urating"),
                "picture_url": user.get("picture_url"),
                "url": url_for("user.public_profile", uid=user["UID"]),
            }
            for user in users
        ]
    })


@user_bp.get("/users")
def search_users():
    if not session.get("UID"):
        return redirect(url_for("auth.login"))

    keyword = request.args.get("q", "").strip()
    users, error = UserModel.searchUsers(keyword, limit=50) if keyword else ([], None)
    if error:
        flash(error, "danger")

    return render_template("users_search.html", users=users, keyword=keyword)


@user_bp.get("/users/<uid>")
def public_profile(uid):
    if not session.get("UID"):
        return redirect(url_for("auth.login"))

    profile, error = UserModel.getPublicProfile(uid)
    if error:
        flash(error, "danger")
        return redirect(url_for("home"))

    count = request.args.get("count", 10, type=int) or 10
    count = max(10, min(count, 1000))
    categories = [value for value in request.args.getlist("category") if value in ITEM_CATEGORIES]
    conditions = [value for value in request.args.getlist("condition") if value in ITEM_CONDITIONS]
    sort = request.args.get("sort", "newest")
    if sort not in ("newest", "oldest", "price_asc", "price_desc"):
        sort = "newest"

    listings, has_more, error = ItemModel.getAvailableItemsBySeller(
        uid,
        count,
        categories=categories,
        conditions=conditions,
        sort=sort,
    )
    if error:
        flash(error, "danger")
        listings, has_more = [], False
    if count >= 1000:
        has_more = False

    reviews, _ = ReviewModel.getReviewsBySeller(uid)

    return render_template(
        "public_profile.html",
        profile=profile,
        picture_url=UserModel.getProfilePictureUrl(profile.get("ProfilePicture")),
        listings=listings,
        has_more=has_more,
        count=count,
        categories=ITEM_CATEGORIES,
        conditions=ITEM_CONDITIONS,
        selected_categories=categories,
        selected_conditions=conditions,
        sort=sort,
        reviews=reviews,
    )


@user_bp.route("/profile", methods=["GET", "POST"])
def profile():
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        if request.content_length and request.content_length > MAX_PICTURE_BYTES + 64 * 1024:
            flash("Choose a picture no larger than 5 MB.", "danger")
            return redirect(url_for("user.profile"))
        require_profile_token()

    user, error = UserModel.getProfile(uid)
    if error:
        flash(error, "danger")
        return render_template("profile.html", profile=None), 503

    saved_picture = user["ProfilePicture"]
    if request.method == "POST":
        fields = {
            "Fname": request.form.get("fname", ""),
            "LName": request.form.get("lname", ""),
            "PhoneNumber": request.form.get("phone_number", ""),
        }
        updated, error = UserModel.updateProfile(
            uid,
            fields,
            saved_picture,
            request.files.get("profile_picture"),
            request.form.get("remove_picture") == "1",
        )
        if not error:
            session["Fname"] = updated["Fname"]
            session["LName"] = updated["LName"]
            flash("Profile updated successfully.", "success")
            return redirect(url_for("user.profile"))

        flash(error, "danger")
        user.update(fields)

    if "profile_csrf_token" not in session:
        session["profile_csrf_token"] = token_urlsafe(32)

    purchases, sales, _ = ReviewModel.getTransactionHistory(uid)
    reviews, _ = ReviewModel.getReviewsBySeller(uid)

    return render_template(
        "profile.html",
        profile=user,
        picture_url=UserModel.getProfilePictureUrl(saved_picture),
        purchases=purchases,
        sales=sales,
        reviews=reviews,
    )


@user_bp.post("/profile/password")
def change_password():
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    require_profile_token()
    error = UserModel.changePassword(
        uid,
        request.form.get("current_password", ""),
        request.form.get("new_password", ""),
        request.form.get("confirm_password", ""),
    )
    if error:
        flash(error, "danger")
    else:
        flash("Password changed successfully.", "success")
    return redirect(url_for("user.profile"))