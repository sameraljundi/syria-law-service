import os
from google.oauth2 import id_token
from google.auth.transport import requests
from itsdangerous import URLSafeTimedSerializer, SignatureExpired, BadSignature
import uuid

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
SESSION_SECRET = os.getenv("SESSION_SECRET", "default-insecure-secret-please-change-in-prod")

serializer = URLSafeTimedSerializer(SESSION_SECRET)

def verify_google_token(token: str) -> dict:
    """
    Verify the Google ID token and return the user info.
    Raises ValueError if the token is invalid.
    """
    if not GOOGLE_CLIENT_ID:
        raise ValueError("GOOGLE_CLIENT_ID is not configured on the backend.")
        
    try:
        # Specify the CLIENT_ID of the app that accesses the backend:
        idinfo = id_token.verify_oauth2_token(token, requests.Request(), GOOGLE_CLIENT_ID)

        # Or, if multiple clients access the backend server:
        # idinfo = id_token.verify_oauth2_token(token, requests.Request())
        # if idinfo['aud'] not in [CLIENT_ID_1, CLIENT_ID_2]:
        #     raise ValueError('Could not verify audience.')

        # If auth request is from a G Suite domain:
        # if idinfo['hd'] != GSUITE_DOMAIN_NAME:
        #     raise ValueError('Wrong hosted domain.')

        return idinfo
    except ValueError as e:
        # Invalid token
        raise ValueError(f"Invalid Google ID token: {e}")

async def get_or_create_user(pool, user_info: dict) -> dict:
    """
    Upsert the user into the users table using their Google sub ID as the primary identifier.
    """
    sub = user_info.get("sub")
    email = user_info.get("email")
    name = user_info.get("name")
    picture = user_info.get("picture")

    if not sub:
        raise ValueError("Google token is missing 'sub' field.")

    async with pool.connection() as conn:
        # Upsert user record
        await conn.execute("""
            INSERT INTO users (id, email, name, picture, provider, provider_id, last_login_at)
            VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (provider, provider_id) DO UPDATE SET
                email = EXCLUDED.email,
                name = EXCLUDED.name,
                picture = EXCLUDED.picture,
                last_login_at = CURRENT_TIMESTAMP
            RETURNING id, email, name, picture;
        """, (str(uuid.uuid4()), email, name, picture, "google", sub))
        
        row = await conn.execute("""
            SELECT id, email, name, picture FROM users WHERE provider = 'google' AND provider_id = %s;
        """, (sub,))
        
        user_row = await row.fetchone()
        
        return {
            "id": user_row[0],
            "email": user_row[1],
            "name": user_row[2],
            "picture": user_row[3],
        }

def create_session_token(user_id: str) -> str:
    """
    Create a signed session token for the user.
    """
    return serializer.dumps({"user_id": user_id})

def verify_session_token(token: str, max_age: int = 86400 * 7) -> str:
    """
    Verify the session token and return the user_id.
    Defaults to 7 days expiration.
    """
    try:
        data = serializer.loads(token, max_age=max_age)
        return data.get("user_id")
    except SignatureExpired:
        raise ValueError("Session token expired")
    except BadSignature:
        raise ValueError("Invalid session token")
