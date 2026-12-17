import secrets
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from models.item_model import ItemModel
from models.review_model import ReviewModel

review_bp = Blueprint("review", __name__)


def ensure_review_csrf():
    if "review_csrf_token" not in session:
        session["review_csrf_token"] = secrets.token_urlsafe(32)
    return session["review_csrf_token"]


def require_review_csrf():
    token = session.get("review_csrf_token", "")
    submitted = request.form.get("csrf_token", "")
    if not token or not submitted or not secrets.compare_digest(token, submitted):
        abort(400)


@review_bp.route("/transactions")
def transaction_history():
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    purchases, sales, error = ReviewModel.getTransactionHistory(uid)
    if error:
        flash(error, "danger")

    return render_template(
        "transaction_history.html",
        purchases=purchases,
        sales=sales,
    )


@review_bp.route("/items/<iid>/review", methods=["GET", "POST"])
def submit_review(iid):
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    ensure_review_csrf()
    item, error = ItemModel.getItemById(iid)
    if error or not item:
        flash(error or "Item not found.", "danger")
        return redirect(url_for("review.transaction_history"))

    if ReviewModel.checkExistingReview(uid, iid):
        flash("You have already reviewed this transaction.", "info")
        return redirect(url_for("review.transaction_history"))

    if request.method == "POST":
        require_review_csrf()
        rating = request.form.get("rating", "")
        comment = request.form.get("comment", "")

        ok, err = ReviewModel.addReview(uid, iid, rating, comment)
        if ok:
            flash("Thank you! Your review has been posted and the seller's rating updated.", "success")
            return redirect(url_for("review.transaction_history"))

        flash(err, "danger")
        return render_template("submit_review.html", item=item, form_data=request.form)

    return render_template("submit_review.html", item=item, form_data={})