"""Import every model module so SQLAlchemy resolves all foreign keys in workers."""

from __future__ import annotations

from app.modules.addresses import models as _addresses_models  # noqa: F401
from app.modules.admin import models as _admin_models  # noqa: F401
from app.modules.ai import models as _ai_models  # noqa: F401
from app.modules.audit import models as _audit_models  # noqa: F401
from app.modules.cart import models as _cart_models  # noqa: F401
from app.modules.catalog import models as _catalog_models  # noqa: F401
from app.modules.identity import models as _identity_models  # noqa: F401
from app.modules.media import models as _media_models  # noqa: F401
from app.modules.notifications import models as _notifications_models  # noqa: F401
from app.modules.orders import models as _orders_models  # noqa: F401
from app.modules.questions import models as _questions_models  # noqa: F401
from app.modules.reviews import models as _reviews_models  # noqa: F401
from app.modules.stores import models as _stores_models  # noqa: F401
from app.modules.tickets import models as _tickets_models  # noqa: F401
from app.modules.wishlist import models as _wishlist_models  # noqa: F401
