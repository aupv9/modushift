from sqlalchemy import update

from inventory.models import Stock


async def reserve(db, sku, remaining):
    await db.execute(update(Stock), [{"sku": sku, "available": remaining}])
