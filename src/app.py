from flask import Flask, session, redirect, url_for, render_template, request, flash
from config import Config
from controllers.auth_controller import auth_bp
from controllers.user_controller import user_bp
from controllers.item_controller import item_bp
from controllers.offer_controller import offer_bp
from controllers.review_controller import review_bp
from models.item_model import ITEM_CATEGORIES, ItemModel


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
    selected_category = next(
        (value for value in request.args.getlist("category") if value in ITEM_CATEGORIES),
        None,
    )
    categories = [selected_category] if selected_category else []
    sort = "newest"
    limit = None if keyword or categories else 5
    if keyword:
        listing_heading = "Search Results"
    elif selected_category:
        listing_heading = f"Recently Listed in {categories[0]}"
    else:
        listing_heading = "Recently Listed"
    items, error = ItemModel.getItems(
        keyword,
        limit=limit,
        categories=categories,
        sort=sort,
    )
    if error:
        flash(error, "danger")
    return render_template(
        "marketplace.html",
        items=items,
        keyword=keyword,
        listing_error=error,
        categories=ITEM_CATEGORIES,
        selected_categories=categories,
        listing_heading=listing_heading,
    )


if __name__ == "__main__":
    app.run(debug=True)
