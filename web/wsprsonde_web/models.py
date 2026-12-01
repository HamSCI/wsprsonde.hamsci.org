from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from wsprsonde import maidenhead

db = SQLAlchemy()

#: Height and width in degrees of a Maidenhead cell, by locator length.
CELL_SIZE_DEG = {2: (10.0, 20.0), 4: (1.0, 2.0), 6: (1 / 24, 1 / 12), 8: (1 / 240, 1 / 120)}


class Unit(db.Model):
    """One row of data/wsprsonde_stations.csv, flattened.

    Deliberately not the M1 registry design (no validity intervals, keyed on the CSV's
    station_id): the spike only has to show how the framework handles a model, a migration and a
    load, not settle the schema. The CSV's ``notes`` column is never loaded: it holds names.
    """

    __tablename__ = "unit"

    id: Mapped[int] = mapped_column(primary_key=True)
    station_id: Mapped[str] = mapped_column(String(64), unique=True)
    call: Mapped[str] = mapped_column(String(16))
    site_label: Mapped[str] = mapped_column(String(128))
    region: Mapped[str] = mapped_column(String(128))
    country: Mapped[str] = mapped_column(String(64))
    grid: Mapped[str] = mapped_column(String(10))
    hardware: Mapped[str] = mapped_column(String(64))
    gpsdo: Mapped[str] = mapped_column(String(64), server_default="")
    antenna: Mapped[str] = mapped_column(String(128), server_default="")
    mode: Mapped[str] = mapped_column(String(32))
    offset_assigned_hz: Mapped[str] = mapped_column(String(16), server_default="")
    date_in_service: Mapped[str] = mapped_column(String(32), server_default="")
    record_status: Mapped[str] = mapped_column(String(32))
    ok_to_list_public: Mapped[str] = mapped_column(String(64))

    @property
    def is_public(self):
        """R1.6 and R5.5: only an explicit "yes" is published; anything else is not."""
        return self.ok_to_list_public == "yes"

    @property
    def cell(self):
        """The locator's cell as ``{"centre": [lat, lon], "bounds": [[s, w], [n, e]]}``, or None.

        The map draws the whole cell, not a point, so a 4-character locator reads as the
        ~100 km box it is (R1.5: precision must be displayed).
        """
        if not self.grid:
            return None
        lat, lon = maidenhead.to_latlon(self.grid)
        height, width = CELL_SIZE_DEG[len(self.grid)]
        return {
            "centre": [lat, lon],
            "bounds": [[lat - height / 2, lon - width / 2], [lat + height / 2, lon + width / 2]],
        }
