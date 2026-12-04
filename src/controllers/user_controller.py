from secrets import compare_digest, token_urlsafe

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from models.user_model import MAX_PICTURE_BYTES, UserModel

user_bp = Blueprint("user", __name__)


def require_profile_token():
    token = session.get("profile_csrf_token")
    submitted_token = request.form.get("csrf_token", "")
    if not token or not compare_digest(token.encode(), submitted_token.encode()):
        abort(400)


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

    return render_template(
        "profile.html",
        profile=user,
        picture_url=UserModel.getProfilePictureUrl(saved_picture),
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
