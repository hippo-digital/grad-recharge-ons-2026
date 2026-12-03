from survey.auth.tokens import generate_token, hash_token

# Generate a magic-link token
token = generate_token()

# Hash it before saving it to the database
token_hash = hash_token(token)
