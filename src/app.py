from flask import Flask, session, redirect, url_for
from config import Config
from controllers.auth_controller import auth_bp

app = Flask(__name__)
app.config.from_object(Config)

app.register_blueprint(auth_bp)


@app.route("/")
def home():
    if "UID" not in session:
        return redirect(url_for("auth.login"))
    return f"""
    <div style="font-family: sans-serif; max-width: 600px; margin: 50px auto;">
        <h2>Welcome to Campus Marketplace, {session['Fname']} {session['LName']}!</h2>
        <p><strong>Logged in as:</strong> {session['email']}</p>
        <p><strong>User UID:</strong> {session['UID']}</p>
        <a href="/logout">Log Out</a>
    </div>
    """


if __name__ == "__main__":
    app.run(debug=True)