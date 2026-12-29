from infra import Base
from sqlalchemy.orm import Mapped, mapped_column


class Stock(Base):
    __tablename__ = "stock"

    sku: Mapped[str] = mapped_column(primary_key=True)
    available: Mapped[int]
