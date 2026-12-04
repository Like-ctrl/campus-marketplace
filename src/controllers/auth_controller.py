from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from models.user_model import UserModel

auth_bp = Blueprint("auth", __name__)


# User Registration.
@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        fname = request.form.get("fname", "")
        lname = request.form.get("lname", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")

        uid, error = UserModel.createUser(fname, lname, email, password)
        if error:
            flash(error, "danger")
            return render_template("register.html", fname=fname, lname=lname, email=email)

        flash("Account created successfully! Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("register.html")


# Login.
@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")

        user, error = UserModel.verifyLogin(email, password)
        if error:
            flash(error, "danger")
            return render_template("login.html", email=email)

        # Store logged-in user details in Flask session
        session.clear()
        session["UID"] = user["UID"]
        session["Fname"] = user["Fname"]
        session["LName"] = user["LName"]
        session["email"] = user["email"]

        flash(f"Welcome back, {user['Fname']}!", "success")
        return redirect(url_for("home"))

    return render_template("login.html")


# Logout.
@auth_bp.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
