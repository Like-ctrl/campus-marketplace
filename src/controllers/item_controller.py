from secrets import compare_digest, token_urlsafe

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from models.item_model import ITEM_CATEGORIES, ITEM_CONDITIONS, ItemModel

item_bp = Blueprint("item", __name__)


def ensure_item_csrf():
    if "item_csrf_token" not in session:
        session["item_csrf_token"] = token_urlsafe(32)


def require_item_csrf():
    token = session.get("item_csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not token or not compare_digest(token.encode(), submitted.encode()):
        abort(400)


@item_bp.route("/items/new", methods=["GET", "POST"])
def create_listing():
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    ensure_item_csrf()
    if request.method == "POST":
        require_item_csrf()
        fields = {
            "name": request.form.get("name", ""),
            "price": request.form.get("price", ""),
            "quantity": request.form.get("quantity", "1"),
            "description": request.form.get("description", ""),
            "category": request.form.get("category", ""),
            "condition": request.form.get("condition", ""),
            "negotiation": request.form.get("negotiation") == "1",
        }
        files = request.files.getlist("images")
        iid, error = ItemModel.addItem(uid, fields, files)
        if error:
            flash(error, "danger")
            return render_template(
                "create_listing.html",
                form_data=fields,
                categories=ITEM_CATEGORIES,
                conditions=ITEM_CONDITIONS,
            )

        flash("Listing published!", "success")
        return redirect(url_for("item.item_details", iid=iid))

    return render_template(
        "create_listing.html",
        form_data={},
        categories=ITEM_CATEGORIES,
        conditions=ITEM_CONDITIONS,
    )


@item_bp.route("/items/<iid>")
def item_details(iid):
    if "UID" not in session:
        return redirect(url_for("auth.login"))

    item, error = ItemModel.getItemById(iid)
    if error:
        flash(error, "danger")
        return redirect(url_for("home"))

    return render_template("item_details.html", item=item)


@item_bp.route("/items/<iid>/edit", methods=["GET", "POST"])
def edit_listing(iid):
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    item, error = ItemModel.getItemById(iid)
    if error:
        flash(error, "danger")
        return redirect(url_for("home"))

    if item["UID"] != uid:
        flash("You can only edit your own listings.", "danger")
        return redirect(url_for("item.item_details", iid=iid))

    ensure_item_csrf()
    if request.method == "POST":
        require_item_csrf()
        fields = {
            "name": request.form.get("name", ""),
            "price": request.form.get("price", ""),
            "quantity": request.form.get("quantity", "1"),
            "description": request.form.get("description", ""),
            "category": request.form.get("category", ""),
            "condition": request.form.get("condition", ""),
            "negotiation": request.form.get("negotiation") == "1",
        }
        new_files = request.files.getlist("images")
        requested_removals = request.form.getlist("remove_images")
        err = ItemModel.updateItem(iid, uid, fields, new_files, requested_removals)
        if err:
            flash(err, "danger")
            item.update(fields)
            removed_paths = set(requested_removals)
            item["images"] = [image for image in item["images"] if image["path"] not in removed_paths]
            item["Nimages"] = len(item["images"])
            return render_template(
                "edit_listing.html",
                item=item,
                categories=ITEM_CATEGORIES,
                conditions=ITEM_CONDITIONS,
                removed_images=requested_removals,
            )

        flash("Listing updated successfully.", "success")
        return redirect(url_for("item.item_details", iid=iid))

    return render_template(
        "edit_listing.html",
        item=item,
        categories=ITEM_CATEGORIES,
        conditions=ITEM_CONDITIONS,
        removed_images=[],
    )


@item_bp.post("/items/<iid>/delete")
def delete_listing(iid):
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    require_item_csrf()
    error = ItemModel.deleteItem(iid, uid)
    if error:
        flash(error, "danger")
        return redirect(url_for("item.edit_listing", iid=iid))

    flash("Listing deleted.", "success")
    return redirect(url_for("item.my_listings"))


@item_bp.post("/items/<iid>/availability")
def change_listing_availability(iid):
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    require_item_csrf()
    new_status = request.form.get("status", "")
    error = ItemModel.changeAvailability(iid, uid, new_status)
    if error:
        flash(error, "danger")
    else:
        flash(f"Listing status changed to {new_status}.", "success")
    return redirect(url_for("item.my_listings"))


@item_bp.route("/my-listings")
def my_listings():
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    items, error = ItemModel.getItemsBySeller(uid)
    if error:
        flash(error, "danger")
    ensure_item_csrf()
    return render_template("my_listings.html", items=items)
