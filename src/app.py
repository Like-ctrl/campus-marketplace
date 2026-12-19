from flask import Flask, session, redirect, url_for, render_template, request, flash
from config import Config
from controllers.auth_controller import auth_bp
from controllers.user_controller import user_bp
from controllers.item_controller import item_bp
from controllers.offer_controller import offer_bp
from controllers.review_controller import review_bp
from models.item_model import ITEM_CATEGORIES, ITEM_CONDITIONS, ItemModel


app = Flask(__name__)
app.config.from_object(Config)
if not app.secret_key:
    raise RuntimeError("Set SECRET_KEY in your environment or local .env file.")

app.register_blueprint(auth_bp)
app.register_blueprint(user_bp)
app.register_blueprint(item_bp)
app.register_blueprint(offer_bp)
app.register_blueprint(review_bp)


@app.route("/")
def home():
    if "UID" not in session:
        return redirect(url_for("auth.login"))

    keyword = request.args.get("q", "").strip()
    show_all = request.args.get("view") == "all"
    categories = [c for c in request.args.getlist("category") if c in ITEM_CATEGORIES]
    conditions = [c for c in request.args.getlist("condition") if c in ITEM_CONDITIONS]
    sort = request.args.get("sort", "newest")
    if sort not in ("newest", "oldest", "price_asc", "price_desc"):
        sort = "newest"

    has_filters = bool(keyword or show_all or categories or conditions or sort != "newest")
    items, error = ItemModel.getItems(
        keyword,
        limit=None if has_filters else 5,
        categories=categories,
        conditions=conditions,
        sort=sort,
    )
    if error:
        flash(error, "danger")
    return render_template(
        "marketplace.html",
        items=items,
        keyword=keyword,
        show_all=show_all,
        listing_error=error,
        categories=ITEM_CATEGORIES,
        conditions=ITEM_CONDITIONS,
        selected_categories=categories,
        selected_conditions=conditions,
        sort=sort,
    )


if __name__ == "__main__":
    app.run(debug=True)