from secrets import compare_digest, token_urlsafe
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from models.item_model import ItemModel
from models.offer_model import OfferModel

offer_bp = Blueprint("offer", __name__)
CAMPUS_TIMEZONE = ZoneInfo("Africa/Cairo")


def ensure_offer_csrf():
    if "offer_csrf_token" not in session:
        session["offer_csrf_token"] = token_urlsafe(32)


def require_offer_csrf():
    token = session.get("offer_csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not token or not compare_digest(token.encode(), submitted.encode()):
        abort(400)


def _meeting_min():
    return datetime.now(CAMPUS_TIMEZONE).strftime("%Y-%m-%dT%H:%M")


@offer_bp.route("/items/<iid>/offers/new", methods=["GET", "POST"])
def submit_offer(iid):
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    item, error = ItemModel.getItemById(iid)
    if error:
        flash(error, "danger")
        return redirect(url_for("home"))
    if str(item["UID"]) == str(uid):
        flash("You cannot submit an offer on your own listing.", "danger")
        return redirect(url_for("item.item_details", iid=iid))
    if item["status"] != "Available":
        flash("This item is no longer available for offers.", "danger")
        return redirect(url_for("item.item_details", iid=iid))

    ensure_offer_csrf()
    if request.method == "POST":
        require_offer_csrf()
        fields = {
            "price": request.form.get("price", ""),
            "location": request.form.get("location", ""),
            "meeting_datetime": request.form.get("meeting_datetime", ""),
            "note": request.form.get("note", ""),
        }
        success, error = OfferModel.createOffer(uid, iid, fields)
        if error:
            flash(error, "danger")
            return render_template(
                "submit_offer.html",
                item=item,
                form_data=fields,
                meeting_min=_meeting_min(),
            )

        flash("Your purchase offer has been sent to the seller.", "success")
        return redirect(url_for("offer.sent_offers"))

    return render_template(
        "submit_offer.html",
        item=item,
        form_data={"price": str(item["price"]), "location": "", "meeting_datetime": "", "note": ""},
        meeting_min=_meeting_min(),
    )


@offer_bp.get("/offers/sent")
def sent_offers():
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    offers, error = OfferModel.getOffersByBuyer(uid)
    if error:
        flash(error, "danger")
    ensure_offer_csrf()
    return render_template("sent_offers.html", offers=offers)


@offer_bp.get("/offers/received")
def received_offers():
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    offers, error = OfferModel.getOffersBySeller(uid)
    if error:
        flash(error, "danger")
    ensure_offer_csrf()
    return render_template("received_offers.html", offers=offers)


@offer_bp.route("/offers/<iid>/edit", methods=["GET", "POST"])
def edit_offer(iid):
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    offer, error = OfferModel.getOfferByBuyer(uid, iid)
    if error:
        flash(error, "danger")
        return redirect(url_for("offer.sent_offers"))
    if offer["status"] != "Pending":
        flash("Only pending offers can be edited.", "danger")
        return redirect(url_for("offer.sent_offers"))

    item, error = ItemModel.getItemById(iid)
    if error:
        flash(error, "danger")
        return redirect(url_for("offer.sent_offers"))
    if item["status"] != "Available":
        flash("This item is no longer available, so the offer cannot be edited.", "danger")
        return redirect(url_for("offer.sent_offers"))

    ensure_offer_csrf()
    if request.method == "POST":
        require_offer_csrf()
        fields = {
            "price": request.form.get("price", ""),
            "location": request.form.get("location", ""),
            "meeting_datetime": request.form.get("meeting_datetime", ""),
            "note": request.form.get("note", ""),
        }
        error = OfferModel.updateOffer(uid, iid, fields)
        if error:
            flash(error, "danger")
            offer.update(fields)
            return render_template(
                "edit_offer.html",
                item=item,
                offer=offer,
                form_data=fields,
                meeting_min=_meeting_min(),
            )

        flash("Your offer has been updated successfully.", "success")
        return redirect(url_for("offer.sent_offers"))

    form_data = {
        "price": str(offer["price"]),
        "location": offer["location"],
        "meeting_datetime": (
            f"{int(offer['meeting_year']):04d}-{int(offer['meeting_month']):02d}-"
            f"{int(offer['meeting_day']):02d}T{int(offer['meeting_hour']):02d}:"
            f"{int(offer['meeting_minute']):02d}"
        ),
        "note": offer.get("note") or "",
    }
    return render_template(
        "edit_offer.html",
        item=item,
        offer=offer,
        form_data=form_data,
        meeting_min=_meeting_min(),
    )


@offer_bp.route("/offers/<iid>/<buyer_uid>/counter", methods=["GET", "POST"])
def counter_offer(iid, buyer_uid):
    actor_uid = session.get("UID")
    if not actor_uid:
        return redirect(url_for("auth.login"))

    offer, error = OfferModel.getOffer(iid, buyer_uid)
    if error:
        flash(error, "danger")
        return redirect(url_for("offer.sent_offers"))

    item, error = ItemModel.getItemById(iid)
    if error:
        flash(error, "danger")
        return redirect(url_for("offer.sent_offers"))
    if item["status"] != "Available":
        flash("This item is no longer available for counteroffers.", "danger")
        return redirect(url_for("offer.sent_offers"))

    if str(actor_uid) == str(item["UID"]) and offer["status"] == "Pending":
        response_side = "seller"
    elif str(actor_uid) == str(offer["UID"]) and offer["status"] == "Counteroffered":
        response_side = "buyer"
    else:
        flash("This offer is not waiting for your counteroffer.", "danger")
        destination = "offer.received_offers" if str(actor_uid) == str(item["UID"]) else "offer.sent_offers"
        return redirect(url_for(destination))

    ensure_offer_csrf()
    if request.method == "POST":
        require_offer_csrf()
        fields = {
            "price": request.form.get("price", ""),
            "location": request.form.get("location", ""),
            "meeting_datetime": request.form.get("meeting_datetime", ""),
            "note": request.form.get("note", ""),
        }
        error = OfferModel.respondToOffer(actor_uid, buyer_uid, iid, "counter", fields)
        if error:
            flash(error, "danger")
            form_data = fields
        else:
            flash("Counteroffer sent. The other participant can respond now.", "success")
            return redirect(url_for("offer.sent_offers" if response_side == "buyer" else "offer.received_offers"))
    else:
        form_data = {
            "price": str(offer["price"]),
            "location": offer["location"],
            "meeting_datetime": (
                f"{int(offer['meeting_year']):04d}-{int(offer['meeting_month']):02d}-"
                f"{int(offer['meeting_day']):02d}T{int(offer['meeting_hour']):02d}:"
                f"{int(offer['meeting_minute']):02d}"
            ),
            "note": offer.get("note") or "",
        }

    return render_template(
        "counter_offer.html",
        item=item,
        offer=offer,
        response_side=response_side,
        form_data=form_data,
        meeting_min=_meeting_min(),
    )


@offer_bp.post("/offers/<iid>/<buyer_uid>/cancel")
def cancel_offer(iid, buyer_uid):
    uid = session.get("UID")
    if not uid:
        return redirect(url_for("auth.login"))

    require_offer_csrf()
    error = OfferModel.cancelOffer(uid, buyer_uid, iid)
    if error:
        flash(error, "danger")
    else:
        flash("Your offer has been canceled.", "success")
    return redirect(url_for("offer.sent_offers"))


@offer_bp.post("/offers/<iid>/<buyer_uid>/respond")
def respond_to_offer(iid, buyer_uid):
    actor_uid = session.get("UID")
    if not actor_uid:
        return redirect(url_for("auth.login"))

    require_offer_csrf()
    decision = request.form.get("decision", "")
    error = OfferModel.respondToOffer(actor_uid, buyer_uid, iid, decision)
    if error:
        flash(error, "danger")
    elif decision == "accept":
        flash("Offer accepted. The listing is now reserved.", "success")
    elif decision == "counter":
        flash("Counteroffer sent. The other participant can respond now.", "success")
    else:
        flash("Offer rejected.", "success")

    if decision in ("accept", "reject") and actor_uid == buyer_uid:
        return redirect(url_for("offer.sent_offers"))
    return redirect(url_for("offer.received_offers"))
