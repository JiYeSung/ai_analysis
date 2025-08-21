import jwt
from flask import request, jsonify
def decode_jwt():
    token = request.headers.get("User-Api-Key")
    if not token:
        return jsonify({"error": "User-Api-Key 헤더가 필요합니다."}), 400

    try:
        # JWT 토큰 디코딩 (서명 검증 없이 디코딩)
        decoded_token = jwt.decode(token, options={"verify_signature": False})

        # ✅ 2. userIdx 값을 JWT에서 가져오기
        user_idx = decoded_token.get("userIdx")
        if not user_idx:
            return jsonify({"error": "JWT에 userIdx가 없습니다."}), 400
        else:
            return user_idx

    except jwt.ExpiredSignatureError:
        return jsonify({"error": "JWT 토큰이 만료되었습니다."}), 401
    except jwt.InvalidTokenError:
        return jsonify({"error": "유효하지 않은 JWT 토큰입니다."}), 401
    
__all__ = ["decode_jwt"]
