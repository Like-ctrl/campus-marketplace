import psycopg2
from werkzeug.security import generate_password_hash, check_password_hash
from models.db import get_db_connection

class UserModel:
    @staticmethod
    def createUser(fname: str, lname: str, email: str, password: str):
        email = email.strip().lower()
        fname = fname.strip()
        lname = lname.strip()

        if not fname or not lname or not email or not password:
            return None, "All fields are required."

        if not email.endswith("@zewailcity.edu.eg"):
            return None, "Registration is restricted to @zewailcity.edu.eg emails."

        if len(password) < 6:
            return None, "Password must be at least 6 characters long."

        hashed_password = generate_password_hash(password)

        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute('SELECT "UID" FROM "User" WHERE "email" = %s;', (email,))
                if cur.fetchone():
                    return None, "An account with this email already exists."

                cur.execute(
                    '''
                    INSERT INTO "User" ("email", "password", "Fname", "LName")
                    VALUES (%s, %s, %s, %s)
                    RETURNING "UID";
                    ''',
                    (email, hashed_password, fname, lname),
                )
                new_uid = cur.fetchone()["UID"]
                conn.commit()
                return str(new_uid), None
        except psycopg2.Error as e:
            conn.rollback()
            return None, f"Database error: {e.pgerror or str(e)}"
        finally:
            conn.close()

    @staticmethod
    def verifyLogin(email: str, password: str):
        email = email.strip().lower()
        if not email or not password:
            return None, "Please enter both email and password."

        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    '''
                    SELECT "UID", "email", "password", "Fname", "LName", "Urating"
                    FROM "User"
                    WHERE "email" = %s;
                    ''',
                    (email,),
                )
                user = cur.fetchone()

                if not user or not check_password_hash(user["password"], password):
                    return None, "Invalid email or password."

                user["UID"] = str(user["UID"])
                return user, None
        finally:
            conn.close()