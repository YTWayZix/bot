"""Handler routers for the shop bot."""
from .user import router as user_router
from .cart import router as cart_router
from .admin import router as admin_router

__all__ = ["user_router", "cart_router", "admin_router"]
