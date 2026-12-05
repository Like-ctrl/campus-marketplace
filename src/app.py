from flask import Flask, session, redirect, url_for, render_template, request, flash
from config import Config
from controllers.auth_controller import auth_bp
from controllers.user_controller import user_bp
from controllers.item_controller import item_bp
from controllers.offer_controller import offer_bp
from models.item_model import ItemModel


app = Flask(__name__)
app.config.from_object(Config)
if not app.secret_key:
    raise RuntimeError("Set SECRET_KEY in your environment or local .env file.")

app.register_blueprint(auth_bp)
app.register_blueprint(user_bp)
app.register_blueprint(item_bp)
app.register_blueprint(offer_bp)


@app.route("/")
def home():
    if "UID" not in session:
        return redirect(url_for("auth.login"))

    keyword = request.args.get("q", "").strip()
    show_all = request.args.get("view") == "all"
    items, error = ItemModel.getItems(keyword, limit=None if keyword or show_all else 5)
    if error:
        flash(error, "danger")
    return render_template(
        "marketplace.html",
        items=items,
        keyword=keyword,
        show_all=show_all,
        listing_error=error,
    )


if __name__ == "__main__":
    app.run(debug=True)
