from fastapi import APIRouter, Depends
from infra import get_db

from inventory.service import reserve
from orders.models import Order

router = APIRouter()


@router.post("/orders")
async def create_order(sku: str, quantity: int, remaining: int, db=Depends(get_db)):
    async with db.begin():
        db.add(Order(sku=sku, quantity=quantity))
        await reserve(db, sku, remaining)
