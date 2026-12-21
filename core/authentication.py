from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from core.models import User


class CustomJWTAuthentication(JWTAuthentication):
    """
    Custom JWT authentication for custom User model
    """
    # Custom JWT auth buat support model User sendiri (bukan Django User default)
    
    def get_user(self, validated_token):
        """
        Get user from validated token
        """
        # Ambil user dari token yang udah divalidasi
        try:
            user_id = validated_token.get('user_id')
            user = User.objects.get(id=user_id, is_active=True)
            if validated_token.get('auth_version', 0) != user.auth_version:
                raise InvalidToken('Session has been revoked')
            return user
        except User.DoesNotExist:
            raise InvalidToken('User not found')
