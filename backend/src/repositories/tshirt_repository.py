from typing import Dict

from src.repositories.database import db
from .models import SchoolTshirtOrders

TSHIRT_SIZES = ("Small", "Medium", "Large", "XLarge")


class TshirtRepository:
    """T-shirt counts for a school. One row per school."""

    def get_tshirts(self, school_id: int) -> Dict[str, int]:
        row = SchoolTshirtOrders.query.filter_by(SchoolId=school_id).one_or_none()
        return {size: int(getattr(row, size)) if row else 0 for size in TSHIRT_SIZES}

    def save_tshirts(self, school_id: int, counts: Dict[str, int]) -> Dict[str, int]:
        row = SchoolTshirtOrders.query.filter_by(SchoolId=school_id).one_or_none()
        if row is None:
            row = SchoolTshirtOrders(SchoolId=school_id)
            db.session.add(row)
        for size in TSHIRT_SIZES:
            setattr(row, size, int(counts[size]))
        db.session.commit()
        return self.get_tshirts(school_id)
